"""Sync chosen Drive documents into the local search index. Unchanged files are skipped; files are never written to disk."""
import re, threading, traceback
import numpy as np
from . import extract, textproc as T
from .db import now

RULES = [   # (type, words in the title, words in the opening text)
    ("Contract", r"\b(msa|sow|nda|mou|agreement|contract|amendment|statement of work|addendum|legal)\b", r"\b(hereinafter|governing law|this agreement|statement of work)\b"),
    ("Finance", r"\b(invoice|payment|budget|forecast|pricing|revenue|billing)s?\b", r"\b(invoice (no|number)|amount due|remittance)\b"),
    ("Relationship brief", r"\b(one[- ]?pager|brief|account overview|partnership (overview|summary))\b", r"$^"),
    ("People", r"\b(org(anization)? chart|contacts?|directory|roster)\b", r"$^"),
    ("Marketing", r"\b(blog|press|launch|announcement|case study|website|newsletter)\b", r"\b(for immediate release|press release)\b"),
    ("Meeting notes", r"\b(stand-?up|meeting|call|sync|1:1|transcript|notes|calendar)\b|\(\d\d-\d\d-\d\d\)", r"\b(attendees|transcript|action items)\b"),
    ("Technical", r"\b(benchmark|kernel|compiler|architecture|design|spec|research|paper|evaluation|performance)s?\b", r"\b(latency|throughput|quantization|abstract)\b"),
    ("Project", r"\b(roadmap|plan|project|milestones?|tasks?|timeline)\b", r"$^"),
]


def suggest_rules(name, text, companies=()):
    head = text[:4000]
    typ = next((t for t, a, _ in RULES if re.search(a, name.replace("_", " "), re.I)), None) or \
        next((t for t, _, b in RULES if re.search(b, head, re.I)), "Other")
    words = {}
    for w in T.index_tokens(text[:200_000]):
        if not w.isdigit() and len(w) > 3:
            words[w] = words.get(w, 0) + 1
    kw = [w for w, n in sorted(words.items(), key=lambda x: -x[1]) if n > 1][:8]
    comp = next((c["id"] for c in companies if re.search(re.escape(c["name"]), name + " " + head, re.I)), None)
    return dict(doc_type=typ, topic="", doc_date=T.find_date(name) or T.find_date(head), people=[], project="", keywords=kw, company_id=comp)


