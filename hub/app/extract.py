"""Plain text from the original files, for search only. The originals are never changed."""
import io, re, shutil, subprocess, tempfile

GDOC = "application/vnd.google-apps.document"
GSHEET = "application/vnd.google-apps.spreadsheet"
GSLIDES = "application/vnd.google-apps.presentation"
FOLDER = "application/vnd.google-apps.folder"
SHORTCUT = "application/vnd.google-apps.shortcut"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF = "application/pdf"
MAX_TEXT = 3_000_000
# how each Google-native type is read for the index, and what it can be downloaded as
INDEX_EXPORT = {GDOC: "text/plain", GSHEET: XLSX, GSLIDES: "text/plain"}
EXPORTS = {
    GDOC: {"pdf": PDF, "docx": DOCX, "txt": "text/plain"},
    GSHEET: {"xlsx": XLSX, "pdf": PDF, "csv": "text/csv"},
    GSLIDES: {"pdf": PDF, "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"},
}


def supported(mime, name=""):
    return mime in INDEX_EXPORT or mime in (PDF, DOCX, XLSX) or mime.startswith("text/") or name.lower().endswith((".md", ".txt", ".csv"))


def pdf_text(data):
    if shutil.which("pdftotext"):
        with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
            f.write(data); f.flush()
            r = subprocess.run(["pdftotext", "-enc", "UTF-8", f.name, "-"], capture_output=True, timeout=120)
            if r.returncode == 0:
                return r.stdout.decode("utf-8", "replace")
    from pypdf import PdfReader
    return "\n\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)


def docx_text(data):
    from docx import Document
    from docx.table import Table
    out = []
    for item in Document(io.BytesIO(data)).iter_inner_content():
        if isinstance(item, Table):
            for r in item.rows:
                cells = []
                for c in r.cells:
                    if c.text.strip() and (not cells or cells[-1] != c.text.strip()):
                        cells.append(c.text.strip())
                out.append(" | ".join(cells))
        else:
            out.append(item.text)
    return "\n".join(out)


def xlsx_text(data):
    from openpyxl import load_workbook
    out = []
    for ws in load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets:
        out.append(f"Sheet: {ws.title}")
        for row in ws.iter_rows(values_only=True):
            cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
            if cells:
                out.append(" | ".join(cells))
        out.append("")
    return "\n".join(out)


def to_text(data, mime, name=""):
    if mime == PDF:
        t = pdf_text(data)
    elif mime == DOCX:
        t = docx_text(data)
    elif mime == XLSX:
        t = xlsx_text(data)
    else:
        t = data.decode("utf-8-sig", "replace")
    t = t.replace("\r\n", "\n").replace("\x0c", "\n\n").replace("\x00", "")
    t = re.sub(r"[ \t\u00a0]+", " ", t)
    return re.sub(r" ?\n ?(?:\n ?)+", "\n\n", t).strip()[:MAX_TEXT]
