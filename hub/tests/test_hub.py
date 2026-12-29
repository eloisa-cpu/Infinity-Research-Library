"""Run with:  python tests/test_hub.py      Everything here uses made-up data and local stand-ins for Google, Asana and the AI."""
import hashlib, http.server, json, os, sys, tempfile, threading, time, types, unittest, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ASANA_TOKEN", "HUB_ALLOWED_DOMAINS", "HUB_ADMIN_EMAILS"):
    os.environ.pop(k, None)
import numpy as np
from fastapi.testclient import TestClient
from app import extract, textproc as T
from app.config import DRIVE_SCOPE, Settings
from app.main import create_app
from demo import data as D

H = {"X-Hub": "1"}
ALL = {f["id"] for f in D.FILES}


class FakeEmbedder:
    """Bag of words, so tests need no model download. The real model is checked by test_model below when it is present."""
    def embed(self, texts, batch=16):
        out = []
        for t in texts:
            v = np.zeros(384, np.float32)
            for w in T.index_tokens(t):
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 384] += 1
            v = 0.7 * v / max(1e-9, np.linalg.norm(v))
            v[383] += 0.714                      # like the real model, unrelated texts still score about 0.5
            out.append(v / np.linalg.norm(v))
        return out


# ------------------------------------------------------------------ stand-in for Google Drive, tokeninfo and Asana
G = types.SimpleNamespace(files={}, share={}, log=[], tokens={}, asana=[], fail=0)


def reset_google():
    m = lambda b: hashlib.md5(b).hexdigest()
    pdf = D.pdf(D.SOW)
    G.files = {
        "folder-000000000001": dict(name="Partner folder", mimeType=extract.FOLDER, kids=["shortcut-0000000001", "sow-00000000000001", "sow-copy-000000001"]),
        "shortcut-0000000001": dict(name="Standup", mimeType=extract.SHORTCUT, shortcutDetails={"targetId": "standup-0000000001"}),
        "standup-0000000001": dict(name="Partner | Standup", mimeType=extract.GDOC, body=D.STANDUP.encode()),
        "sow-00000000000001": dict(name="Pilot SOW (signed).pdf", mimeType="application/pdf", md5Checksum=m(pdf), body=pdf),
        "sow-copy-000000001": dict(name="Copy of Pilot SOW.pdf", mimeType="application/pdf", md5Checksum=m(pdf), body=pdf),
    }
    for k, f in G.files.items():
        f.update(id=k, modifiedTime="2026-01-02T00:00:00Z", webViewLink="https://drive.google.com/x", trashed=False)
    G.tokens = {"tok-lead": "lead@corp.test", "tok-res": "res@corp.test", "tok-out": "out@other.test", "tok-app": "lead@corp.test", "tok-noscope": "lead@corp.test"}
    G.share = {"lead@corp.test": set(G.files), "res@corp.test": {"standup-0000000001"}, "out@other.test": set()}
    G.log, G.asana, G.fail = [], [], 0


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, obj, raw=None):
        b = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        G.log.append(("POST", self.path))
        if self.path == "/tokeninfo":
            t = urllib.parse.parse_qs(body)["access_token"][0]
            if t not in G.tokens:
                return self.send(400, {"error": "invalid_token"})
            return self.send(200, dict(aud="other-app" if t == "tok-app" else "client-1", azp="client-1", scope="openid" if t == "tok-noscope" else "openid " + DRIVE_SCOPE, expires_in="3599"))
        if self.path.startswith("/asana/tasks"):
            G.asana.append(json.loads(body)["data"])
            return self.send(201, {"data": dict(gid="900", name=G.asana[-1]["name"], permalink_url="https://app.asana.com/0/0/900")})
        self.send(405, {})

    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        G.log.append(("GET", self.path))
        if u.path.startswith("/asana/"):
            if u.path.endswith("/projects/77/tasks"):
                return self.send(200, {"data": [dict(gid="5", name="Ship kernels", completed=False, due_on="2030-01-01", assignee={"name": "Robin"}, projects=[{"name": "Pilot"}], permalink_url="https://app.asana.com/0/77/5")]})
            return self.send(200, {"data": []})
        who = G.tokens.get(self.headers.get("Authorization", "")[7:])
        if not who:
            return self.send(401, {"error": {"code": 401}})
        if G.fail:
            G.fail -= 1; return self.send(503, {})
        p = u.path.replace("/drive/v3", "")
        if p == "/about":
            return self.send(200, {"user": {"displayName": who.split("@")[0].title(), "emailAddress": who}})
        pub = lambda f: {k: v for k, v in f.items() if k not in ("body", "kids")}
        if p == "/files":
            parent = q["q"].split("'")[1] if "in parents" in q["q"] else None
            ids = G.files[parent]["kids"] if parent else list(G.files)
            return self.send(200, {"files": [pub(G.files[i]) for i in ids if i in G.share[who]]})
        parts = p.split("/")
        f = G.files.get(parts[2])
        if not f or f["id"] not in G.share[who]:
            return self.send(404, {"error": {"errors": [{"reason": "notFound"}]}})
        if p.endswith("/export"):
            return self.send(200, None, f["body"] if q["mimeType"] == "text/plain" else D.pdf(f["body"].decode()))
        if q.get("alt") == "media":
            return self.send(200, None, f["body"]) if not f["mimeType"].startswith("application/vnd.google") else self.send(403, {})
        self.send(200, pub(f))


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_port}"


