"""Sample mode: invented companies, people and documents, and stand-ins for Drive and Asana. None of this is real.

Extra sample companies can be added as JSON files in hub/private/samples (git-ignored). In every text {{-3}} means three days
before the day sample mode was first started. Each file gets a SAMPLE name and a first line that says it is invented."""
import datetime, glob, io, json, os, re
from app.asana import Asana, AsanaError
from app.drive import DriveError
from app.extract import DOCX, GDOC, GSHEET, PDF, XLSX, FOLDER


LABEL = "SAMPLE DOCUMENT: invented for testing. Not a real company record."


def dated(x, anchor):
    """Replace every {{n}} in strings, lists and dicts with a date n days from the anchor."""
    if isinstance(x, str):
        return re.sub(r"\{\{(-?\d+)\}\}", lambda m: (anchor + datetime.timedelta(days=int(m[1]))).isoformat(), x)
    if isinstance(x, list):
        return [dated(y, anchor) for y in x]
    if isinstance(x, dict):
        return {k: dated(v, anchor) for k, v in x.items()}
    return x


BRIEF = """Northwind Silicon: partnership one-pager

Northwind Silicon is a made-up maker of inference accelerators. Its first board is called Meltemi and its software stack is called Halyard.

Relationship
Status: active partner since the pilot. Our owners are Robin Vale and Kim Osei. Their main contact is Dana Whitlock, VP Partnerships.

Agreements
A mutual NDA has been in force since {{-200}}. The pilot statement of work is worth $80,000 and ends on {{30}}. The master services agreement was sent on {{-9}} and is not signed yet. The open point is clause 5.1, the length of the payment period.

Open items
Kim is waiting for Northwind's reply on clause 5.1. The press team wants a week to review anything we publish."""
SOW = """STATEMENT OF WORK

This Statement of Work is entered into under the mutual NDA between Example Labs and Northwind Silicon.

1. Scope. Example Labs will port the Osprey 7B language model to the Meltemi accelerator and tune its decode kernels.

2. Acceptance. Gate A: the model answers 50 test prompts correctly. Gate B: decode latency at or below 4.0 ms per token at batch size 1.

3. Fees. $80,000 in total: $30,000 on Gate A and $50,000 on Gate B. Invoices are payable within 30 days.

4. Publicity. Neither party may publish performance numbers without the written approval of the other."""
STANDUP = """Northwind standup ({{-3}})

Attendees: Robin Vale, Kim Osei, Dana Whitlock

Robin: Osprey decode is at 4.3 ms per token. The remaining gap is time spent on many small memory reads. Merging many small reads into one should bring it under the 4.0 ms gate.
Kim: The installer failed on machines without internet access. The offline package now works on all three test machines.
Dana: The support team can join a workshop next week.

Action items
- Robin to finish the merged reads.
- Kim to send the new installation guide to Northwind.
- Dana to confirm who attends the workshop."""
KERNEL = """Notes on decode kernels for the Meltemi accelerator

Decode is limited by memory bandwidth rather than arithmetic. Each new token reads the whole key-value cache once, so shrinking or reusing those reads matters more than faster multiplication.

Quantisation. Storing weights in 8 bits halves the traffic with no measurable loss on our checks. 4-bit weights need a per-group scale.

Merged reads. Reading one large block is faster than reading many small ones. Group values that are used together.

Sparse attention. Skipping cache blocks that score low cuts reads by about a third on long prompts."""
LAUNCH = """Launch blog draft: Osprey on Meltemi

Example Labs and Northwind Silicon are bringing the Osprey language model to the Meltemi accelerator. This draft contains no performance numbers; they need written approval from both companies first."""
BOARD = """Investor update draft

Harbor Peak Ventures asked for a short note on partner progress. Mention the Northwind pilot. Do not mention contract terms."""


def _docx(text):
    from docx import Document
    d = Document()
    for p in text.split("\n\n"):
        d.add_paragraph(p)
    b = io.BytesIO(); d.save(b); return b.getvalue()


def _xlsx(sheets):
    from openpyxl import Workbook
    w = Workbook(); w.remove(w.active)
    for n, (title, rows) in enumerate(sheets.items()):
        s = w.create_sheet(title)
        for r in ([[LABEL]] if n == 0 else []) + rows:
            s.append(r)
    b = io.BytesIO(); w.save(b); return b.getvalue()


