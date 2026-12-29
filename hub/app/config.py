"""Settings: environment variables first, then hub/.env. Nothing here is ever sent to the browser except the client ID."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.readonly"


def load_env(path=os.path.join(ROOT, ".env")):
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            v = v.strip().strip('"').strip("'")
            if v:
                os.environ.setdefault(k.strip(), v)


class Settings:
    def __init__(self, demo=None, data_dir=None):
        e = os.environ.get
        if demo is None:                     # sample mode until someone chooses live
            demo = (e("HUB_MODE") or "sample").strip().lower() != "live"
        self.demo = demo
        self.data_dir = data_dir or os.path.join(ROOT, "data")
        self.model_dir = e("HUB_MODEL_DIR") or os.path.join(ROOT, "data")
        self.db_path = os.path.join(self.data_dir, "demo.db" if demo else "hub.db")
        self.port = int(e("HUB_PORT") or 8000)
        self.client_id = e("GOOGLE_CLIENT_ID") or "431352099805-s50dba1ibt15q5rt0qjtcrfi4v530vi2.apps.googleusercontent.com"
        self.drive_base = "https://www.googleapis.com"
        self.tokeninfo_url = "https://oauth2.googleapis.com/tokeninfo"
        self.asana_base = "https://app.asana.com/api/1.0"
        self.allowed_domains = [x.strip().lower().lstrip("@") for x in (e("HUB_ALLOWED_DOMAINS") or "").split(",") if x.strip()]
        self.admins = [x.strip().lower() for x in (e("HUB_ADMIN_EMAILS") or "").split(",") if x.strip()]
        self.ai_model = e("HUB_AI_MODEL") or "claude-opus-5-6"
        self.asana_token = e("ASANA_TOKEN") or ""
        self.asana_workspace = e("ASANA_WORKSPACE_GID") or ""
        self.sample_dir = os.path.join(ROOT, "private", "samples")
        self.seed_path = os.path.join(ROOT, "private", "seed.json")
