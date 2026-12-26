"""Bounded text extraction for uploaded PDF, Excel and Word files.

Only text leaves this module. The workspace stores it as the run's source, so the
existing local-only rule for file-derived results applies to documents unchanged.
"""
import csv
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
import posixpath
import json
import subprocess
import sys
from pathlib import Path
from threading import BoundedSemaphore
import re
from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException
from zipfile import BadZipFile, ZipFile

MAX_FILE = 8 * 1024 * 1024
MAX_TEXT = 5 * 1024 * 1024
MAX_UNPACKED = 40 * 1024 * 1024
MAX_PARTS = 2000
MAX_PAGES = 500
MAX_ROWS = 100_000
MAX_COLUMNS = 200
KINDS = ("csv", "txt", "md", "pdf", "xlsx", "docx")
PARSER_SLOTS = BoundedSemaphore(2)
PARSER_TIMEOUT = 20

S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def extract(name, data, sheet=None):
    """Keep complex document parsers out of the long-lived web/worker process."""
    if isinstance(name, str) and name.rsplit(".", 1)[-1].lower() in ("pdf", "xlsx", "docx"):
        if not isinstance(data, bytes) or not 0 < len(data) <= MAX_FILE:
            raise ValueError("Choose a nonempty file up to 8 MiB.")
        if sheet is not None and (not isinstance(sheet,str) or len(sheet)>256):
            raise ValueError("Invalid sheet name.")
        if not PARSER_SLOTS.acquire(blocking=False):
            raise ValueError("Document parser is busy. Try again shortly.")
        try:
            process = subprocess.run([sys.executable, "-I", str(Path(__file__).resolve()), name.rsplit(".",1)[-1].lower(), sheet or ""],
                                     input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     timeout=PARSER_TIMEOUT, env={"PATH":"/usr/bin:/bin", "LANG":"C.UTF-8"})
            if process.returncode != 0 or len(process.stdout)>32 * 1024 * 1024:
                raise ValueError("Document extraction exceeded a safety limit or failed.")
            result = json.loads(process.stdout)
            if "error" in result:
                raise ValueError(result["error"])
            extracted = result["result"]
            if len(extracted["text"].encode()) > MAX_TEXT:
                raise ValueError("Extracted text exceeds the safety limit. Split the file.")
            return extracted
        except subprocess.TimeoutExpired:
            raise ValueError("Document extraction timed out. Split the file.") from None
        finally:
            PARSER_SLOTS.release()
    return _extract(name,data,sheet)


def _extract(name, data, sheet=None):
    """Return {kind, text, notes[, sheets, sheet]} or raise a user-facing ValueError."""
    if not isinstance(name, str) or not isinstance(data, bytes):
        raise ValueError("Attach a named file.")
    kind = name.rsplit(".", 1)[-1].lower()
    if kind not in KINDS:
        raise ValueError("Choose a CSV, TXT, MD, PDF, XLSX or DOCX file.")
    if not data or len(data) > MAX_FILE:
        raise ValueError("Choose a nonempty file up to 8 MiB.")
    try:
        if kind == "pdf":
            result = _pdf(data)
        elif kind == "xlsx":
            result = _xlsx(data, sheet)
        elif kind == "docx":
            result = _docx(data)
        else:
            result = {"text": data.decode("utf-8-sig"), "notes": []}
    except UnicodeDecodeError:
        raise ValueError("Save your file in UTF-8 first.") from None
    except ValueError:
        raise
    except Exception:
        # Parsers raise many unrelated types for damaged input.
        raise ValueError(f"Could not read this {kind.upper()} file. It may be damaged.") from None
    text = result["text"]
    if "\x00" in text:
        raise ValueError("File contains a NUL character; data was not changed.")
    if not text.strip():
        raise ValueError("No readable text found in this file.")
    if len(text.encode()) > MAX_TEXT:
        raise ValueError("Extracted text exceeds 5 MiB. Split the file.")
    return {**result, "text": text, "kind": kind}