def pdf(text):
    """A small PDF, written by hand so that no PDF library is needed."""
    import textwrap
    esc = lambda s: s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    lines = [l for para in text.split("\n") for l in textwrap.wrap(para, 88) or [""]]
    pages = [lines[k:k + 52] for k in range(0, len(lines), 52)]
    objs = [b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[%s]/Count %d>>" % (b" ".join(b"%d 0 R" % (4 + 2 * k) for k in range(len(pages))), len(pages)),
            b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    for k, page in enumerate(pages):
        st = "\n".join(f"BT /F1 10 Tf 50 {790 - 14 * n} Td ({esc(l)}) Tj ET" for n, l in enumerate(page)).encode("latin-1", "replace")
        objs += [b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents %d 0 R/Resources<</Font<</F1 3 0 R>>>>>>" % (5 + 2 * k),
                 b"<</Length %d>>stream\n%s\nendstream" % (len(st), st)]
    out, off = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        off.append(len(out)); out += b"%d 0 obj%s endobj\n" % (n, o)
    x, n = len(out), len(objs) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % n + b"".join(b"%010d 00000 n \n" % o for o in off)
    return out + b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (n, x)


FILES = [   # not_shared: people who cannot open the file in the pretend Drive
    dict(id="demo-brief-0000001", name="Northwind Silicon | Partnership One-Pager", format="gdoc", age=1, text=BRIEF),
    dict(id="demo-sow-000000001", name="Northwind SOW (signed).pdf", format="pdf", age=60, text=SOW, not_shared=["ir@example.com"]),
    dict(id="demo-standup-00001", name="Northwind | Standup ({{-3}})", format="gdoc", age=3, text=STANDUP),
    dict(id="demo-kernels-00001", name="Decode kernel notes.docx", format="docx", age=20, text=KERNEL),
    dict(id="demo-payments-0001", name="Northwind payments.xlsx", format="xlsx", age=5, not_shared=["ops@example.com", "research@example.com"], sheets={
        "Payments": [["Invoice", "Amount", "Status"], ["NW-001", 30000, "Paid"], ["NW-002", 50000, "Not sent"]], "Contacts": [["Dana Whitlock", "VP Partnerships"]]}),
    dict(id="demo-launch-000001", name="Osprey launch blog draft.md", format="md", age=8, text=LAUNCH),
    dict(id="demo-board-0000001", name="Investor update draft.md", format="md", age=2, text=BOARD, not_shared=["research@example.com"]),
]
MIME = dict(gdoc=GDOC, pdf=PDF, docx=DOCX, xlsx=XLSX, md="text/markdown")
MAKE = dict(gdoc=str, pdf=pdf, docx=_docx, md=str.encode)


class DemoDrive:
    """Answers like app.drive.Drive, from the sample files. email=None is the sync itself and can open everything."""

    def __init__(self, files, email):
        self.files, self.email = files, email

    def can_open(self, fid):
        return fid in self.files and self.email not in self.files[fid]["not_shared"]

    def get(self, fid, resolve=True):
        if not self.can_open(fid):
            raise DriveError("Google Drive answered 404 notFound", 404)
        f = self.files[fid]
        return dict(id=fid, name=f["name"], mimeType=f["mime"], modifiedTime=f["modified"], size=str(len(f["data"])), webViewLink="sample:drive", trashed=False)

    def children(self, folder, limit=500):
        return [self.get(i) for i in self.files if self.can_open(i)]

    def find(self, q, limit=40):
        return [f for f in self.children("") if q.lower() in f["name"].lower()]

    def content(self, f):
        d = self.files[f["id"]]["data"]
        return (d.encode(), "text/plain") if isinstance(d, str) else (d, f["mimeType"])

    def download(self, fid):
        self.get(fid); return self.files[fid]["data"]

    def export(self, fid, mime):
        self.get(fid)
        t = self.files[fid]["data"]
        return pdf(t) if mime == PDF else _docx(t) if mime == DOCX else t.encode()


TASKS = {"northwind": [["Finish the merged reads", "Robin Vale", "In progress", "{{4}}", "Northwind pilot"], ["Send the installation guide to Northwind", "Kim Osei", "To do", "{{7}}", "Northwind pilot"],
                       ["Reply on MSA clause 5.1", "Kim Osei", "Waiting", "{{-1}}", "Northwind pilot"], ["Fix the offline installer", "Kim Osei", "Done", "{{-6}}", "Northwind pilot"]]}


class DemoAsana(Asana):
    """Sample tasks. It has no network code of its own, so nothing here can reach the real Asana."""
    ready = True

    def __init__(self, cfg, tasks):
        super().__init__(cfg)
        self.token, self.rows, self.made = "", {}, {}
        for q, rows in tasks.items():
            self.rows[q] = [dict(gid=f"{q}-{n}", title=t, assignee=a, status=s, completed=s == "Done", due=d, project=p, url="sample:task") for n, (t, a, s, d, p) in enumerate(rows)]

    def tasks(self, projects=(), query="", gids=()):
        return self.rows.get(query.lower(), []) + [self.made[g] for g in gids if g in self.made]

    def task(self, gid):
        raise AsanaError("Sample mode does not read the real Asana. Type a title for the task.")

    def create(self, title, notes="", due=None, project=None):
        t = dict(gid=f"new-{len(self.made)}-{datetime.datetime.now().timestamp()}", title=title, assignee="", status="To do", completed=False, due=due, project="Sample project", url="sample:task")
        self.made[t["gid"]] = t
        return t


class Demo:
    users = [dict(email="admin@example.com", name="Alex Admin", role="Admin"), dict(email="exec@example.com", name="Evan Executive", role="Executive"),
             dict(email="ops@example.com", name="Olive Operations", role="Operations"), dict(email="research@example.com", name="Remy Research", role="Research"),
             dict(email="ir@example.com", name="Iris Relations", role="Investor Relations")]

    def __init__(self, anchor=None, sample_dir=None):
        anchor = datetime.date.fromisoformat(anchor) if anchor else datetime.date.today()
        packs = []
        for p in sorted(glob.glob(os.path.join(sample_dir, "*.json"))) if sample_dir else []:
            with open(p, encoding="utf-8") as fh:
                packs.append(json.load(fh))
        self.files = {}
        for f in dated([f for p in packs for f in p["files"]] + FILES, anchor):
            data = _xlsx(f["sheets"]) if f["format"] == "xlsx" else MAKE[f["format"]](LABEL + "\n\n" + f["text"])
            self.files[f["id"]] = dict(name="SAMPLE - " + f["name"], mime=MIME[f["format"]], data=data, not_shared=f.get("not_shared", []),
                                       modified=(anchor - datetime.timedelta(days=f["age"])).isoformat() + "T09:00:00Z")
        self.task_rows = dated({**TASKS, **{q: r for p in packs for q, r in p.get("tasks", {}).items()}}, anchor)
        self.seed = dated({"companies": [c for p in packs for c in p["companies"]] + self._companies()}, anchor)
        for c in self.seed["companies"]:
            for d in c.get("documents", []):
                d["name"] = self.files[d["id"]]["name"]

    def drive(self, email):
        return DemoDrive(self.files, email)

    def asana(self, cfg):
        return DemoAsana(cfg, self.task_rows)

    @staticmethod
    def _companies():
        B, S, U, K = "demo-brief-0000001", "demo-sow-000000001", "demo-standup-00001", "demo-kernels-00001"
        R = lambda kind, title, body="", status=None, date=None, src=B, cat="Relationship brief", **data: \
            dict(kind=kind, title=title, body=body, status=status, date=date, source_doc=src, category=cat, data=data)
        docs = [dict(id=i, doc_type=t, topic=tp, project=p) for i, t, tp, p in (
            (B, "Relationship brief", "Partnership status", ""), (S, "Contract", "Pilot scope and fees", "Osprey port"),
            (U, "Meeting notes", "Osprey progress", "Osprey port"), (K, "Technical", "Decode kernels", "Osprey port"),
            ("demo-payments-0001", "Finance", "Pilot invoices", ""))]
        return [
            dict(id="northwind-silicon", name="Northwind Silicon", kind="Partner", status="Active partner", website="https://example.com",
                 summary="Made-up maker of inference accelerators (Meltemi boards, Halyard software). We are porting the Osprey 7B model to its hardware.",
                 summary_source=B, owners="Robin Vale, Kim Osei", ai_allowed=1, asana={"projects": [], "query": "Northwind"},
                 documents=docs + [dict(id="demo-launch-000001", class_status="none", class_source="")],
                 records=[
                     R("contact", "Dana Whitlock", role="VP Partnerships", note="Main contact"), R("contact", "Lee Marsh", role="General Counsel"),
                     R("agreement", "Mutual NDA", status="Active", date="{{-200}}", src=B, cat="Contract"),
                     R("agreement", "Pilot statement of work", "Port Osprey 7B; two acceptance gates.", "Signed", "{{-60}}", S, "Contract", value="$80,000"),
                     R("agreement", "Master services agreement", "Open point: clause 5.1, length of the payment period.", "Unsigned", "{{-9}}", B, "Contract"),
                     R("update", "Decode at 4.3 ms per token", "Merged reads should close the gap to the 4.0 ms gate.", date="{{-3}}", src=U, cat="Meeting notes"),
                     R("update", "Offline installer fixed", "Works on all three test machines.", date="{{-3}}", src=U, cat="Meeting notes"),
                     R("project", "Osprey port", "Port Osprey 7B to Meltemi and meet gates A and B.", "Active", "{{30}}", U, "Project", owner="Robin Vale"),
                     R("deadline", "Pilot statement of work ends", status="Open", date="{{30}}"),
                     R("deadline", "Workshop with Northwind", status="Open", date="{{6}}", src=U, cat="Meeting notes"),
                     R("openitem", "Reply on MSA clause 5.1", "Waiting for Northwind.", "Open", cat="Contract"),
                     R("technical", "Osprey decode latency", "4.3 ms per token now; gate is 4.0 ms.", date="{{-3}}", src=U, cat="Technical", project="Osprey port"),
                 ]),
            dict(id="harbor-peak-ventures", name="Harbor Peak Ventures", kind="Investor", status="In conversation", website="https://example.com",
                 summary="Made-up investor.", ai_allowed=1, asana={}, documents=[dict(id="demo-board-0000001", doc_type="Marketing", topic="Investor update")],
                 records=[R("deadline", "Send investor update", status="Open", date="{{10}}", src=None, cat="Other")])]
