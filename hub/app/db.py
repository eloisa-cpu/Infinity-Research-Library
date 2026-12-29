"""SQLite storage: records, document metadata and the search index. Original files stay in Google Drive."""
import datetime, json, os, re, sqlite3, threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(email TEXT PRIMARY KEY, name TEXT, role TEXT, active INTEGER DEFAULT 1, created TEXT, last_seen TEXT);
CREATE TABLE IF NOT EXISTS roles(name TEXT PRIMARY KEY, policy TEXT, builtin INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS companies(
  id TEXT PRIMARY KEY, name TEXT, kind TEXT, status TEXT, website TEXT, summary TEXT, summary_source TEXT, owners TEXT,
  links TEXT DEFAULT '[]', tags TEXT DEFAULT '[]', asana TEXT DEFAULT '{}', restricted_roles TEXT DEFAULT '[]',
  ai_allowed INTEGER DEFAULT 0, created TEXT, updated TEXT);
-- one row per profile fact: contact, agreement, update, project, deadline, openitem, technical, note
CREATE TABLE IF NOT EXISTS records(
  id INTEGER PRIMARY KEY, company_id TEXT, kind TEXT, title TEXT, body TEXT, status TEXT, date TEXT, data TEXT DEFAULT '{}',
  category TEXT, source_doc TEXT, created_by TEXT, created TEXT, updated TEXT);
CREATE INDEX IF NOT EXISTS rec_c ON records(company_id, kind);
CREATE TABLE IF NOT EXISTS documents(
  id TEXT PRIMARY KEY, name TEXT, mime TEXT, modified TEXT, md5 TEXT, size INTEGER, web_link TEXT, company_id TEXT,
  doc_type TEXT DEFAULT 'Unclassified', topic TEXT, doc_date TEXT, people TEXT DEFAULT '[]', project TEXT, keywords TEXT DEFAULT '[]',
  class_status TEXT DEFAULT 'none', class_source TEXT, restricted_roles TEXT DEFAULT '[]',
  summary TEXT, summary_source TEXT, sync_status TEXT DEFAULT 'pending', sync_error TEXT, version TEXT, text TEXT, added_by TEXT,
  added TEXT, indexed_at TEXT);
CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, doc_id TEXT, ord INTEGER, a INTEGER, b INTEGER, vec BLOB);
CREATE INDEX IF NOT EXISTS chunk_d ON chunks(doc_id);
CREATE TABLE IF NOT EXISTS recents(email TEXT, kind TEXT, ref TEXT, at TEXT, PRIMARY KEY(email, kind, ref));
CREATE TABLE IF NOT EXISTS task_links(id INTEGER PRIMARY KEY, company_id TEXT, project TEXT, gid TEXT, url TEXT, title TEXT, added_by TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS task_drafts(id INTEGER PRIMARY KEY, company_id TEXT, title TEXT, notes TEXT, due TEXT, source_doc TEXT,
  origin TEXT, status TEXT DEFAULT 'draft', url TEXT, created_by TEXT, decided_by TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, at TEXT, email TEXT, action TEXT, ref TEXT);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
"""
JSON_COLS = {"links", "tags", "asana", "restricted_roles", "data", "people", "keywords", "policy"}


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "item"


class DB:
    def __init__(self, path):
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        self.lock = threading.RLock()
        self.con = sqlite3.connect(path, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(SCHEMA)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass

    def all(self, sql, *a):
        with self.lock:
            rows = self.con.execute(sql, a).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            for k in JSON_COLS & d.keys():
                d[k] = json.loads(d[k]) if d[k] else ([] if k not in ("data", "asana", "policy") else {})
            out.append(d)
        return out

    def one(self, sql, *a):
        r = self.all(sql, *a)
        return r[0] if r else None

    def run(self, sql, *a):
        with self.lock:
            c = self.con.execute(sql, a)
            self.con.commit()
            return c

    def many(self, sql, rows):
        with self.lock:
            self.con.executemany(sql, rows)
            self.con.commit()

    @staticmethod
    def _enc(d):
        return {k: json.dumps(v, ensure_ascii=False) if k in JSON_COLS and not isinstance(v, str) else v for k, v in d.items()}

    # table and column names below come from this code only, never from a request
    def insert(self, table, d, replace=False):
        d = self._enc(d)
        return self.run(f"INSERT {'OR REPLACE ' if replace else ''}INTO {table}({','.join(d)}) VALUES({','.join('?' * len(d))})",
                        *d.values()).lastrowid

    def update(self, table, key, val, d):
        d = self._enc(d)
        self.run(f"UPDATE {table} SET {','.join(k + '=?' for k in d)} WHERE {key}=?", *d.values(), val)

    def audit(self, email, action, ref=""):
        self.run("INSERT INTO audit(at,email,action,ref) VALUES(?,?,?,?)", now(), email, action, ref)

    def get(self, k, default=None):
        r = self.one("SELECT v FROM settings WHERE k=?", k)
        return json.loads(r["v"]) if r else default

    def set(self, k, v):
        self.run("INSERT OR REPLACE INTO settings VALUES(?,?)", k, json.dumps(v))
