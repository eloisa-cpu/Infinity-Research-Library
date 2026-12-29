"""The Hub's web server. Every route goes through viewer(): what a person may not see is never loaded into a response."""
import datetime, json, os, re, secrets, threading, time, urllib.parse
import requests
from fastapi import Body, Cookie, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from . import access, extract, local, search as S
from .access import DEFAULT_ROLES, DOC_TYPES, UNCLASSIFIED, Session, Sessions, Viewer
from .ai import AI, AIError
from .asana import Asana, AsanaError, parse_url
from .config import DRIVE_SCOPE, ROOT, Settings
from .db import DB, now, slug
from .drive import Drive, DriveError, TokenExpired, parse_id
from .index import Index, suggest_rules

KINDS = {"contact", "agreement", "update", "project", "deadline", "openitem", "technical", "note"}
COMPANY_KINDS = ["Partner", "Customer", "Investor", "Vendor", "Prospect"]
CSP = ("default-src 'self'; script-src 'self' https://accounts.google.com/gsi/client; frame-src 'self' blob: https://accounts.google.com/gsi/; "
       "connect-src 'self' https://accounts.google.com/gsi/; style-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/style; "
       "img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")


def load_seed(db, seed):
    """Add companies, facts and chosen documents from a seed file. Companies already in the Hub are left alone."""
    for c in seed.get("companies", []):
        if db.one("SELECT id FROM companies WHERE id=?", c["id"]):
            continue
        recs, docs = c.get("records", []), c.get("documents", [])
        db.insert("companies", {**{k: v for k, v in c.items() if k not in ("records", "documents")}, "created": now(), "updated": now()})
        for r in recs:
            db.insert("records", {"created": now(), "updated": now(), "created_by": "Imported", "category": "Relationship brief", **r, "company_id": c["id"]})
        for d in docs:
            if not db.one("SELECT id FROM documents WHERE id=?", d["id"]):
                db.insert("documents", {"class_status": "confirmed", "class_source": "imported", "added": now(), "added_by": "Imported", **d, "company_id": c["id"]})


