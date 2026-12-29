"""Asana, from this server only. Reads tasks; the single write is create(), called only after a person approves a draft."""
import re, threading, time
import requests

FIELDS = "name,completed,due_on,assignee.name,projects.name,memberships.section.name,permalink_url,modified_at"


class AsanaError(Exception):
    pass


def parse_url(url):
    """{'task': gid, 'project': gid} from an Asana link (current and older link formats)."""
    m = re.match(r"https://app\.asana\.com/(.+)", url.strip())
    if not m:
        return {}
    p = m.group(1).split("?")[0]
    out = {}
    if t := re.search(r"/task/(\d+)", p):
        out["task"] = t.group(1)
    if t := re.search(r"/project/(\d+)", p):
        out["project"] = t.group(1)
    if t := re.match(r"0/(\d+)(?:/(\d+))?", p):
        if t.group(1) != "0":
            out["project"] = t.group(1)
        if t.group(2):
            out["task"] = t.group(2)
    return out


class Asana:
    def __init__(self, cfg):
        self.base, self.token, self.ws = cfg.asana_base, cfg.asana_token, cfg.asana_workspace
        self.cache, self.lock = {}, threading.Lock()

    @property
    def ready(self):
        return bool(self.token)

    def _req(self, method, path, **kw):
        if not self.ready:
            raise AsanaError("Asana is not connected. Add ASANA_TOKEN to hub/.env and restart.")
        try:
            r = requests.request(method, self.base + path, headers={"Authorization": "Bearer " + self.token}, timeout=20, **kw)
        except requests.RequestException as e:
            raise AsanaError(f"Asana could not be reached ({type(e).__name__})")
        if r.ok:
            return r.json()
        try:
            msg = r.json()["errors"][0]["message"]
        except Exception:
            msg = ""
        raise AsanaError({401: "Asana rejected the access token. Check ASANA_TOKEN in hub/.env.",
                          429: "Asana is rate-limiting this token. Try again in a minute."}.get(r.status_code, f"Asana answered {r.status_code}. {msg}".strip()))

    def _pages(self, path, params, limit=300):
        out, off = [], None
        while len(out) < limit:
            j = self._req("GET", path, params=dict(params, limit=100, **({"offset": off} if off else {})))
            out += j["data"]
            off = (j.get("next_page") or {}).get("offset")
            if not off:
                break
        return out

    def workspace(self):
        if not self.ws:
            w = self._req("GET", "/users/me", params={"opt_fields": "workspaces.name"})["data"]["workspaces"]
            if len(w) != 1:
                raise AsanaError("This Asana account has several workspaces. Set ASANA_WORKSPACE_GID in hub/.env.")
            self.ws = w[0]["gid"]
        return self.ws

    @staticmethod
    def shape(t):
        sec = [m["section"]["name"] for m in t.get("memberships") or [] if m.get("section")]
        return dict(gid=t["gid"], title=t.get("name") or "", assignee=(t.get("assignee") or {}).get("name") or "",
                    status="Done" if t.get("completed") else (sec[0] if sec and not re.match(r"(?i)untitled", sec[0]) else "Open"),
                    completed=bool(t.get("completed")), due=t.get("due_on"), project=", ".join(p["name"] for p in t.get("projects") or [] if p.get("name")),
                    url=t.get("permalink_url") or f"https://app.asana.com/0/0/{t['gid']}")

    def task(self, gid):
        return self.shape(self._req("GET", f"/tasks/{gid}", params={"opt_fields": FIELDS})["data"])

    def tasks(self, projects=(), query="", gids=()):
        """Tasks of the linked projects, tasks whose name matches the query, and individually linked tasks. Cached for two minutes."""
        key = (tuple(projects), query, tuple(gids))
        with self.lock:
            c = self.cache.get(key)
        if c and time.time() - c[0] < 120:
            return c[1]
        found = {}
        for p in projects:
            for t in self._pages(f"/projects/{p}/tasks", {"opt_fields": FIELDS}):
                found[t["gid"]] = self.shape(t)
        if query:
            for t in self._req("GET", f"/workspaces/{self.workspace()}/typeahead",
                               params={"resource_type": "task", "query": query, "count": 50, "opt_fields": FIELDS})["data"]:
                found.setdefault(t["gid"], self.shape(t))
        for g in gids:
            if g not in found:
                try:
                    found[g] = self.task(g)
                except AsanaError:
                    pass                     # shown as a plain link instead
        out = sorted(found.values(), key=lambda t: (t["completed"], t["due"] or "9999", t["title"].lower()))
        with self.lock:
            self.cache[key] = (time.time(), out)
        return out

    def create(self, title, notes="", due=None, project=None):
        d = {"name": title, "notes": notes or ""}
        if due:
            d["due_on"] = due
        if project:
            d["projects"] = [project]
        else:
            d["workspace"] = self.workspace()
        t = self._req("POST", "/tasks", params={"opt_fields": FIELDS}, json={"data": d})["data"]
        with self.lock:
            self.cache.clear()
        return self.shape(t)