def wait(app):
    for _ in range(400):
        if not app.state.index.job["running"]:
            return app.state.index.job
        time.sleep(0.02)
    raise AssertionError("sync did not finish")


class FakeAI:
    """Records what would be sent to the AI provider, and answers with one real citation of each document."""
    api_key = "x"; auth_token = credentials = None

    def __init__(self):
        self.sent, self.stop, self.parsed = [], "end_turn", None
        self.beta = types.SimpleNamespace(messages=self)

    def _msg(self, kw):
        self.sent.append(kw)
        c = kw["messages"][-1]["content"]
        docs = [b for b in c if b["type"] == "document"] if isinstance(c, list) else []
        N = types.SimpleNamespace
        blocks = [N(type="thinking", thinking="")]
        for i, d in enumerate(docs):
            cite = N(document_index=i, cited_text=d["source"]["data"][:80]) if d["source"]["type"] == "text" else \
                N(document_index=i, start_block_index=0, cited_text=d["source"]["content"][0]["text"])
            blocks.append(N(type="text", text=f"Fact {i}. ", citations=[cite]))
        return N(content=blocks, stop_reason=self.stop, model="fake", parsed_output=self.parsed)

    def stream(self, **kw):
        m = self._msg(kw)

        class C:
            def __enter__(s): return types.SimpleNamespace(get_final_message=lambda: m)
            def __exit__(s, *a): return False
        return C()

    def parse(self, output_format=None, **kw):
        return self._msg(kw)


def demo_app(ai=None):
    cfg = Settings(demo=True, data_dir=tempfile.mkdtemp())
    cfg.sample_dir = None
    cfg.asana_token = "a-real-token"            # sample mode must ignore it
    app = create_app(cfg, ai_client=ai, embedder=FakeEmbedder())
    c = {}
    for r in ("admin", "exec", "ops", "research", "ir"):
        c[r] = TestClient(app); assert c[r].post("/api/demo-session", json={"email": f"{r}@example.com"}, headers=H).status_code == 200
    wait(app)
    return app, c