class Index:
    def __init__(self, db, settings, embedder=None):
        self.db, self.cfg = db, settings
        self._emb, self.model_error = embedder, ""
        self.lock = threading.Lock()
        self._cache = None
        self.job = dict(running=False, done=0, total=0, current="", errors=[], finished="", note="", updated=0, unchanged=0)

    def embedder(self):
        with self.lock:
            if self._emb is None:
                from .embedding import Embedder, ensure
                self._emb = Embedder(ensure(self.cfg.model_dir), threads=2)
                self.model_error = ""
            return self._emb

    def matrix(self):
        """(doc ids per chunk, spans, vectors), kept in memory and rebuilt after a change."""
        c = self._cache
        if c is None:
            rows = self.db.all("SELECT doc_id,a,b,vec FROM chunks WHERE vec IS NOT NULL")
            v = np.stack([np.frombuffer(r["vec"], np.float32) for r in rows]) if rows else np.zeros((0, 384), np.float32)
            c = self._cache = ([r["doc_id"] for r in rows], [(r["a"], r["b"]) for r in rows], v)
        return c

    # ---- choosing documents
    def add(self, f, email, company_id=None, meta=None):
        """Register a Drive file (metadata only). Existing entries keep their classification."""
        if self.db.one("SELECT id FROM documents WHERE id=?", f["id"]):
            return False
        d = dict(id=f["id"], name=f["name"], mime=f["mimeType"], modified=f.get("modifiedTime"), md5=f.get("md5Checksum"),
                 size=int(f.get("size") or 0), web_link=f.get("webViewLink"), company_id=company_id, added_by=email, added=now())
        d.update(meta or {})
        self.db.insert("documents", d)
        return True

    def remove(self, fid):
        self.db.run("DELETE FROM chunks WHERE doc_id=?", fid)
        self.db.run("DELETE FROM documents WHERE id=?", fid)
        self._cache = None

    # ---- syncing
    def start(self, drive, ids=None, force=False):
        with self.lock:
            if self.job["running"]:
                return False
            self.job = dict(running=True, done=0, total=0, current="", errors=[], finished="", note="", updated=0, unchanged=0)
        threading.Thread(target=self.run, args=(drive, ids, force), daemon=True).start()
        return True

    def run(self, drive, ids=None, force=False):
        j = self.job
        try:
            ids = ids or [r["id"] for r in self.db.all("SELECT id FROM documents")]
            j["total"] = len(ids)
            for i in ids:                    # text first, so exact search works while the model is still loading
                try:
                    j["updated" if self.sync_one(drive, i, force) else "unchanged"] += 1
                except Exception as e:
                    msg = str(e) or type(e).__name__
                    d = self.db.one("SELECT name FROM documents WHERE id=?", i)
                    self.db.update("documents", "id", i, dict(sync_status="error", sync_error=msg[:300]))
                    j["errors"].append(f"{(d or {}).get('name') or i}: {msg[:200]}")
                    if getattr(e, "status", 0) == 401:
                        break
                    if not hasattr(e, "status"):
                        traceback.print_exc()
                j["done"] += 1
            self.embed_missing()
        finally:
            self._cache = None
            j.update(running=False, current="", finished=now())

    def embed_missing(self):
        rows = self.db.all("SELECT c.id,c.doc_id,c.a,c.b,d.name,d.text FROM chunks c JOIN documents d ON d.id=c.doc_id WHERE c.vec IS NULL")
        if not rows:
            return
        self.job["current"] = "Preparing meaning search (the first run downloads a model of about 35 MB)"
        try:
            vecs = self.embedder().embed([r["name"] + "\n" + r["text"][r["a"]:r["b"]] for r in rows])
        except Exception as e:
            self.model_error = f"{type(e).__name__}: {e}"
            self.job["note"] = "Meaning search is unavailable because its model could not be loaded. Exact search works."
            return
        self.db.many("UPDATE chunks SET vec=? WHERE id=?", [(v.tobytes(), r["id"]) for r, v in zip(rows, vecs)])

    def sync_one(self, drive, fid, force=False):
        old = self.db.one("SELECT * FROM documents WHERE id=?", fid)
        self.job["current"] = old["name"] or fid
        f = drive.get(fid)
        version = f"{f.get('md5Checksum') or ''}|{f.get('modifiedTime') or ''}"
        if f.get("trashed"):
            raise ValueError("This file is in the Drive trash")
        base = dict(name=f["name"], mime=f["mimeType"], modified=f.get("modifiedTime"), md5=f.get("md5Checksum"),
                    size=int(f.get("size") or 0), web_link=f.get("webViewLink"))
        # same bytes (md5) or, for Google-native files, same modified time: nothing to read again
        same = old["version"] and (old["version"] == version or (f.get("md5Checksum") and old["version"].split("|")[0] == f["md5Checksum"]))
        if same and not force and old["sync_status"] == "ok":
            self.db.update("documents", "id", fid, dict(base, version=version))
            return False
        if not extract.supported(f["mimeType"], f["name"]):
            self.db.update("documents", "id", fid, dict(base, version=version, sync_status="no text", sync_error="This file type can be opened but not searched"))
            return True
        data, mime = drive.content(f)
        text = extract.to_text(data, mime, f["name"])
        spans = T.chunk_spans(text) if text else []
        d = dict(base, version=version, text=text, indexed_at=now(), sync_status="ok" if text else "no text",
                 sync_error="" if text else "No text found (this may be a scan)", summary=None, summary_source=None)
        if old["class_status"] in ("none", None) or not old["class_status"]:
            s = suggest_rules(f["name"], text, self.db.all("SELECT id,name FROM companies"))
            if old["company_id"]:
                s.pop("company_id")
            d.update(s, class_status="suggested", class_source="rules")
        with self.db.lock:
            self.db.update("documents", "id", fid, d)
            self.db.run("DELETE FROM chunks WHERE doc_id=?", fid)
            self.db.many("INSERT INTO chunks(doc_id,ord,a,b) VALUES(?,?,?,?)", [(fid, n, a, b) for n, (a, b) in enumerate(spans)])
        self._cache = None
        return True