def _pdf(data):
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ValueError("PDF support needs pypdf. Run: pip install -r requirements.txt") from None
    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("Password-protected PDFs are not supported.")
    if len(reader.pages) > MAX_PAGES:
        raise ValueError(f"PDF exceeds {MAX_PAGES} pages.")
    parts, empty, size = [], 0, 0
    for number, page in enumerate(reader.pages, 1):
        body = (page.extract_text() or "").strip()
        if not body:
            empty += 1
            continue
        size += len(body)
        if size > MAX_TEXT:
            raise ValueError("Extracted text exceeds 5 MiB. Split the file.")
        parts.append(f"--- page {number} ---\n{body}")
    if not parts:
        raise ValueError("This PDF has no text layer. Scanned pages need OCR, which is not supported.")
    notes = ["Check tables and columns: PDF text order can differ from the page layout."]
    if empty:
        notes.append(f"{empty} page(s) had no text and were skipped.")
    return {"text": "\n\n".join(parts), "notes": notes}


def _archive(data):
    try:
        archive = ZipFile(BytesIO(data))
    except BadZipFile:
        raise ValueError("Not a valid Office file.") from None
    members = archive.infolist()
    if len(members) > MAX_PARTS or sum(m.file_size for m in members) > MAX_UNPACKED:
        raise ValueError("Office file expands beyond the safety limit.")
    return archive


