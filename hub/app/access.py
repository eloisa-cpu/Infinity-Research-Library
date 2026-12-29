"""Who may see what. One rule for every screen, search and AI answer:

    visible = the person's role allows it  AND  Google Drive lets that person open the source file

The Drive half is real: it is checked with the person's own token. The role half is enforced by this server, but it only protects
people who go through the Hub; anyone with access to this computer's hub/data folder can read the index (see README).
"""
import concurrent.futures as cf, secrets, threading, time
from . import drive as gdrive

DOC_TYPES = ["Relationship brief", "Contract", "Finance", "Meeting notes", "Technical", "Project", "People", "Marketing", "Other"]
UNCLASSIFIED = "Unclassified"
SECTIONS = ["dashboard", "companies", "investors", "projects", "documents", "assistant", "tasks"]
_all, _ops = SECTIONS, DOC_TYPES + [UNCLASSIFIED]
DEFAULT_ROLES = {
    "Admin": dict(sections=_all, doc_types=_ops, edit=True, admin=True),
    "Executive": dict(sections=_all, doc_types=_ops, edit=True, admin=False),
    "Operations": dict(sections=[s for s in _all if s != "investors"], doc_types=_ops, edit=True, admin=False),
    "Research": dict(sections=["dashboard", "companies", "projects", "documents", "assistant", "tasks"],
                     doc_types=["Technical", "Meeting notes", "Project", "Marketing", "Other"], edit=False, admin=False),
    "Investor Relations": dict(sections=["dashboard", "companies", "investors", "documents", "assistant"],
                               doc_types=["Marketing", "People", "Other"], edit=False, admin=False),
}
DRIVE_CHECK_SECONDS = 600


class Session:
    def __init__(self, email, name, drive, expires):
        self.id = secrets.token_urlsafe(32)
        self.email, self.name, self.drive, self.expires = email, name, drive, expires
        self.view_as = None
        self.ok = {}                       # drive id -> (can open, checked at)
        self.lock = threading.Lock()

    def check_drive(self, ids):
        """Ask Drive which of these files this person can open. An unanswered check counts as no and is asked again."""
        now = time.time()
        with self.lock:
            todo = [i for i in ids if i not in self.ok or now - self.ok[i][1] > DRIVE_CHECK_SECONDS]
            if todo:
                def one(i):
                    try:
                        return i, self.drive.can_open(i)
                    except gdrive.TokenExpired:
                        raise
                    except gdrive.DriveError:
                        return i, None
                with cf.ThreadPoolExecutor(8) as ex:
                    for i, ok in ex.map(one, todo):
                        if ok is None:
                            self.ok.pop(i, None)
                        else:
                            self.ok[i] = (ok, now)
            return {i for i in ids if self.ok.get(i, (False,))[0]}


class Sessions:
    """In memory only: tokens are never written to disk, and a restart signs everyone out."""

    def __init__(self):
        self.d, self.lock = {}, threading.Lock()

    def add(self, s):
        with self.lock:
            self.d = {k: v for k, v in self.d.items() if v.expires > time.time()}
            self.d[s.id] = s
        return s

    def get(self, sid):
        s = self.d.get(sid or "")
        return s if s and s.expires > time.time() else None

    def drop(self, sid):
        with self.lock:
            self.d.pop(sid or "", None)

    def drop_user(self, email):
        with self.lock:
            self.d = {k: v for k, v in self.d.items() if v.email != email}


class Viewer:
    """One request's view of the Hub, already limited to what this person may see."""

    def __init__(self, db, session, user):
        self.db, self.session, self.email, self.name = db, session, user["email"], user["name"]
        self.real_role = user["role"]
        self.roles = {r["name"]: r["policy"] for r in db.all("SELECT * FROM roles")}
        real = self.roles.get(self.real_role) or {}
        self.is_admin = bool(real.get("admin"))
        # "View as" is a preview for admins; it can only take rights away
        self.role = session.view_as if self.is_admin and session.view_as in self.roles else self.real_role
        self.policy = self.roles.get(self.role) or dict(sections=[], doc_types=[], edit=False, admin=False)
        self.companies = {c["id"]: c for c in db.all("SELECT * FROM companies ORDER BY name COLLATE NOCASE") if self._company_ok(c)}
        self._docs = None

    admin = property(lambda s: bool(s.policy.get("admin")))
    edit = property(lambda s: bool(s.policy.get("edit")))

    def section(self, s):
        return s in self.policy.get("sections", [])

    def _role_ok(self, restricted):
        return not restricted or self.role in restricted or self.admin

    def _company_ok(self, c):
        return self.section("investors" if c["kind"] == "Investor" else "companies") and self._role_ok(c["restricted_roles"])

    def type_ok(self, t):
        return t in self.policy.get("doc_types", [])

    @staticmethod
    def effective_type(d):
        # a suggested type is a guess: until a person confirms it, the document is treated as unclassified
        return d["doc_type"] if d["class_status"] == "confirmed" else UNCLASSIFIED

    @property
    def docs(self):
        """{id: document (without its text)} for every document this person may see."""
        if self._docs is None:
            rows = self.db.all("SELECT id,name,mime,modified,size,web_link,company_id,doc_type,topic,doc_date,people,project,keywords,"
                               "class_status,class_source,restricted_roles,sync_status,sync_error,indexed_at,added FROM documents")
            rows = [d for d in rows if self.type_ok(self.effective_type(d)) and self._role_ok(d["restricted_roles"])
                    and (not d["company_id"] or d["company_id"] in self.companies)]
            ok = self.session.check_drive([d["id"] for d in rows])
            self._docs = {d["id"]: d for d in rows if d["id"] in ok}
        return self._docs

    def records(self, company_id=None, kind=None):
        sql, a = "SELECT * FROM records WHERE 1=1", []
        if company_id:
            sql += " AND company_id=?"; a.append(company_id)
        if kind:
            sql += " AND kind=?"; a.append(kind)
        rows = [r for r in self.db.all(sql + " ORDER BY date IS NULL, date DESC, id", *a)
                if r["company_id"] in self.companies and self.type_ok(r["category"] or UNCLASSIFIED)]
        # a fact is as private as the document it came from
        known = {d["id"] for d in self.db.all("SELECT id FROM documents")}
        loose = {r["source_doc"] for r in rows if r["source_doc"] and r["source_doc"] not in known}
        ok = self.session.check_drive(sorted(loose)) if loose else set()
        out = []
        for r in rows:
            s = r["source_doc"]
            if s and s not in self.docs and s not in ok:
                continue
            r["source_name"] = self.docs[s]["name"] if s in self.docs else ("Drive document" if s else "")
            out.append(r)
        return out

    def company(self, cid):
        """A company without the parts whose source this person cannot open."""
        c = dict(self.companies[cid])
        s = c.get("summary_source")
        if s and s not in self.docs:
            c["summary"] = ""; c["owners"] = ""; c["status"] = ""; c["summary_source"] = ""
        return c
