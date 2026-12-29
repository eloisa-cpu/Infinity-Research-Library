"""Answers, summaries and task ideas without an AI provider: sentences are picked on this computer and quoted word for word.

The same Hugging Face embedding model as search does the picking. Nothing is written or rephrased, so nothing can be made up,
but it cannot reason or combine facts either. The assistant uses this when no AI key is set or AI is off for a company."""
import re
import numpy as np
from . import textproc as T
from .embedding import QUERY_PREFIX


def sentences(text):
    out = []
    text = re.sub(r"(?m)^(.{60,}[^.!?:\n])\n(?=\S)(?![-•*|])", r"\1 ", text)      # PDFs break sentences at the line width
    for a, b in T.sentence_spans(text):
        s = " ".join(text[a:b].split()).lstrip("-•* ").strip()
        if 25 <= len(s) <= 500 and len(s.split()) > 3 and not s.startswith("SAMPLE ") and not s.isupper():
            out.append(s)
    return list(dict.fromkeys(out))


def _embed(index, texts):
    return np.stack(index.embedder().embed(texts))


def answer(index, q, found, n=5):
    """(answer with [n] markers, sources) from passages [(doc, start, end, text)]; ('', []) when nothing fits the question."""
    terms = [t for g in T.content_groups(T.parse_query(q)) for t in g if not t.neg]
    cand = list(dict.fromkeys((d["id"], s) for d, _, _, t in found for s in sentences(t)))
    if not cand:
        return "", []
    docs = {d["id"]: d for d, *_ in found}
    cover = np.array([T.score_window(s, terms)[1] / max(1, len(terms)) for _, s in cand])
    try:
        v = _embed(index, [QUERY_PREFIX + q] + [s for _, s in cand])
        sim = v[1:] @ v[0]
    except Exception:
        sim = np.where(cover > 0, 0.6, 0)
    score = sim + 0.15 * cover
    order = np.argsort(-score)
    if sim[order[0]] < 0.6 and cover[order[0]] < 0.5:
        return "", []
    picks, seen = [], []
    for k in order:
        if len(picks) == n or score[k] < score[order[0]] - 0.12:
            break
        words = set(T.index_tokens(cand[k][1]))
        if any(len(words & w) > 0.7 * max(1, min(len(words), len(w))) for w in seen):
            continue                                       # the same statement in another file
        seen.append(words); picks.append(cand[k])
    src, lines = {}, []
    for i, s in picks:
        d = docs[i]
        x = src.setdefault(i, dict(n=len(src) + 1, doc_id=i, name=d["name"], link=d["web_link"], quotes=[]))
        x["quotes"].append(s)
        lines.append(f"- {s} [{x['n']}]")
    return "\n".join(lines), list(src.values())


def summary(index, text, n=5):
    """The sentences closest to the document as a whole, in their original order."""
    ss = sentences(text[:120_000])[:400]
    if len(ss) > n:
        try:
            v = _embed(index, ss)
            mid = v.mean(0) / np.linalg.norm(v.mean(0))
            rel, pick = v @ mid, []
            while len(pick) < n:                           # relevant, but not the same thing twice
                s = rel - (0.5 * (v @ v[pick].T).max(1) if pick else 0)
                s[pick] = -9
                pick.append(int(np.argmax(s)))
        except Exception:
            pick = range(n)
        ss = [ss[k] for k in sorted(pick)]
    return "\n".join("- " + s for s in ss)


def action_items(text):
    """Lines listed under a heading such as "Action items" or "Open items"."""
    out, on = [], False
    for line in text.split("\n"):
        l = line.strip().strip("*#").strip()
        if re.fullmatch(r"(?i)(action items|next steps|open items|follow-?ups?|to do):?", l):
            on = True
        elif on and re.match(r"[-•*]|\d+[.)]", line.strip()):
            s = re.sub(r"^([-•*]|\d+[.)])\s*", "", line.strip()).rstrip(".")
            if len(s) > 8:
                out.append(s)
        elif on and l:
            on = False
    return out