class Text(unittest.TestCase):
    def test_query_syntax(self):
        g = T.parse_query('alpha "two words" -beta OR gamma*')
        self.assertEqual([[(t.text, t.phrase, t.neg) for t in x] for x in g], [[("alpha", False, False), ("two words", True, False), ("beta", False, True)], [("gamma*", False, False)]])
        self.assertTrue(T.parse_query("gamma*")[0][0].re.search("gammas"))
        self.assertFalse(T.parse_query("art")[0][0].re.search("party"))
        for w, s in (("agreements", "agreement"), ("company", "companies"), ("companies", "company")):
            self.assertTrue(T.parse_query(w)[0][0].re.search(s), w)

    def test_dates_match_every_spelling(self):
        for q in ("2026-10-26", "October 26, 2026", "Oct 26 2026", "10/26/26"):
            t = T.parse_query(q)[0]
            self.assertEqual(len(t), 1, q)
            for s in ("2026-10-26", "(10-26-26)", "October 26, 2026", "Oct. 26th, 2026", "10/26/2026"):
                self.assertTrue(t[0].re.search(s), (q, s))
            self.assertFalse(t[0].re.search("2026-10-27"))

    def test_windows_cover_text(self):
        for t in ("One. Two three. " * 300, "word " * 3000, "x" * 5000, "a | b\n" * 900):
            cov = set()
            for a, b in T.chunk_spans(t):
                self.assertLessEqual(b - a, 1100 * 2.6); cov.update(range(a, b))
            self.assertTrue(all(i in cov or t[i].isspace() for i in range(len(t))))

    def test_extract(self):
        for mime, data, want in ((extract.PDF, D.pdf(D.SOW), "Osprey 7B"), (extract.DOCX, D._docx(D.KERNEL), "Quantisation"), (extract.XLSX, D._xlsx({"A": [["Dana Whitlock"]]}), "Dana Whitlock")):
            self.assertIn(want, extract.to_text(data, mime))


