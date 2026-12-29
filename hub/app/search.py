"""Exact, meaning and combined ("Smart") search over the documents a person may see.

The ranking follows the Research Library: BM25 for exact words, bge embeddings for meaning, the same relevance cut-offs, and
reciprocal-rank fusion for Smart mode. Documents the person may not see are removed before scoring, not after.
"""
import collections, math, threading
import numpy as np
from . import textproc as T
from .embedding import QUERY_PREFIX

_qcache = collections.OrderedDict()
_qlock = threading.Lock()


def _qvec(index, q):
    with _qlock:
        if q in _qcache:
            _qcache.move_to_end(q); return _qcache[q]
    v = index.embedder().embed([QUERY_PREFIX + q])[0]
    with _qlock:
        _qcache[q] = v
        while len(_qcache) > 200:
            _qcache.popitem(last=False)
    return v


def _meta(d, companies):
    c = companies.get(d["company_id"]) or {}
    return " · ".join(x for x in [d["name"], c.get("name"), d["doc_type"] if d["class_status"] == "confirmed" else "", d["topic"],
                                  d["project"], d["doc_date"], ", ".join(d["people"]), ", ".join(d["keywords"])] if x)


def _exact(groups, docs):
    """{doc: (score, matched terms, all terms matched)}; documents with most of the words follow those with every word."""
    N = len(docs) or 1
    avg = sum(len(d["text"]) for d in docs.values()) / N or 1
    full, part, banned = {}, {}, set()
    for g in groups:
        pos, neg = [t for t in g if not t.neg], [t for t in g if t.neg]
        hits = []
        for t in pos:
            h = {}
            for i, d in docs.items():
                n = sum(1 for _ in t.re.finditer(d["text"])); m = sum(1 for _ in t.re.finditer(d["name"])); k = 1 if t.re.search(d["meta"]) else 0
                if n or m or k:
                    tf = n + 5 * m + 2 * k
                    h[i] = tf / (tf + 1.2 * (0.25 + 0.75 * len(d["text"]) / avg)) * 2.2 + (1.5 if m else 0)
            hits.append((t, h, math.log(1 + (N - len(h) + 0.5) / (len(h) + 0.5))))
        out = {i for t in neg for i, d in docs.items() if t.re.search(d["text"]) or t.re.search(d["meta"])}
        banned |= out
        present = sum(1 for _, h, _ in hits if h)
        for i in docs:
            if i in out:
                continue
            got = [(t, h[i], w) for t, h, w in hits if i in h]
            if not got:
                continue
            s = sum(x * w for _, x, w in got)
            if len(got) == len(pos):
                if i not in full or full[i][0] < s:
                    full[i] = (s, [t for t, *_ in got])
            elif len(got) >= max(min(2, present), math.ceil(present / 2)) and not any(t.phrase for t in pos):
                if i not in part or part[i][0] < s:
                    part[i] = (s, [t for t, *_ in got])
    ranked = [(i, *v, True) for i, v in sorted(full.items(), key=lambda x: -x[1][0])]
    ranked += [(i, *v, False) for i, v in sorted(part.items(), key=lambda x: (-len(x[1][1]), -x[1][0])) if i not in full]
    return ranked, banned - set(full)


