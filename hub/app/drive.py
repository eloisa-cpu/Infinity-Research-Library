"""Google Drive, read-only. Every call is a GET made with the signed-in person's own token, so Drive itself decides what they
can open. There is no code here that can change, move, share or delete a file, and the token's scope (drive.readonly) forbids it."""
import re, time
import requests
from . import extract

FIELDS = "id,name,mimeType,modifiedTime,md5Checksum,size,webViewLink,trashed,shortcutDetails"


class DriveError(Exception):
    def __init__(self, msg, status=0):
        super().__init__(msg); self.status = status


class TokenExpired(DriveError):
    pass


def parse_id(s):
    """File or folder ID from a Drive link, or the ID itself."""
    m = re.search(r"/(?:d|folders)/([\w-]{15,})", s) or re.search(r"[?&]id=([\w-]{15,})", s) or re.fullmatch(r"\s*([\w-]{15,})\s*", s)
    return m.group(1) if m else ""


class Drive:
    def __init__(self, token, base="https://www.googleapis.com", tries=4):
        self.base, self.tries = base, tries
        self.s = requests.Session()
        self.s.headers["Authorization"] = "Bearer " + token

    def _get(self, path, params=None, stream=False):
        err = None
        for k in range(self.tries):
            try:
                r = self.s.get(self.base + path, params=params, timeout=60, stream=stream)
            except requests.RequestException as e:
                err = DriveError(f"Google Drive could not be reached ({type(e).__name__})")
            else:
                if r.status_code == 401:
                    raise TokenExpired("Your Google sign-in has expired", 401)
                if r.ok:
                    return r
                reason = ""
                try:
                    reason = r.json()["error"]["errors"][0]["reason"]
                except Exception:
                    pass
                err = DriveError(f"Google Drive answered {r.status_code} {reason}".strip(), r.status_code)
                if not (r.status_code == 429 or r.status_code >= 500 or "ateLimit" in reason):
                    raise err
            if k < self.tries - 1:
                time.sleep(0.5 * 2 ** k)
        raise err

    def about(self):
        return self._get("/drive/v3/about", {"fields": "user(displayName,emailAddress)"}).json()["user"]

    def get(self, fid, resolve=True):
        f = self._get(f"/drive/v3/files/{fid}", {"fields": FIELDS, "supportsAllDrives": "true"}).json()
        if resolve and f["mimeType"] == extract.SHORTCUT:
            return self.get(f["shortcutDetails"]["targetId"], resolve=False)
        return f

    def can_open(self, fid):
        """True only when Drive says so. A missing file, a refusal or a trashed file counts as no."""
        try:
            f = self._get(f"/drive/v3/files/{fid}", {"fields": "id,trashed", "supportsAllDrives": "true"}).json()
            return not f.get("trashed")
        except TokenExpired:
            raise
        except DriveError as e:
            if e.status in (403, 404):
                return False
            raise

    def _list(self, q, limit, order=None):
        out, tok = [], None
        while len(out) < limit:
            p = {"q": q, "fields": f"nextPageToken,files({FIELDS})", "pageSize": min(1000, limit), "supportsAllDrives": "true",
                 "includeItemsFromAllDrives": "true"}
            if order:
                p["orderBy"] = order
            if tok:
                p["pageToken"] = tok
            j = self._get("/drive/v3/files", p).json()
            out += j.get("files", [])
            tok = j.get("nextPageToken")
            if not tok:
                break
        return out[:limit]

    def children(self, folder, limit=500):
        if not re.fullmatch(r"[\w-]+", folder):
            raise DriveError("That is not a Drive folder")
        return self._list(f"'{folder}' in parents and trashed = false", limit)

    def find(self, text, limit=40):
        t = text.replace("\\", "\\\\").replace("'", "\\'")
        return self._list(f"(name contains '{t}' or fullText contains '{t}') and trashed = false", limit)

    def content(self, f):
        """Bytes for the index: the file itself, or a text/spreadsheet export of a Google-native file."""
        mime = f["mimeType"]
        exp = extract.INDEX_EXPORT.get(mime)
        return (self.export(f["id"], exp), exp) if exp else (self.download(f["id"]), mime)

    def download(self, fid):
        return self._get(f"/drive/v3/files/{fid}", {"alt": "media", "supportsAllDrives": "true"}).content

    def export(self, fid, mime):
        return self._get(f"/drive/v3/files/{fid}/export", {"mimeType": mime}).content