def create_app(cfg: Settings, ai_client=None, embedder=None):
    db = DB(cfg.db_path)
    for n, p in DEFAULT_ROLES.items():
        db.run("INSERT OR IGNORE INTO roles VALUES(?,?,1)", n, json.dumps(p))
    db.run("UPDATE documents SET sync_status='pending' WHERE sync_status='syncing'")
    index, sessions, ai, asana = Index(db, cfg, embedder), Sessions(), AI(cfg, ai_client), Asana(cfg)
    demo = None
    if cfg.demo:
        from demo.data import Demo
        # sample dates are counted from the first start, so they stay the same afterwards
        if not db.get("sample_day"):
            db.set("sample_day", datetime.date.today().isoformat())
        demo = Demo(db.get("sample_day"), cfg.sample_dir)
        load_seed(db, demo.seed)
        for u in demo.users:
            db.run("INSERT OR IGNORE INTO users(email,name,role,created) VALUES(?,?,?,?)", u["email"], u["name"], u["role"], now())
        asana = demo.asana(cfg)              # never the real Asana, even when a token is set
    elif os.path.exists(cfg.seed_path):
        with open(cfg.seed_path, encoding="utf-8") as fh:
            load_seed(db, json.load(fh))

    app = FastAPI(title="Infinity Intelligence Hub", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.db, app.state.index, app.state.sessions, app.state.ai = db, index, sessions, ai
    app.state.demo = demo
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])

    @app.middleware("http")
    async def guard(req: Request, call_next):
        # other websites cannot send this header, so they cannot act through a signed-in browser
        if req.method not in ("GET", "HEAD") and req.headers.get("x-hub") != "1":
            return JSONResponse({"detail": "Request not allowed"}, 403)
        r = await call_next(req)
        r.headers.setdefault("Content-Security-Policy", CSP)
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        r.headers["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"     # the Google sign-in window needs this
        if req.url.path.startswith("/api/"):
            r.headers["Cache-Control"] = "no-store"
        else:
            r.headers["Cache-Control"] = "no-cache"
        return r

    @app.exception_handler(TokenExpired)
    async def expired(req, e):
        return JSONResponse({"detail": "Your Google sign-in has expired. Sign in again.", "code": "signin"}, 401)

    @app.exception_handler(DriveError)
    async def derr(req, e):
        return JSONResponse({"detail": str(e)}, 404 if e.status in (403, 404) else 502)

    @app.exception_handler(AIError)
    @app.exception_handler(AsanaError)
    async def uerr(req, e):
        return JSONResponse({"detail": str(e)}, 503)

    # ------------------------------------------------------------ sign-in
    def current(hub_session: str | None = Cookie(None)) -> Session:
        s = sessions.get(hub_session)
        if not s:
            raise HTTPException(401, "Please sign in")
        return s

    def viewer(s: Session = Depends(current)) -> Viewer:
        u = db.one("SELECT * FROM users WHERE email=? AND active=1", s.email)
        if not u:
            raise HTTPException(401, "Please sign in")
        return Viewer(db, s, u)

    def need(section):
        def dep(v: Viewer = Depends(viewer)):
            if not v.section(section):
                raise HTTPException(403, "Your role does not include this section")
            return v
        return dep

    def editor(v: Viewer = Depends(viewer)):
        if not v.edit:
            raise HTTPException(403, "Your role can view but not change this")
        return v

    def admin(v: Viewer = Depends(viewer)):
        if not v.admin:
            raise HTTPException(403, "Only admins can do this")
        return v

    def signed_in(resp, s, name):
        u = db.one("SELECT * FROM users WHERE email=?", s.email)
        db.run("UPDATE users SET last_seen=?, name=? WHERE email=?", now(), name or u["name"], s.email)
        db.audit(s.email, "signed in")
        sessions.add(s)
        resp.set_cookie("hub_session", s.id, httponly=True, samesite="strict", max_age=max(60, int(s.expires - time.time())))
        return {"ok": True}

    @app.get("/api/config")
    def config():
        return dict(client_id=cfg.client_id, scope=DRIVE_SCOPE, demo=cfg.demo, demo_users=demo.users if demo else [])

    @app.post("/api/session")
    def sign_in(resp: Response, access_token: str = Body(embed=True)):
        if cfg.demo:
            raise HTTPException(400, "The Hub is in sample mode. Set HUB_MODE=live in hub/.env to use Google.")
        try:
            r = requests.post(cfg.tokeninfo_url, data={"access_token": access_token}, timeout=20)
        except requests.RequestException:
            raise HTTPException(502, "Google could not be reached to check your sign-in")
        info = r.json() if r.ok else {}
        # a token issued to some other app must not open the Hub
        if not r.ok or cfg.client_id not in (info.get("aud"), info.get("azp")) or info.get("aud") != cfg.client_id:
            raise HTTPException(401, "Google did not confirm this sign-in")
        if DRIVE_SCOPE not in info.get("scope", "").split():
            raise HTTPException(403, "Drive access was not granted. Sign in again and tick the Google Drive box.")
        d = Drive(access_token, cfg.drive_base)
        me = d.about()
        email = me["emailAddress"].lower()
        u = db.one("SELECT * FROM users WHERE email=?", email)
        if not u:
            first = not cfg.admins and not db.one("SELECT email FROM users WHERE role='Admin'")
            if email in cfg.admins or first:
                role = "Admin"
            elif email.split("@")[-1] in cfg.allowed_domains:
                role = "Research"
            else:
                raise HTTPException(403, "This Google account has not been added to the Hub. Ask an admin to add it.")
            db.insert("users", dict(email=email, name=me.get("displayName") or email, role=role, created=now()))
        elif not u["active"]:
            raise HTTPException(403, "This account is switched off in the Hub")
        elif email in cfg.admins and u["role"] != "Admin":
            db.update("users", "email", email, dict(role="Admin"))
        s = Session(email, me.get("displayName"), d, time.time() + max(60, int(info.get("expires_in", 3600)) - 30))
        u = db.one("SELECT * FROM users WHERE email=?", email)
        if Viewer(db, s, u).edit:            # documents chosen but never read: read those this person can open
            todo = s.check_drive([r["id"] for r in db.all("SELECT id FROM documents WHERE sync_status='pending'")])
            if todo:
                index.start(d, sorted(todo))
        return signed_in(resp, s, me.get("displayName"))

    @app.post("/api/demo-session")
    def demo_sign_in(resp: Response, email: str = Body(embed=True)):
        if not demo or email not in {u["email"] for u in demo.users}:
            raise HTTPException(404, "Not available")
        s = Session(email, "", demo.drive(email), time.time() + 8 * 3600)
        if db.one("SELECT id FROM documents WHERE sync_status='pending'"):
            index.start(demo.drive(None))
        return signed_in(resp, s, "")

    @app.delete("/api/session")
    def sign_out(resp: Response, hub_session: str | None = Cookie(None)):
        sessions.drop(hub_session)
        resp.delete_cookie("hub_session")
        return {"ok": True}

    @app.get("/api/me")
    def me(v: Viewer = Depends(viewer)):
        return dict(email=v.email, name=v.name, role=v.role, real_role=v.real_role, is_admin=v.is_admin, admin=v.admin, edit=v.edit,
                    sections=v.policy["sections"], doc_types=v.policy["doc_types"], roles=list(v.roles), all_doc_types=DOC_TYPES,
                    company_kinds=COMPANY_KINDS, ai=ai.ready, ai_model=ai.model if ai.ready else "", asana=asana.ready, demo=cfg.demo,
                    companies=[dict(id=c["id"], name=c["name"], kind=c["kind"]) for c in v.companies.values()], sync=index.job["running"])

    @app.post("/api/view-as")
    def view_as(role: str | None = Body(None, embed=True), v: Viewer = Depends(viewer)):
        if not v.is_admin:
            raise HTTPException(403, "Only admins can do this")
        v.session.view_as = role if role in v.roles and role != v.real_role else None
        return {"ok": True}

    def recent(v, kind, ref):
        db.run("INSERT OR REPLACE INTO recents VALUES(?,?,?,?)", v.email, kind, str(ref), now())

    # ------------------------------------------------------------ dashboard
    def safe_tasks(v, company=None):
        """(tasks, message); never fails the page."""
        cs = [v.companies[company]] if company else list(v.companies.values())
        links = [l for l in db.all("SELECT * FROM task_links ORDER BY id") if l["company_id"] in {c["id"] for c in cs}]
        out, msg, seen = [], "", set()
        for c in cs:
            mine = [l for l in links if l["company_id"] == c["id"]]
            a = c["asana"] or {}
            if asana.ready and (a.get("projects") or a.get("query") or mine):
                try:
                    for t in asana.tasks(a.get("projects") or [], a.get("query") or "", [l["gid"] for l in mine if l["gid"]]):
                        if t["gid"] not in seen:
                            seen.add(t["gid"])
                            out.append(dict(t, company_id=c["id"], link_id=next((l["id"] for l in mine if l["gid"] == t["gid"]), None)))
                except AsanaError as e:
                    msg = str(e)
        for l in links:
            if l["gid"] not in seen:
                out.append(dict(gid=l["gid"], title=l["title"], url=l["url"], assignee="", status="", completed=False, due=None, project=l["project"] or "",
                                company_id=l["company_id"], link_id=l["id"], link_only=True))
        return out, msg or ("" if asana.ready else "Asana is not connected, so only linked tasks are listed, without their live status.")

    @app.get("/api/dashboard")
    def dashboard(v: Viewer = Depends(need("dashboard"))):
        today = datetime.date.today().isoformat()
        recs = v.records()
        docs = sorted(v.docs.values(), key=lambda d: d["modified"] or "", reverse=True)
        up = [dict(kind="deadline", title=r["title"], date=r["date"], company_id=r["company_id"], status=r["status"], id=r["id"])
              for r in recs if r["kind"] in ("deadline", "openitem") and r["date"] and (r["status"] or "").lower() != "done"]
        tasks, msg = safe_tasks(v) if v.section("tasks") else ([], "")
        up += [dict(kind="task", title=t["title"], date=t["due"], company_id=t["company_id"], status=t["status"], url=t["url"], assignee=t["assignee"])
               for t in tasks if t["due"] and not t["completed"]]
        rec = []
        for r in db.all("SELECT * FROM recents WHERE email=? ORDER BY at DESC LIMIT 30", v.email):
            if r["kind"] == "company" and r["ref"] in v.companies:
                rec.append(dict(kind="company", id=r["ref"], title=v.companies[r["ref"]]["name"], at=r["at"]))
            elif r["kind"] == "document" and r["ref"] in v.docs:
                rec.append(dict(kind="document", id=r["ref"], title=v.docs[r["ref"]]["name"], at=r["at"]))
            elif r["kind"] == "project":
                p = next((x for x in recs if str(x["id"]) == r["ref"] and x["kind"] == "project"), None)
                if p:
                    rec.append(dict(kind="project", id=r["ref"], title=p["title"], at=r["at"]))
        comps = [v.company(c) for c in v.companies]
        projects = [r for r in recs if r["kind"] == "project" and (r["status"] or "").lower() not in ("done", "closed", "complete")] if v.section("projects") else []
        return dict(companies=[c for c in comps if c["kind"] != "Investor"], investors=[c for c in comps if c["kind"] == "Investor"],
                    projects=projects, documents=docs[:6], n_documents=len(docs),
                    updates=[r for r in recs if r["kind"] == "update"][:6], open_items=sum(r["kind"] == "openitem" and (r["status"] or "").lower() != "done" for r in recs),
                    upcoming=sorted(up, key=lambda x: x["date"])[:10], today=today, recent=rec[:8], tasks_note=msg)

    # ------------------------------------------------------------ companies, facts, projects
    def company_or_404(v, cid):
        if cid not in v.companies:
            raise HTTPException(404, "Not found")
        return v.companies[cid]

    @app.get("/api/companies")
    def companies(v: Viewer = Depends(viewer)):
        docs, recs = list(v.docs.values()), v.records()
        out = []
        for cid in v.companies:
            c = v.company(cid)
            rs = [r for r in recs if r["company_id"] == cid]
            out.append(dict(c, n_docs=sum(d["company_id"] == cid for d in docs), n_open=sum(r["kind"] == "openitem" and (r["status"] or "").lower() != "done" for r in rs),
                            last=max([r["date"] for r in rs if r["kind"] == "update" and r["date"]], default="")))
        return out

    @app.post("/api/companies")
    def add_company(b: dict = Body(), v: Viewer = Depends(editor)):
        name, kind = str(b.get("name") or "").strip()[:120], b.get("kind")
        if not name or kind not in COMPANY_KINDS:
            raise HTTPException(400, "Enter a name and choose a type")
        cid, n = slug(name), 2
        while db.one("SELECT id FROM companies WHERE id=?", cid):
            cid = f"{slug(name)}-{n}"; n += 1
        db.insert("companies", dict(id=cid, name=name, kind=kind, status=str(b.get("status") or "")[:80], website=clean_url(b.get("website")),
                                    summary=str(b.get("summary") or "")[:4000], asana={"query": name}, created=now(), updated=now()))
        db.audit(v.email, "added company", cid)
        return {"id": cid}

    def clean_url(u):
        u = str(u or "").strip()
        if u and not re.match(r"https?://", u):
            u = "https://" + u
        return u[:500] if re.match(r"https?://[^\s\"'<>]+$", u) else ""

    @app.get("/api/companies/{cid}")
    def company(cid: str, v: Viewer = Depends(viewer)):
        company_or_404(v, cid)
        recent(v, "company", cid)
        recs = v.records(cid)
        tasks, msg = safe_tasks(v, cid) if v.section("tasks") else ([], "")
        return dict(company=v.company(cid), records={k: [r for r in recs if r["kind"] == k] for k in KINDS},
                    documents=[d for d in v.docs.values() if d["company_id"] == cid], tasks=tasks, tasks_note=msg)

    @app.patch("/api/companies/{cid}")
    def edit_company(cid: str, b: dict = Body(), v: Viewer = Depends(editor)):
        c = company_or_404(v, cid)
        up = {k: str(b[k] or "")[:4000] for k in ("name", "status", "summary", "owners") if k in b}
        if "name" in up and not up["name"].strip():
            raise HTTPException(400, "Enter a name")
        if b.get("kind") in COMPANY_KINDS:
            up["kind"] = b["kind"]
        if "website" in b:
            up["website"] = clean_url(b["website"])
        if "summary" in up and up["summary"] != c["summary"]:
            up["summary_source"] = ""
        if "asana" in b:
            a = b["asana"] or {}
            projects = []
            for p in a.get("projects") or []:
                g = parse_url(str(p)).get("project") or (p if re.fullmatch(r"\d+", str(p)) else None)
                if not g:
                    raise HTTPException(400, "That is not an Asana project link")
                projects.append(str(g))
            up["asana"] = dict(projects=projects, query=str(a.get("query") or "")[:100])
        if "ai_allowed" in b or "restricted_roles" in b:
            if not v.admin:
                raise HTTPException(403, "Only admins can change access and AI settings")
            if "ai_allowed" in b:
                up["ai_allowed"] = int(bool(b["ai_allowed"]))
                db.audit(v.email, "AI allowed" if b["ai_allowed"] else "AI switched off", cid)
            if "restricted_roles" in b:
                up["restricted_roles"] = [r for r in b["restricted_roles"] if r in v.roles]
        if up:
            db.update("companies", "id", cid, dict(up, updated=now()))
        return {"ok": True}

    def record_fields(b, v):
        out = {k: (str(b[k]).strip()[:8000] if b[k] else None) for k in ("title", "body", "status", "date", "source_doc") if k in b}
        if out.get("date") and not re.fullmatch(r"\d{4}-\d\d-\d\d", out["date"]):
            raise HTTPException(400, "Use a full date")
        if out.get("source_doc") and out["source_doc"] not in v.docs:
            raise HTTPException(400, "Choose a source document from the library")
        if "data" in b:
            out["data"] = {str(k)[:40]: str(x)[:1000] for k, x in (b["data"] or {}).items() if x}
        if "category" in b:
            if b["category"] not in DOC_TYPES or not v.type_ok(b["category"]):
                raise HTTPException(400, "Choose a category your role can see")
            out["category"] = b["category"]
        return out

    @app.post("/api/records")
    def add_record(b: dict = Body(), v: Viewer = Depends(editor)):
        company_or_404(v, b.get("company_id"))
        f = record_fields(b, v)
        if b.get("kind") not in KINDS or not f.get("title"):
            raise HTTPException(400, "Enter a title")
        i = db.insert("records", {"category": "Relationship brief", **f, "company_id": b["company_id"], "kind": b["kind"], "created_by": v.name or v.email,
                                  "created": now(), "updated": now()})
        db.audit(v.email, "added " + b["kind"], str(i))
        return {"id": i}

    def record_or_404(v, rid):
        r = next((r for r in v.records() if r["id"] == rid), None)
        if not r:
            raise HTTPException(404, "Not found")
        return r

    @app.patch("/api/records/{rid}")
    def edit_record(rid: int, b: dict = Body(), v: Viewer = Depends(editor)):
        record_or_404(v, rid)
        f = record_fields(b, v)
        if "title" in f and not f["title"]:
            raise HTTPException(400, "Enter a title")
        db.update("records", "id", rid, dict(f, updated=now()))
        db.audit(v.email, "edited record", str(rid))
        return {"ok": True}

    @app.delete("/api/records/{rid}")
    def del_record(rid: int, v: Viewer = Depends(editor)):
        r = record_or_404(v, rid)
        db.run("DELETE FROM records WHERE id=?", rid)
        db.audit(v.email, f"deleted {r['kind']}", r["title"])
        return {"ok": True}

    @app.get("/api/projects")
    def projects(v: Viewer = Depends(need("projects"))):
        ps = v.records(kind="project")
        return [dict(p, n_docs=sum(d["project"] == p["title"] for d in v.docs.values())) for p in ps]

    @app.get("/api/projects/{rid}")
    def project(rid: int, v: Viewer = Depends(need("projects"))):
        p = record_or_404(v, rid)
        if p["kind"] != "project":
            raise HTTPException(404, "Not found")
        recent(v, "project", rid)
        rel = [r for r in v.records(p["company_id"]) if (r["data"] or {}).get("project") == p["title"]]
        tasks, msg = safe_tasks(v, p["company_id"]) if v.section("tasks") else ([], "")
        words = [w for w in re.findall(r"\w{4,}", p["title"].lower()) if w not in ("project", "with", "2025", "2026", "2027")]
        return dict(project=p, related=rel, documents=[d for d in v.docs.values() if d["project"] == p["title"]], tasks_note=msg,
                    tasks=[t for t in tasks if p["title"].lower() in t["project"].lower() or any(w in t["title"].lower() for w in words)])

    # ------------------------------------------------------------ documents
    def doc_or_404(v, fid):
        if fid not in v.docs:
            raise HTTPException(404, "This document does not exist or you do not have access to it")
        return v.docs[fid]

    @app.get("/api/documents")
    def documents(v: Viewer = Depends(need("documents"))):
        return sorted(v.docs.values(), key=lambda d: d["modified"] or "", reverse=True)

    @app.get("/api/documents/{fid}")
    def document(fid: str, v: Viewer = Depends(need("documents"))):
        d = doc_or_404(v, fid)
        recent(v, "document", fid)
        x = db.one("SELECT text,summary,summary_source FROM documents WHERE id=?", fid)
        native = extract.EXPORTS.get(d["mime"] or "")
        return dict(d, text=(x["text"] or "")[:200_000], text_length=len(x["text"] or ""), summary=x["summary"], summary_source=x["summary_source"],
                    formats=list(native) if native else ["original"], pdf_preview=d["mime"] == extract.PDF or bool(native and "pdf" in native),
                    used_by=[dict(id=r["id"], title=r["title"], kind=r["kind"], company_id=r["company_id"]) for r in v.records() if r["source_doc"] == fid])

    @app.get("/api/documents/{fid}/file")
    def file(fid: str, format: str = "original", preview: bool = False, v: Viewer = Depends(need("documents"))):
        """The original from Drive, fetched now with this person's own access. Nothing is stored here."""
        doc_or_404(v, fid)
        f = v.session.drive.get(fid)
        native = extract.EXPORTS.get(f["mimeType"])
        name = f["name"]
        if native:
            if preview:
                format = "pdf"
            if format not in native:
                raise HTTPException(400, "Choose one of: " + ", ".join(native))
            data, mime = v.session.drive.export(fid, native[format]), native[format]
            name = name if name.lower().endswith("." + format) else f"{name}.{format}"
        else:
            data, mime = v.session.drive.download(fid), f["mimeType"]
        inline = preview and mime == extract.PDF          # only PDFs open in the page; anything else is a download
        if preview and not inline:
            raise HTTPException(400, "There is no page preview for this file type")
        disp = f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{urllib.parse.quote(name, safe='')}"
        db.audit(v.email, "previewed" if inline else "downloaded", fid)
        return Response(data, media_type=mime if inline else "application/octet-stream",
                        headers={"Content-Disposition": disp, "X-File-Type": mime, "Content-Security-Policy": "frame-ancestors 'self'"})

    @app.patch("/api/documents/{fid}")
    def edit_doc(fid: str, b: dict = Body(), v: Viewer = Depends(editor)):
        doc_or_404(v, fid)
        up = {k: str(b[k] or "").strip()[:200] for k in ("topic", "project") if k in b}
        if "doc_type" in b:
            if b["doc_type"] not in DOC_TYPES:
                raise HTTPException(400, "Choose a document type")
            up["doc_type"] = b["doc_type"]
        if "doc_date" in b:
            if b["doc_date"] and not re.fullmatch(r"\d{4}-\d\d-\d\d", b["doc_date"]):
                raise HTTPException(400, "Use a full date")
            up["doc_date"] = b["doc_date"] or ""
        for k in ("people", "keywords"):
            if k in b:
                up[k] = [str(x).strip()[:80] for x in b[k] if str(x).strip()][:20]
        if "company_id" in b:
            if b["company_id"]:
                company_or_404(v, b["company_id"])
            up["company_id"] = b["company_id"] or None
        if "restricted_roles" in b:
            if not v.admin:
                raise HTTPException(403, "Only admins can change access")
            up["restricted_roles"] = [r for r in b["restricted_roles"] if r in v.roles]
        up.update(class_status="confirmed", class_source=v.name or v.email)
        db.update("documents", "id", fid, up)
        db.audit(v.email, "confirmed classification", fid)
        return {"ok": True}

    @app.delete("/api/documents/{fid}")
    def remove_doc(fid: str, v: Viewer = Depends(editor)):
        """Takes the document out of the Hub's index. The file in Drive is not touched."""
        doc_or_404(v, fid)
        used = sum(r["source_doc"] == fid for r in db.all("SELECT source_doc FROM records"))
        if used:
            raise HTTPException(400, f"{used} profile entries use this document as their source. Change or delete them first.")
        index.remove(fid)
        db.audit(v.email, "removed document from the Hub", fid)
        return {"ok": True}

    def full_text(fid):
        t = db.one("SELECT text FROM documents WHERE id=?", fid)["text"]
        if not t:
            raise HTTPException(400, "This document has no searchable text yet. Sync it first.")
        return t

    def ai_allowed(v, company_id):
        return ai.ready and bool(v.companies.get(company_id, {}).get("ai_allowed"))

    @app.post("/api/documents/{fid}/classify")
    def classify(fid: str, v: Viewer = Depends(editor)):
        """A suggestion for a person to review; nothing is saved here."""
        d, t = doc_or_404(v, fid), full_text(fid)
        cs = list(v.companies.values())
        if ai_allowed(v, d["company_id"]):
            return dict(ai.classify(d, t, cs), source="AI")
        return dict(suggest_rules(d["name"], t, cs), source="rules")

    @app.post("/api/documents/{fid}/summary")
    def summary(fid: str, v: Viewer = Depends(need("documents"))):
        d, t = doc_or_404(v, fid), full_text(fid)
        use_ai = ai_allowed(v, d["company_id"])
        s = ai.summarize(d, t) if use_ai else local.summary(index, t)
        src = "AI" if use_ai else "local"
        db.update("documents", "id", fid, dict(summary=s, summary_source=src))
        return dict(summary=s, summary_source=src)

    # ------------------------------------------------------------ choosing documents in Drive
    def drive_row(f):
        return dict(id=f["id"], name=f["name"], mime=f["mimeType"], modified=f.get("modifiedTime"), web_link=f.get("webViewLink"),
                    folder=f["mimeType"] == extract.FOLDER, supported=extract.supported(f["mimeType"], f["name"]))

    @app.get("/api/drive")
    def drive_find(q: str = "", folder: str = "", v: Viewer = Depends(editor)):
        """Look through the person's own Drive. Shortcuts are followed to the real file; identical copies are shown once."""
        d = v.session.drive
        fid = parse_id(folder) if folder else (parse_id(q) if "google.com" in q else "")
        crumb = None
        if fid:
            f = d.get(fid)
            files = d.children(fid) if f["mimeType"] == extract.FOLDER else [f]
            crumb = dict(id=fid, name=f["name"]) if f["mimeType"] == extract.FOLDER else None
        elif q.strip():
            files = d.find(q.strip())
        else:
            files = d.children("root")
        out, seen = [], {}
        have = {r["id"] for r in db.all("SELECT id FROM documents")} & set(v.docs)
        for f in files:
            if f["mimeType"] == extract.SHORTCUT:
                try:
                    f = d.get(f["id"])
                except DriveError:
                    continue
            k = f.get("md5Checksum") or f["id"]
            if k in seen:
                seen[k]["copies"] += 1; continue
            seen[k] = dict(drive_row(f), added=f["id"] in have, copies=0)
            out.append(seen[k])
        return dict(files=sorted(out, key=lambda f: not f["folder"]), folder=crumb)

    @app.post("/api/drive/add")
    def drive_add(ids: list[str] = Body(), company_id: str | None = Body(None), v: Viewer = Depends(editor)):
        if company_id:
            company_or_404(v, company_id)
        added = []
        for i in ids[:100]:
            f = v.session.drive.get(i)
            if f["mimeType"] != extract.FOLDER and index.add(f, v.email, company_id):
                added.append(f["id"])
        if added:
            db.audit(v.email, "added documents", str(len(added)))
        return dict(added=len(added), syncing=bool(added) and index.start(v.session.drive, added))

    @app.post("/api/sync")
    def sync(v: Viewer = Depends(editor)):
        # only files this person can see are synced, with their own access
        return dict(started=bool(v.docs) and index.start(v.session.drive, list(v.docs)))

    @app.get("/api/sync")
    def sync_state(v: Viewer = Depends(viewer)):
        j = dict(index.job)
        if not v.admin:                      # file names and errors may concern documents this person cannot see
            j.update(current="", errors=[f"{len(j['errors'])} documents could not be read"] if j["errors"] else [])
        return j

    # ------------------------------------------------------------ search and assistant
    @app.get("/api/search")
    def search(q: str = "", mode: str = "hybrid", company: str = "", type: str = "", v: Viewer = Depends(need("documents"))):
        if mode not in ("exact", "semantic", "hybrid"):
            raise HTTPException(400, "Unknown search mode")
        r = S.search(db, index, v, q[:500], mode, company or None, type or None)
        words = [w for w in re.findall(r"\w{2,}", q.lower())]
        r["companies"] = [dict(id=c["id"], name=c["name"], kind=c["kind"]) for c in v.companies.values() if words and all(w in c["name"].lower() for w in words)]
        r["records"] = [dict(id=x["id"], kind=x["kind"], title=x["title"], company_id=x["company_id"], date=x["date"]) for x in v.records()
                        if words and all(w in f"{x['title']} {x['body'] or ''}".lower() for w in words)][:8]
        return r

    @app.post("/api/ask")
    def ask(b: dict = Body(), v: Viewer = Depends(need("assistant"))):
        q = str(b.get("question") or "").strip()[:4000]
        if not q:
            raise HTTPException(400, "Type a question")
        c = b.get("company_id") or None
        if c:
            company_or_404(v, c)
        doc = b.get("doc_id") or None
        if doc:
            doc_or_404(v, doc)
        hist = [h for h in b.get("history") or [] if isinstance(h, dict) and h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str) and h["content"].strip()]
        return ai.ask(db, index, v, q, hist, c, doc)

    # ------------------------------------------------------------ tasks
    def drafts(v):
        return [d for d in db.all("SELECT * FROM task_drafts WHERE status='draft' ORDER BY id DESC")
                if d["company_id"] in v.companies and (not d["source_doc"] or d["source_doc"] in v.docs)]

    @app.get("/api/tasks")
    def tasks(v: Viewer = Depends(need("tasks"))):
        t, msg = safe_tasks(v)
        return dict(tasks=t, note=msg, connected=asana.ready, drafts=drafts(v))

    @app.post("/api/tasks/link")
    def link(url: str = Body(), title: str = Body(""), company_id: str = Body(), v: Viewer = Depends(editor)):
        company_or_404(v, company_id)
        g = parse_url(url)
        if not g.get("task"):
            raise HTTPException(400, "Paste the link of an Asana task (https://app.asana.com/…)")
        if asana.ready:
            title = title or asana.task(g["task"])["title"]
        if not title.strip():
            raise HTTPException(400, "Enter a title; it cannot be read from Asana until Asana is connected")
        db.insert("task_links", dict(company_id=company_id, gid=g["task"], url=url.strip(), title=title.strip()[:200], added_by=v.email, at=now()))
        return {"ok": True}

    @app.delete("/api/tasks/link/{lid}")
    def unlink(lid: int, v: Viewer = Depends(editor)):
        l = db.one("SELECT * FROM task_links WHERE id=?", lid)
        if not l or l["company_id"] not in v.companies:
            raise HTTPException(404, "Not found")
        db.run("DELETE FROM task_links WHERE id=?", lid)
        return {"ok": True}

    @app.post("/api/tasks/drafts")
    def add_draft(b: dict = Body(), v: Viewer = Depends(editor)):
        company_or_404(v, b.get("company_id"))
        f = record_fields(dict(title=b.get("title"), body=b.get("notes"), date=b.get("due"), source_doc=b.get("source_doc")), v)
        if not f["title"]:
            raise HTTPException(400, "Enter a title")
        i = db.insert("task_drafts", dict(company_id=b["company_id"], title=f["title"], notes=f["body"], due=f["date"], source_doc=f["source_doc"],
                                          origin="person", created_by=v.name or v.email, at=now()))
        return {"id": i}

    @app.post("/api/tasks/suggest")
    def suggest(company_id: str = Body(embed=True), v: Viewer = Depends(editor)):
        c = company_or_404(v, company_id)
        ds = sorted([d for d in v.docs.values() if d["company_id"] == company_id and d["sync_status"] == "ok"], key=lambda d: d["modified"] or "", reverse=True)[:6]
        if not ds:
            raise HTTPException(400, "There are no synced documents to read yet")
        ts, _ = safe_tasks(v, company_id)
        have = [t["title"] for t in ts] + [d["title"] for d in drafts(v)]
        use_ai = ai_allowed(v, company_id)
        if use_ai:
            ideas = ai.suggest_tasks(c, [(d, full_text(d["id"])) for d in ds], have)
        else:                                # the lines listed under "Action items" in the same documents
            seen, ideas = {x.lower() for x in have}, []
            for d in ds:
                for x in local.action_items(full_text(d["id"])):
                    if x.lower() not in seen:
                        seen.add(x.lower())
                        ideas.append(dict(title=x[:200], notes="", due=None, source_doc=d["id"]))
        for t in ideas[:10]:
            db.insert("task_drafts", dict(t, company_id=company_id, origin="AI" if use_ai else "notes", created_by=v.name or v.email, at=now()))
        return dict(added=len(ideas[:10]))

    dlock = threading.Lock()

    @app.post("/api/tasks/drafts/{did}/{decision}")
    def decide(did: int, decision: str, b: dict = Body({}), v: Viewer = Depends(editor)):
        """The only place a task is created in Asana, and only from a click on one reviewed draft."""
        with dlock:                          # a double click must not create two tasks
            d = next((d for d in drafts(v) if d["id"] == did), None)
            if not d:
                raise HTTPException(404, "This draft was already handled")
            if decision == "reject":
                db.update("task_drafts", "id", did, dict(status="rejected", decided_by=v.email)); return {"ok": True}
            if decision != "approve":
                raise HTTPException(404, "Not found")
            f = record_fields({k: b.get(k, d[j]) for k, j in (("title", "title"), ("body", "notes"), ("date", "due"))}, v)
            if not f["title"]:
                raise HTTPException(400, "Enter a title")
            ps = (v.companies[d["company_id"]]["asana"] or {}).get("projects") or []
            t = asana.create(f["title"], f["body"] or "", f["date"], ps[0] if ps else None)
            db.update("task_drafts", "id", did, dict(status="created", decided_by=v.email, url=t["url"], title=f["title"]))
            db.insert("task_links", dict(company_id=d["company_id"], gid=t["gid"], url=t["url"], title=t["title"], added_by=v.email, at=now()))
            db.audit(v.email, "created Asana task", t["gid"])
        return dict(ok=True, url=t["url"])

    # ------------------------------------------------------------ admin
    @app.get("/api/admin")
    def admin_data(v: Viewer = Depends(admin)):
        return dict(users=db.all("SELECT * FROM users ORDER BY name"), roles=db.all("SELECT * FROM roles"), sections=access.SECTIONS,
                    doc_types=DOC_TYPES + [UNCLASSIFIED], audit=db.all("SELECT * FROM audit ORDER BY id DESC LIMIT 50"),
                    status=dict(demo=cfg.demo, model_error=index.model_error, ai=ai.ready, ai_model=ai.model, asana=asana.ready, domains=cfg.allowed_domains))

    @app.put("/api/admin/users")
    def put_user(b: dict = Body(), v: Viewer = Depends(admin)):
        e = str(b.get("email") or "").strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e) or b.get("role") not in v.roles:
            raise HTTPException(400, "Enter an email address and choose a role")
        if e == v.email and (b["role"] != v.real_role or not b.get("active", True)):
            raise HTTPException(400, "You cannot change your own role or switch yourself off")
        if db.one("SELECT email FROM users WHERE email=?", e):
            db.update("users", "email", e, dict(role=b["role"], active=int(bool(b.get("active", True)))))
        else:
            db.insert("users", dict(email=e, name=str(b.get("name") or e)[:100], role=b["role"], created=now()))
        if not b.get("active", True):
            sessions.drop_user(e)
        db.audit(v.email, "changed user", f"{e}: {b['role']}")
        return {"ok": True}

    @app.put("/api/admin/roles")
    def put_role(b: dict = Body(), v: Viewer = Depends(admin)):
        n = str(b.get("name") or "").strip()[:40]
        if not n or n == "Admin":
            raise HTTPException(400, "Enter a name. The Admin role cannot be changed.")
        p = dict(sections=[s for s in access.SECTIONS if s in b.get("sections", [])], doc_types=[t for t in DOC_TYPES + [UNCLASSIFIED] if t in b.get("doc_types", [])],
                 edit=bool(b.get("edit")), admin=False)
        old = db.one("SELECT * FROM roles WHERE name=?", n)
        db.run("INSERT OR REPLACE INTO roles VALUES(?,?,?)", n, json.dumps(p), old["builtin"] if old else 0)
        db.audit(v.email, "changed role", n)
        return {"ok": True}

    static = os.path.join(ROOT, "static")
    app.mount("/static", StaticFiles(directory=static), name="static")

    @app.get("/{path:path}")
    def page(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        return FileResponse(os.path.join(static, "index.html"))
    return app