def search(db, index, viewer, q, mode="hybrid", company=None, doc_type=None, limit=30, passages=2):
    groups = T.parse_query(q)
    out = dict(results=[], mode=mode, note="")
    if not groups:
        return out
    visible = {i: d for i, d in viewer.docs.items() if (not company or d["company_id"] == company) and
               (not doc_type or viewer.effective_type(d) == doc_type)}
    texts = {r["id"]: r["text"] or "" for r in db.all("SELECT id,text FROM documents")if r["id"] in visible}
    docs = {i: dict(d, text=texts.get(i, ""), meta=_meta(d, viewer.companies)) for i, d in visible.items()}
    ranked, banned = _exact(T.content_groups(groups) if mode == "hybrid" else groups, docs)

    sem = {}
    if mode != "exact":
        try:
            ids, spans, vec = index.matrix()
            keep = [k for k, i in enumerate(ids) if i in docs and i not in banned]
            if keep:
                plain = " ".join(t.text for g in groups for t in g if not t.neg)
                sims = vec[keep] @ _qvec(index, plain)
                for k, s in sorted(zip(keep, sims.tolist()), key=lambda x: -x[1]):
                    sem.setdefault(ids[k], []).append((s, *spans[k]))
                top = max(v[0][0] for v in sem.values())
                cut = max(0.5, top - 0.17) if mode == "semantic" else max(0.55, top - 0.12)
                sem = {i: v for i, v in sem.items() if v[0][0] >= cut}
        except Exception as e:
            sem = {}
            out["note"] = f"Meaning search is unavailable ({type(e).__name__}); showing exact matches only."
            if mode == "semantic":
                mode = "exact"
    kw = {} if mode == "semantic" else {i: (r, s, terms, full) for r, (i, s, terms, full) in enumerate(ranked)}
    sr = {i: r for r, i in enumerate(sorted(sem, key=lambda i: -sem[i][0][0]))}
    fused = {i: (1 / (60 + kw[i][0]) if i in kw else 0) + (1 / (60 + sr[i]) if i in sr else 0) for i in kw.keys() | sr.keys()}
    all_terms = [t for g in (T.content_groups(groups) if mode != "exact" else groups) for t in g if not t.neg]
    if mode == "exact" and kw and not any(v[3] for v in kw.values()):
        out["note"] = out["note"] or "No document contains all of your words; showing documents that contain most of them."
    for i in sorted(fused, key=lambda i: -fused[i])[:limit]:
        d, snip, why = docs[i], [], []
        if i in kw:
            terms, full = kw[i][2], kw[i][3]
            names = list(dict.fromkeys(t.text for t in terms))
            in_title = [n for n in dict.fromkeys(t.text for t in terms if t.re.search(d["name"]))]
            why.append(("Contains " if full else "Contains some of your words: ") + ", ".join(f"“{n}”" for n in names[:6]))
            if in_title:
                why.append("In the title: " + ", ".join(f"“{n}”" for n in in_title[:4]))
            snip += [(a, b) for _, a, b in T.keyword_passages(d["text"], terms, passages)]
            if not snip:
                why.append("Matched on the title or details, not the text")
        if i in sem:
            s, a, b = sem[i][0]
            why.append(f"Close in meaning ({'strong' if s >= .7 else 'good' if s >= .6 else 'possible'} match, {s:.2f})")
            if len(snip) < passages:
                # the best few sentences of the closest passage
                best = max(T.windows(d["text"][a:b]) or [(0, b - a)], key=lambda w: T.score_window(d["text"][a:b][w[0]:w[1]], all_terms)[0])
                w = (a + best[0], a + best[1])
                if all(w[1] <= x or w[0] >= y for x, y in snip):
                    snip.append(w)
        sn = []
        for a, b in snip:
            t = " ".join(d["text"][a:b].split())[:700]
            sn.append(dict(text=t, marks=T.marks(t, all_terms), a=a, b=b))
        out["results"].append(dict({k: v for k, v in d.items() if k not in ("text", "meta")}, snippets=sn, why=why,
                                   score=round(fused[i] * 1000, 2), semantic=round(sem[i][0][0], 3) if i in sem else None))
    return out


def passages(db, index, viewer, q, company=None, doc=None, n=12, per_doc=4):
    """Best passages for the AI assistant, from documents this person may see: [(doc, start, end, text)]."""
    if doc:
        ids = [doc] if doc in viewer.docs else []
    else:
        r = search(db, index, viewer, q, "hybrid", company, limit=10)
        ids = [x["id"] for x in r["results"]]
    if not ids:
        return []
    terms = [t for g in T.content_groups(T.parse_query(q)) for t in g if not t.neg]
    chunk_ids, spans, vec = index.matrix()
    try:
        sims = vec @ _qvec(index, q) if len(chunk_ids) else []
    except Exception:
        sims = np.zeros(len(chunk_ids))
    text = {i: db.one("SELECT text FROM documents WHERE id=?", i)["text"] or "" for i in ids}
    cand = []
    seen = set()
    for k, i in enumerate(chunk_ids):
        if i in text:
            a, b = spans[k]; seen.add(i)
            kwscore = T.score_window(text[i][a:b], terms)[1] / max(1, len(terms))
            cand.append((float(sims[k]) + 0.25 * kwscore - 0.01 * ids.index(i), i, a, b))
    for i in set(ids) - seen:                # indexed without vectors
        cand += [(T.score_window(text[i][a:b], terms)[1] / max(1, len(terms)) - 0.01 * ids.index(i), i, a, b) for a, b in T.chunk_spans(text[i])]
    cand.sort(key=lambda x: -x[0])
    out, count = [], collections.Counter()
    for s, i, a, b in cand:
        if count[i] < (n if doc else per_doc) and len(out) < n:
            count[i] += 1; out.append((viewer.docs[i], a, b, text[i][a:b]))
    return out