class Demo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ai = FakeAI(); cls.app, cls.c = demo_app(cls.ai)

    def ids(self, who):
        return {d["id"] for d in self.c[who].get("/api/documents").json()}

    def test_roles_and_drive_access(self):
        self.assertEqual(self.ids("admin"), ALL)
        # Operations: no investor section, and Drive refuses the payments sheet
        self.assertEqual(self.ids("ops"), ALL - {"demo-payments-0001", "demo-board-0000001"})
        # Research: no contract, brief, finance; the unconfirmed blog draft counts as unclassified
        self.assertEqual(self.ids("research"), {"demo-standup-00001", "demo-kernels-00001"})
        self.assertEqual(self.ids("ir"), {"demo-board-0000001"})
        r = self.c["research"]
        for p in ("", "/file"):
            self.assertEqual(r.get("/api/documents/demo-sow-000000001" + p).status_code, 404)
        self.assertEqual(r.post("/api/documents/demo-sow-000000001/summary", headers=H).status_code, 404)
        self.assertEqual(r.get("/api/companies/harbor-peak-ventures").status_code, 404)
        self.assertEqual(r.get("/api/admin").status_code, 403)
        self.assertEqual(r.post("/api/companies", json={"name": "X", "kind": "Partner"}, headers=H).status_code, 403)
        self.assertEqual(TestClient(self.app).get("/api/documents").status_code, 401)

    def test_no_leak_anywhere(self):
        """Nothing a Research user can load mentions contract terms."""
        r, blob = self.c["research"], ""
        for p in ("/api/dashboard", "/api/companies", "/api/companies/northwind-silicon", "/api/projects", "/api/documents", "/api/sync", "/api/me",
                  "/api/search?q=80,000", "/api/search?q=payment period clause 5.1", "/api/search?q=statement of work fees&mode=semantic", "/api/search?q=invoice&mode=exact"):
            x = r.get(p); self.assertEqual(x.status_code, 200, p); blob += x.text
        self.ai.sent.clear()
        blob += r.post("/api/ask", json={"question": "What are the fees and the open clause in the contract?", "company_id": "northwind-silicon"}, headers=H).text
        blob += json.dumps(self.ai.sent[0]["messages"], default=str)
        blob = blob.replace("What are the fees and the open clause in the contract?", "").replace("Reply on MSA clause 5.1", "")   # the demo Asana task itself
        for w in ("80,000", "30,000", "payment period", "Lee Marsh", "NW-001", "SOW (signed)", "Harbor Peak"):
            self.assertNotIn(w, blob)

    def test_profile(self):
        d = self.c["exec"].get("/api/companies/northwind-silicon").json()
        self.assertEqual({k: len(v) for k, v in d["records"].items() if v}, dict(contact=2, agreement=3, update=2, project=1, deadline=2, openitem=1, technical=1))
        self.assertTrue(all(r["source_name"] for v in d["records"].values() for r in v))
        self.assertEqual(len(d["tasks"]), 4)

    def test_search_modes(self):
        a = self.c["admin"]
        s = lambda q, m="hybrid": a.get("/api/search", params=dict(q=q, mode=m)).json()
        r = s('"length of the payment period"', "exact")["results"]
        self.assertEqual([x["id"] for x in r], ["demo-brief-0000001"])
        sn = r[0]["snippets"][0]
        self.assertIn("length of the payment period", [sn["text"][x:y] for x, y in sn["marks"]])
        self.assertIn("Contains", r[0]["why"][0])
        self.assertEqual(s("memory bandwidth decode kernels")["results"][0]["id"], "demo-kernels-00001")
        self.assertTrue(s("memory bandwidth decode kernels", "semantic")["results"][0]["semantic"])
        self.assertNotIn("demo-kernels-00001", [x["id"] for x in s("decode -quantisation", "exact")["results"]])
        self.assertEqual(s("zzzqqq", "exact")["results"], [])
        self.assertEqual(a.get("/api/search?q=x&mode=bad").status_code, 400)

    def test_ai_answer(self):
        self.ai.sent.clear()
        r = self.c["exec"].post("/api/ask", json={"question": "How fast is Osprey decode?", "company_id": "northwind-silicon"}, headers=H).json()
        self.assertEqual(r["mode"], "ai"); self.assertTrue(r["sources"]); self.assertIn("[1]", r["answer"])
        self.assertTrue(all(s["quotes"] and (s["doc_id"] in ALL or s["doc_id"] is None) for s in r["sources"]))
        kw = self.ai.sent[0]
        self.assertEqual(kw["model"], "claude-opus-5-6"); self.assertNotIn("tools", kw)
        self.ai.stop = "refusal"
        try:
            self.assertEqual(self.c["exec"].post("/api/ask", json={"question": "Osprey decode"}, headers=H).status_code, 503)
        finally:
            self.ai.stop = "end_turn"

    def test_ai_switched_off_sends_nothing(self):
        a = self.c["admin"]
        self.assertEqual(self.c["exec"].patch("/api/companies/northwind-silicon", json={"ai_allowed": True}, headers=H).status_code, 403)
        a.patch("/api/companies/northwind-silicon", json={"ai_allowed": False}, headers=H)
        try:
            self.ai.sent.clear()
            r = a.post("/api/ask", json={"question": "Osprey decode latency", "company_id": "northwind-silicon"}, headers=H).json()
            self.assertEqual((r["mode"], self.ai.sent), ("local", [])); self.assertIn("switched off", r["note"])
            self.assertEqual(a.post("/api/documents/demo-kernels-00001/summary", headers=H).json()["summary_source"], "local")
            self.assertEqual(a.post("/api/tasks/suggest", json={"company_id": "northwind-silicon"}, headers=H).json()["added"], 3)
            self.assertEqual(a.post("/api/documents/demo-kernels-00001/classify", headers=H).json()["source"], "rules")
            self.assertEqual(self.ai.sent, [])
        finally:
            a.patch("/api/companies/northwind-silicon", json={"ai_allowed": True}, headers=H)

    def test_download_keeps_original(self):
        r = self.c["admin"].get("/api/documents/demo-kernels-00001/file")
        self.assertEqual(r.content, self.app.state.demo.files["demo-kernels-00001"]["data"]); self.assertIn("SAMPLE%20-%20Decode%20kernel%20notes.docx", r.headers["content-disposition"])
        r = self.c["admin"].get("/api/documents/demo-brief-0000001/file?format=docx")
        self.assertIn(".docx", r.headers["content-disposition"]); self.assertIn("clause 5.1", extract.docx_text(r.content))
        self.assertEqual(self.c["admin"].get("/api/documents/demo-brief-0000001/file?format=exe").status_code, 400)

    def test_view_as_only_reduces(self):
        app, c = demo_app()
        a = c["admin"]
        a.post("/api/view-as", json={"role": "Research"}, headers=H)
        self.assertEqual({d["id"] for d in a.get("/api/documents").json()}, {"demo-standup-00001", "demo-kernels-00001"})
        self.assertEqual(a.get("/api/admin").status_code, 403)
        a.post("/api/view-as", json={"role": None}, headers=H)
        self.assertEqual(a.get("/api/admin").status_code, 200)
        self.assertEqual(c["research"].post("/api/view-as", json={"role": "Admin"}, headers=H).status_code, 403)
        # switching a person off ends their session
        a.put("/api/admin/users", json=dict(email="ops@example.com", role="Operations", active=False), headers=H)
        self.assertEqual(c["ops"].get("/api/me").status_code, 401)
        # without AI the assistant shows passages and says so
        r = c["exec"].post("/api/ask", json={"question": "Osprey decode latency"}, headers=H).json()
        self.assertEqual(r["mode"], "local"); self.assertIn("No AI provider", r["note"])
        # every sentence is quoted word for word from its source
        for s in r["sources"]:
            t = " ".join(c["exec"].get("/api/documents/" + s["doc_id"]).json()["text"].split())
            self.assertTrue(all(q in t for q in s["quotes"]))
        self.assertEqual(c["exec"].post("/api/ask", json={"question": "zzzqqq xylophone"}, headers=H).json()["mode"], "none")

    def test_task_needs_approval(self):
        from app.ai import TaskIdea, TaskIdeas
        app, c = demo_app(FakeAI())
        app.state.ai.client.parsed = TaskIdeas(tasks=[TaskIdea(title="Confirm attendees", notes="", due="", source_number=1)])
        e = c["exec"]
        n = len(e.get("/api/tasks").json()["tasks"])
        self.assertEqual(e.post("/api/tasks/suggest", json={"company_id": "northwind-silicon"}, headers=H).json()["added"], 1)
        t = e.get("/api/tasks").json()
        self.assertEqual((len(t["tasks"]), len(t["drafts"])), (n, 1))
        u = f"/api/tasks/drafts/{t['drafts'][0]['id']}/approve"
        self.assertEqual(c["research"].post(u, json={}, headers=H).status_code, 403)
        self.assertEqual(e.post(u, json={}, headers=H).status_code, 200)
        self.assertEqual(e.post(u, json={}, headers=H).status_code, 404)
        self.assertEqual(len(e.get("/api/tasks").json()["tasks"]), n + 1)

    def test_sample_mode_is_labelled_and_separate(self):
        a = self.c["admin"]
        self.assertTrue(all(d["name"].startswith("SAMPLE - ") for d in a.get("/api/documents").json()))
        for i in ALL:
            self.assertIn("SAMPLE DOCUMENT", a.get("/api/documents/" + i).json()["text"])
        self.assertEqual(a.post("/api/session", json={"access_token": "x"}, headers=H).status_code, 400)
        self.assertTrue(self.app.state.db.con.execute("PRAGMA database_list").fetchone()[2].endswith("demo.db"))
        self.assertTrue(all(t["url"].startswith("sample:") for t in a.get("/api/tasks").json()["tasks"]))
        for mode, want in (("live", False), ("", True), ("sample", True)):
            os.environ["HUB_MODE"] = mode; self.assertEqual(Settings().demo, want)
        del os.environ["HUB_MODE"]

    def test_other_sites_cannot_act(self):
        self.assertEqual(self.c["admin"].delete("/api/session").status_code, 403)
        self.assertEqual(self.c["admin"].get("/api/me", headers={"Host": "evil.example"}).status_code, 400)