def _xml(archive, path):
    body = archive.read(path)
    # Office files never need a DTD or entities, even if they are harmless.
    try:
        return ET.fromstring(body, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except DefusedXmlException:
        raise ValueError("Office file contains a prohibited document type or entity.") from None


def _docx(data):
    with _archive(data) as archive:
        body = _xml(archive, "word/document.xml").find(W + "body")

    def paragraph(node):
        pieces = []
        for item in node.iter():
            if item.tag == W + "t":
                pieces.append(item.text or "")
            elif item.tag == W + "tab":
                pieces.append("\t")
            elif item.tag in (W + "br", W + "cr"):
                pieces.append("\n")
        return "".join(pieces)

    lines = []

    def walk(parent):
        for node in parent:
            if node.tag == W + "p":
                lines.append(paragraph(node))
            elif node.tag == W + "tbl":
                for row in node.iter(W + "tr"):
                    cells = [" ".join(paragraph(p) for p in cell.iter(W + "p")).strip()
                             for cell in row.findall(W + "tc")]
                    lines.append(" | ".join(cells))
            else:
                walk(node)

    walk(body)
    return {"text": "\n".join(lines).strip(),
            "notes": ["Body text and tables only. Headers, footers, comments and images are not read."]}


def _column(reference):
    value = 0
    for char in re.match(r"[A-Z]+", reference)[0]:
        value = value * 26 + ord(char) - 64
    return value - 1


def _date_styles(archive):
    """Indexes of cell styles that display a number as a date or time."""
    if "xl/styles.xml" not in archive.namelist():
        return set()
    root = _xml(archive, "xl/styles.xml")
    custom = {int(n.get("numFmtId")): n.get("formatCode", "") for n in root.iter(S + "numFmt")}
    dates = set(range(14, 23)) | set(range(45, 48))
    for ident, code in custom.items():
        bare = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", code)
        if re.search(r"[ymdhs]", bare, re.I):
            dates.add(ident)
        else:
            dates.discard(ident)
    formats = root.find(S + "cellXfs")
    if formats is None:
        return set()
    return {i for i, x in enumerate(formats.findall(S + "xf")) if int(x.get("numFmtId", 0)) in dates}


def _number(raw):
    """Undo binary floating point noise, e.g. 0.30000000000000004."""
    try:
        value = format(Decimal(format(float(raw), ".15g")), "f")
    except (ValueError, InvalidOperation):
        raise ValueError("Workbook contains an unreadable number.") from None
    if not Decimal(value).is_finite():
        raise ValueError("Workbook contains a non-finite number.")
    return value.rstrip("0").rstrip(".") if "." in value else value


def _date(raw, epoch):
    moment = epoch + timedelta(days=float(raw))
    if float(raw) < 1:
        return moment.strftime("%H:%M:%S")
    moment = (moment + timedelta(microseconds=500_000)).replace(microsecond=0)
    return moment.date().isoformat() if moment.time() == datetime.min.time() else moment.isoformat(" ")


def _xlsx(data, wanted):
    with _archive(data) as archive:
        book = _xml(archive, "xl/workbook.xml")
        links = {r.get("Id"): r.get("Target") for r in _xml(archive, "xl/_rels/workbook.xml.rels")}
        sheets = {n.get("name"): links[n.get(R + "id")] for n in book.iter(S + "sheet")}
        if not sheets:
            raise ValueError("Workbook has no sheets.")
        name = wanted or next(iter(sheets))
        if name not in sheets:
            raise ValueError("That sheet is not in the workbook.")
        target = sheets[name]
        path = target.lstrip("/") if target.startswith("/") else posixpath.normpath("xl/" + target)
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            for item in _xml(archive, "xl/sharedStrings.xml").findall(S + "si"):
                # Skip phonetic guides (rPh), which repeat the text.
                runs = item.findall(S + "t") + item.findall(f"{S}r/{S}t")
                shared.append("".join(t.text or "" for t in runs))
        dates = _date_styles(archive)
        flag = book.find(S + "workbookPr")
        epoch = (datetime(1904, 1, 1) if flag is not None and flag.get("date1904") in ("1", "true")
                 else datetime(1899, 12, 30))
        rows, unsaved, extracted_size = [], 0, 0
        for row in _xml(archive, path).iter(S + "row"):
            values = []
            for position, cell in enumerate(row.findall(S + "c")):
                column = _column(cell.get("r")) if cell.get("r") else position
                if column >= MAX_COLUMNS:
                    raise ValueError(f"Sheet exceeds {MAX_COLUMNS} columns.")
                raw, kind = cell.findtext(S + "v"), cell.get("t", "n")
                if kind == "inlineStr":
                    value = "".join(t.text or "" for t in cell.iter(S + "t"))
                elif raw is None:
                    value = ""
                    unsaved += cell.find(S + "f") is not None
                elif kind == "s":
                    value = shared[int(raw)]
                elif kind == "b":
                    value = "TRUE" if raw == "1" else "FALSE"
                elif kind in ("str", "e", "d"):
                    value = raw
                elif int(cell.get("s", 0)) in dates:
                    value = _date(raw, epoch)
                else:
                    value = _number(raw)
                extracted_size += len(value.encode("utf-8"))
                if extracted_size > MAX_TEXT:
                    raise ValueError("Extracted text exceeds 5 MiB. Split the file.")
                values.extend([""] * (column + 1 - len(values)))
                values[column] = value
            if any(values):
                rows.append(values)
            if len(rows) > MAX_ROWS:
                raise ValueError(f"Sheet exceeds {MAX_ROWS} rows.")
    if unsaved:
        # A silent blank would drop the amount from totals.
        raise ValueError(f"{unsaved} formula cell(s) have no saved value. Open and save the workbook in Excel first.")
    if not rows:
        raise ValueError("The selected sheet is empty.")
    width = max(len(r) for r in rows)
    while width and not any(len(r) >= width and r[width - 1] for r in rows):
        width -= 1
    stream = StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    for row in rows:
        writer.writerow((row + [""] * width)[:width])
        if stream.tell() > MAX_TEXT:
            raise ValueError("Extracted text exceeds 5 MiB. Split the file.")
    notes = [f"Read sheet '{name}' as CSV. The first nonempty row is the header. Hidden rows are included."]
    if len(sheets) > 1:
        notes.append(f"Workbook has {len(sheets)} sheets. One sheet is used per run.")
    return {"text": stream.getvalue(), "notes": notes, "sheets": list(sheets), "sheet": name}


if __name__ == "__main__":
    # This worker has no application credentials or database connection. The
    # subprocess is a resource boundary, not a replacement for an OS sandbox.
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (12, 13))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (512*1024*1024, 512*1024*1024))
    try:
        data = sys.stdin.buffer.read(MAX_FILE + 1)
        result = {"result": _extract("upload." + sys.argv[1], data, sys.argv[2] or None)}
    except ValueError as exc:
        result = {"error": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