class Google(unittest.TestCase):
    def setUp(self):
        reset_google()
        cfg = Settings(demo=False, data_dir=tempfile.mkdtemp())
        cfg.client_id, cfg.drive_base, cfg.tokeninfo_url, cfg.asana_base, cfg.asana_token, cfg.asana_workspace = "client-1", BASE, BASE + "/tokeninfo", BASE + "/asana", "pat", "1"
        cfg.seed_path = "/nonexistent"
        self.app = create_app(cfg, embedder=FakeEmbedder())

    def login(self, tok, want=200):
        c = TestClient(self.app); r = c.post("/api/session", json={"access_token": tok}, headers=H)
        self.assertEqual(r.status_code, want, r.text); return c

    def setup_docs(self):
        c = self.login("tok-lead")
        c.post("/api/companies", json=dict(name="Pilot Co", kind="Partner"), headers=H)
        r = c.get("/api/drive", params={"folder": "https://drive.google.com/drive/folders/folder-000000000001"}).json()
        # the shortcut resolves to its target, and the identical copy is shown once
        self.assertEqual([(f["id"], f["copies"]) for f in r["files"]], [("standup-0000000001", 0), ("sow-00000000000001", 1)])
        self.assertEqual(c.post("/api/drive/add", json=dict(ids=[f["id"] for f in r["files"]], company_id="pilot-co"), headers=H).json()["added"], 2)
        j = wait(self.app); self.assertEqual((j["updated"], j["errors"]), (2, []))
        return c

    def test_sign_in_rules(self):
        self.login("nonsense", 401); self.login("tok-app", 401); self.login("tok-noscope", 403)
        c = self.login("tok-lead"); self.assertEqual(c.get("/api/me").json()["role"], "Admin")
        self.login("tok-res", 403)                                   # not invited
        c.put("/api/admin/users", json=dict(email="res@corp.test", role="Research"), headers=H)
        self.login("tok-res"); self.login("tok-out", 403)

    def test_sync_search_and_real_drive_permissions(self):
        c = self.setup_docs()
        G.log.clear()
        c.post("/api/sync", headers=H); j = wait(self.app)
        self.assertEqual((j["updated"], j["unchanged"]), (0, 2))
        self.assertFalse([p for _, p in G.log if "export" in p or "alt=media" in p])     # unchanged files are not read again
        G.files["standup-0000000001"].update(body=b"Now about zebras.", modifiedTime="2026-02-01T00:00:00Z")
        c.post("/api/sync", headers=H); self.assertEqual(wait(self.app)["updated"], 1)
        self.assertEqual(c.get("/api/search?q=zebras&mode=exact").json()["results"][0]["id"], "standup-0000000001")
        self.assertEqual(c.get("/api/search?q=merged&mode=exact").json()["results"], [])
        # Executive role allows everything, but Drive shares only one of the files with this person
        c.put("/api/admin/users", json=dict(email="res@corp.test", role="Executive"), headers=H)
        r = self.login("tok-res")
        self.assertEqual([d["id"] for d in r.get("/api/documents").json()], ["standup-0000000001"])
        self.assertEqual(r.get("/api/search?q=gate&mode=exact").json()["results"], [])
        self.assertEqual(r.get("/api/documents/sow-00000000000001/file").status_code, 404)

    def test_prepared_documents_sync_at_sign_in(self):
        from app.main import load_seed
        load_seed(self.app.state.db, {"companies": [dict(id="p", name="P", kind="Partner", documents=[dict(id="standup-0000000001", name="S", class_status="suggested"), dict(id="not-shared-00000001", name="N")])]})
        c = self.login("tok-lead"); j = wait(self.app)
        self.assertEqual((j["updated"], j["errors"]), (1, []))
        self.assertEqual([(d["id"], d["sync_status"], d["class_status"]) for d in c.get("/api/documents").json()], [("standup-0000000001", "ok", "suggested")])

    def test_originals_never_change(self):
        before = {k: hashlib.md5(f.get("body", b"")).hexdigest() for k, f in G.files.items()}
        c = self.setup_docs()
        r = c.get("/api/documents/sow-00000000000001/file"); self.assertEqual(hashlib.md5(r.content).hexdigest(), before["sow-00000000000001"])
        self.assertEqual(c.get("/api/documents/standup-0000000001/file?preview=true").content[:4], b"%PDF")
        c.patch("/api/documents/sow-00000000000001", json=dict(doc_type="Contract"), headers=H)
        c.delete("/api/documents/sow-00000000000001", headers=H)
        self.assertEqual({m for m, p in G.log if p.startswith("/drive")}, {"GET"})
        self.assertEqual({k: hashlib.md5(f.get("body", b"")).hexdigest() for k, f in G.files.items()}, before)

    def test_drive_trouble_hides_rather_than_shows(self):
        c = self.setup_docs()
        s = next(iter(self.app.state.sessions.d.values())); s.ok.clear(); s.drive.tries = 1
        G.fail = 2; self.assertEqual(c.get("/api/documents").json(), [])
        self.assertEqual(len(c.get("/api/documents").json()), 2)
        s.ok.clear(); G.tokens.pop("tok-lead")
        r = c.get("/api/documents"); self.assertEqual((r.status_code, r.json()["code"]), (401, "signin"))

    def test_token_not_stored_or_returned(self):
        c = self.setup_docs()
        for r in ("/api/me", "/api/config", "/api/admin", "/"):
            self.assertNotIn("tok-lead", c.get(r).text); self.assertNotIn('"pat"', c.get(r).text)
        d = os.path.dirname(self.app.state.db.con.execute("PRAGMA database_list").fetchone()[2])
        for f in os.listdir(d):
            with open(os.path.join(d, f), "rb") as fh:
                self.assertNotIn(b"tok-lead", fh.read())

    def test_asana(self):
        c = self.login("tok-lead")
        c.post("/api/companies", json=dict(name="Pilot Co", kind="Partner"), headers=H)
        self.assertEqual(c.patch("/api/companies/pilot-co", json={"asana": {"projects": ["https://app.asana.com/1/1/project/77/list/3"]}}, headers=H).status_code, 200)
        t = c.get("/api/tasks").json()["tasks"]
        self.assertEqual([(x["title"], x["assignee"], x["due"], x["project"], x["url"]) for x in t], [("Ship kernels", "Robin", "2030-01-01", "Pilot", "https://app.asana.com/0/77/5")])
        i = c.post("/api/tasks/drafts", json=dict(company_id="pilot-co", title="New one"), headers=H).json()["id"]
        self.assertEqual(G.asana, [])
        c.post(f"/api/tasks/drafts/{i}/approve", json={"title": "Edited"}, headers=H)
        self.assertEqual(G.asana, [{"name": "Edited", "notes": "", "projects": ["77"]}])


class Model(unittest.TestCase):
    def test_model(self):
        from app.embedding import MODEL_ID, Embedder
        d = Settings().model_dir
        if not os.path.exists(os.path.join(d, "models", MODEL_ID, "onnx", "model_quantized.onnx")):
            self.skipTest("the model has not been downloaded yet")
        a, b, c = Embedder(d).embed(["speeding up token generation", "Decode latency fell after we merged the reads.", "The caterer needs the lunch order."])
        self.assertGreater(a @ b, a @ c)


if __name__ == "__main__":
    unittest.main(verbosity=1)
