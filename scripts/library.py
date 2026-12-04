"""Read a reference library into one normalised record shape.

Four input flavours are supported because that is what real submissions arrive
as: BibTeX (Zotero/JabRef), RIS (EndNote/CNKI), CSL-JSON (Pandoc/Zotero), and a
plain numbered list copied out of a PDF. Each parser is intentionally strict
about structure and lenient about spelling: a field that cannot be found is left
empty and recorded in `missing`, never inferred from the citation string unless
the parser had to fall back to it, in which case `inferred` says so.

Record shape (stable, used by every later stage):

    {id, source_index, source_format, raw_key, type, title, authors[], year,
     container, volume, issue, pages, doi, url, publisher, language, raw,
     missing[], inferred[]}
"""

import json
import os
import re

import citelib

TYPES = {"article", "book", "incollection", "inproceedings", "phdthesis",
         "techreport", "unpublished", "misc", "web", "report", "thesis"}

BIB_TYPE = {
    "article": "article", "book": "book", "inbook": "incollection", "incollection": "incollection",
    "inproceedings": "inproceedings", "conference": "inproceedings", "proceedings": "inproceedings",
    "phdthesis": "phdthesis", "mastersthesis": "phdthesis", "techreport": "techreport",
    "unpublished": "unpublished", "misc": "misc", "online": "web", "electronic": "web",
    "report": "report", "thesis": "thesis",
}

RIS_TYPE = {
    "JOUR": "article", "JFULL": "article", "EJOUR": "article", "BOOK": "book",
    "CHAP": "incollection", "ECHAP": "incollection", "CPAPER": "inproceedings",
    "CONF": "inproceedings", "THES": "phdthesis", "RPRT": "techreport",
    "UNPB": "unpublished", "ELEC": "web", "GEN": "misc", "NEWS": "misc",
}

CSL_TYPE = {
    "article-journal": "article", "article": "article", "book": "book",
    "chapter": "incollection", "paper-conference": "inproceedings",
    "thesis": "phdthesis", "report": "techreport", "manuscript": "unpublished",
    "webpage": "web", "posted-content": "unpublished",
}

DOI_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*|DOI:\s*)", re.I)
MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


# --------------------------------------------------------------------- common

def blank_record(index, fmt):
    return {"id": "rec-%04d" % (index + 1), "source_index": index, "source_format": fmt,
            "raw_key": "", "type": "misc", "title": "", "authors": [], "year": None,
            "container": "", "volume": "", "issue": "", "pages": "", "doi": "",
            "url": "", "publisher": "", "abstract": "", "language": "en", "raw": "",
            "missing": [], "inferred": []}


def split_authors(raw):
    """'Last, First and Other, A. B.' -> [{family, given}]."""
    if not raw:
        return []
    if isinstance(raw, list):
        return [a for a in raw if a]
    text = raw.replace("\n", " ")
    chunks = re.split(r"\s+and\s+|\s*;\s*", text)
    authors = []
    for chunk in chunks:
        chunk = chunk.strip().strip(",")
        if not chunk:
            continue
        if re.search(r"\bet\s+al\b", chunk, re.I):
            chunk = re.sub(r",?\s*et\s+al\.?", "", chunk, flags=re.I).strip()
        if not chunk:
            continue
        if "," in chunk:
            family, given = chunk.split(",", 1)
        else:
            bits = chunk.split()
            family, given = bits[-1], " ".join(bits[:-1])
        family = re.sub(r"[{}]", "", family).strip()
        given = re.sub(r"[{}]", "", given).strip()
        if family:
            authors.append({"family": family, "given": given})
    return authors


def split_authors_cn(raw):
    """Chinese lists separated by commas and '等'."""
    authors = split_authors(raw)
    return authors


HTML_ENTITIES = [("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'),
                 ("&#39;", "'"), ("&apos;", "'"), ("&nbsp;", " ")]


def clean_field(value):
    if value is None:
        return ""
    value = str(value)
    for entity, char in HTML_ENTITIES:
        value = value.replace(entity, char)
    value = re.sub(r"&#x([0-9A-Fa-f]+);", lambda m: chr(int(m.group(1), 16)), value)
    value = re.sub(r"</?(?:i|b|em|strong|sub|sup|sc|span)[^>]*>", "", value)
    value = re.sub(r"\\([&%$#_{}])", r"\1", value)
    value = value.replace("{", "").replace("}", "")
    value = value.replace("\u2013", "-").replace("\u2014", "-").replace("\u2011", "-")
    return re.sub(r"\s+", " ", value).strip()


def norm_doi(value):
    text = clean_field(value)
    text = DOI_PREFIX.sub("", text)
    text = text.rstrip(".,;)]}'\"")
    return text


def norm_pages(value):
    text = clean_field(value).replace("--", "-").replace("\u2013", "-")
    match = re.match(r"^\s*([A-Za-z]?\d+)\s*-\s*([A-Za-z]?\d+)\s*$", text)
    if match:
        return "%s-%s" % (match.group(1), match.group(2))
    match = re.match(r"^\s*([A-Za-z]?\d+)\s*$", text)
    return match.group(1) if match else text


def norm_year(value):
    if isinstance(value, int):
        return value if 1400 < value < 2100 else None
    text = str(value or "")
    years = re.findall(r"(1[5-9]\d{2}|20\d{2})", text)
    return int(years[0]) if years else None


# --------------------------------------------------------------------- BibTeX

def parse_bibtex(text):
    entries = []
    index = 0
    while True:
        start = text.find("@", index)
        if start < 0:
            break
        brace = text.find("{", start)
        if brace < 0:
            break
        kind = text[start + 1:brace].strip().lower()
        depth, cursor = 1, brace + 1
        while cursor < len(text) and depth:
            if text[cursor] == "{":
                depth += 1
            elif text[cursor] == "}":
                depth -= 1
            cursor += 1
        body = text[brace + 1:cursor - 1]
        index = cursor
        if kind in ("comment", "preamble", "string"):
            continue
        if kind not in BIB_TYPE:
            kind = "misc"
        comma = body.find(",")
        key = body[:comma].strip() if comma > 0 else body.strip()
        fields = parse_bib_fields(body[comma + 1:] if comma > 0 else "")
        rec = blank_record(len(entries), "bibtex")
        rec["raw_key"] = key
        rec["type"] = BIB_TYPE.get(kind, "misc")
        rec["raw"] = "@%s{%s}" % (kind, key)
        rec["title"] = clean_field(fields.get("title"))
        rec["authors"] = split_authors(fields.get("author") or fields.get("editor"))
        rec["year"] = norm_year(fields.get("year") or fields.get("date"))
        rec["container"] = clean_field(fields.get("journal") or fields.get("booktitle")
                                       or fields.get("journaltitle"))
        rec["volume"] = clean_field(fields.get("volume"))
        rec["issue"] = clean_field(fields.get("number") or fields.get("issue"))
        rec["pages"] = norm_pages(fields.get("pages"))
        rec["doi"] = norm_doi(fields.get("doi"))
        rec["url"] = clean_field(fields.get("url"))
        rec["publisher"] = clean_field(fields.get("publisher") or fields.get("school")
                                       or fields.get("institution"))
        rec["abstract"] = clean_field(fields.get("abstract"))
        entries.append(rec)
    return entries


def parse_bib_fields(body):
    fields = {}
    cursor = 0
    pattern = re.compile(r"([A-Za-z][A-Za-z0-9_-]*)\s*=\s*")
    while cursor < len(body):
        match = pattern.search(body, cursor)
        if not match:
            break
        name = match.group(1).lower()
        pos = match.end()
        if pos < len(body) and body[pos] == "{":
            depth, end = 0, pos
            while end < len(body):
                if body[end] == "{":
                    depth += 1
                elif body[end] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                end += 1
            value = body[pos + 1:end]
            cursor = end + 1
        elif pos < len(body) and body[pos] == '"':
            end = body.find('"', pos + 1)
            value = body[pos + 1:end if end > 0 else len(body)]
            cursor = (end + 1) if end > 0 else len(body)
        else:
            end = body.find(",", pos)
            value = body[pos:end if end > 0 else len(body)]
            cursor = (end + 1) if end > 0 else len(body)
        fields[name] = value.strip()
    return fields


# ------------------------------------------------------------------------ RIS

def parse_ris(text):
    entries, current = [], {}
    for line in text.replace("\r\n", "\n").split("\n"):
        match = re.match(r"^([A-Z][A-Z0-9])\s{1,2}-\s?(.*)$", line)
        if not match:
            continue
        tag, value = match.group(1), match.group(2).strip()
        if tag == "TY":
            current = {"TY": value}
            continue
        if tag == "ER":
            if current:
                entries.append(current)
            current = {}
            continue
        current.setdefault(tag, [])
        if tag in ("AU", "A1", "A2"):
            current.setdefault(tag, [])
            current[tag].append(value)
        else:
            current[tag] = value
    if current:
        entries.append(current)

    records = []
    for entry in entries:
        rec = blank_record(len(records), "ris")
        rec["type"] = RIS_TYPE.get(entry.get("TY", "GEN"), "misc")
        rec["raw"] = "TY  - %s … ER  -" % entry.get("TY", "")
        rec["title"] = clean_field(entry.get("TI") or entry.get("T1"))
        authors = entry.get("AU") or entry.get("A1") or []
        rec["authors"] = split_authors("; ".join(authors))
        rec["year"] = norm_year(entry.get("PY") or entry.get("Y1") or entry.get("DA"))
        rec["container"] = clean_field(entry.get("JO") or entry.get("JF") or entry.get("T2"))
        rec["volume"] = clean_field(entry.get("VL"))
        rec["issue"] = clean_field(entry.get("IS"))
        start_page = clean_field(entry.get("SP"))
        end_page = clean_field(entry.get("EP"))
        rec["pages"] = norm_pages(("%s-%s" % (start_page, end_page)).strip("-") if start_page else "")
        rec["doi"] = norm_doi(entry.get("DO"))
        rec["url"] = clean_field(entry.get("UR"))
        rec["publisher"] = clean_field(entry.get("PB"))
        records.append(rec)
    return records


# ------------------------------------------------------------------ CSL-JSON

def parse_csl(text):
    data = json.loads(text)
    if isinstance(data, dict):
        data = data.get("items") or data.get("records") or [data]
    records = []
    for item in data:
        rec = blank_record(len(records), "csl-json")
        rec["type"] = CSL_TYPE.get(str(item.get("type", "")).lower(), "misc")
        rec["title"] = clean_field(item.get("title"))
        rec["authors"] = [{"family": clean_field(a.get("family")),
                           "given": clean_field(a.get("given") or a.get("literal"))}
                          for a in (item.get("author") or []) if a]
        issued = item.get("issued") or item.get("published") or {}
        parts = (issued.get("date-parts") or [[None]])[0]
        rec["year"] = norm_year(parts[0] if parts else None)
        rec["container"] = clean_field(item.get("container-title") or item.get("collection-title"))
        rec["volume"] = clean_field(item.get("volume"))
        rec["issue"] = clean_field(item.get("issue"))
        rec["pages"] = norm_pages(item.get("page"))
        rec["doi"] = norm_doi(item.get("DOI") or item.get("doi"))
        rec["url"] = clean_field(item.get("URL"))
        rec["publisher"] = clean_field(item.get("publisher"))
        rec["raw_key"] = clean_field(item.get("id"))
        rec["raw"] = json.dumps(item, ensure_ascii=False)[:400]
        records.append(rec)
    return records


# ------------------------------------------------------------- plain list

PLAIN = re.compile(
    r"^(?P<authors>.*?)\((?P<year>\d{4})[a-z]?\)\.?\s*(?P<title>.*?)\.\s*(?P<rest>.*)$", re.S)


def parse_plain(text):
    """Numbered reference list, mostly APA/Vancouver-ish strings."""
    records = []
    for line in text.replace("\r\n", "\n").split("\n"):
        line = line.strip()
        if len(line) < 25:
            continue
        number = None
        match = re.match(r"^\[?(\d+)[\].)]\s*", line)
        if match:
            number = int(match.group(1))
            line = line[match.end():]
        rec = blank_record(len(records), "plain")
        rec["raw_key"] = str(number or len(records) + 1)
        rec["raw"] = line
        doi = re.search(r"(10\.\d{4,9}/[^\s,;]+)", line)
        if doi:
            rec["doi"] = norm_doi(doi.group(1))
        parsed = PLAIN.match(line)
        if parsed:
            rec["authors"] = split_authors(parsed.group("authors").rstrip(", "))
            rec["year"] = norm_year(parsed.group("year"))
            rec["title"] = clean_field(parsed.group("title"))
            rest = parsed.group("rest")
            pages = re.search(r"(\d+)\s*[-\u2013]\s*(\d+)", rest)
            if pages:
                rec["pages"] = "%s-%s" % (pages.group(1), pages.group(2))
            volume = re.search(r"(?:^|[,;\s])(\d{1,4})\s*(?:\((\d{1,3})\))?", rest)
            if volume:
                rec["volume"] = volume.group(1)
                rec["issue"] = volume.group(2) or ""
            container = re.split(r"[,.]", rest.strip())[0] if rest else ""
            rec["container"] = clean_field(container)
            rec["inferred"] = [name for name in ("title", "year", "authors") if rec.get(name)]
        else:
            rec["title"] = clean_field(line)
            rec["missing"] = ["authors", "year"]
        records.append(rec)
    return records


# --------------------------------------------------------------------- entry

def parse_file(path):
    text = citelib.read_text(path)
    ext = os.path.splitext(path)[1].lower()
    if ext == ".bib" or text.lstrip().startswith("@"):
        return parse_bibtex(text), "bibtex"
    if ext == ".ris" or re.search(r"^TY\s{1,2}-", text, re.M):
        return parse_ris(text), "ris"
    if ext in (".json", ".csl") or text.lstrip().startswith(("[", "{")):
        return parse_csl(text), "csl-json"
    return parse_plain(text), "plain"


REQUIRED = {
    "article": ["authors", "title", "container", "year"],
    "book": ["authors", "title", "publisher", "year"],
    "incollection": ["authors", "title", "container", "year"],
    "inproceedings": ["authors", "title", "container", "year"],
    "phdthesis": ["authors", "title", "publisher", "year"],
    "techreport": ["authors", "title", "publisher", "year"],
    "unpublished": ["authors", "title", "year"],
    "web": ["authors", "title", "url"],
    "misc": ["authors", "title", "year"],
    "report": ["authors", "title", "year"],
    "thesis": ["authors", "title", "year"],
}


def finish(records):
    """Fill `missing` and drop parser noise without losing the raw string."""
    for rec in records:
        rec["title"] = clean_field(rec.get("title"))
        rec["container"] = clean_field(rec.get("container"))
        if rec["type"] not in TYPES:
            rec["type"] = "misc"
        missing = []
        for field in REQUIRED.get(rec["type"], ["authors", "title", "year"]):
            value = rec.get(field)
            if field == "authors":
                if not value:
                    missing.append(field)
            elif value in (None, "", 0):
                missing.append(field)
        rec["missing"] = missing
        if rec["doi"] and not citelib.is_doi(rec["doi"]):
            rec.setdefault("inferred", []).append("doi_shape")
    return records


def load(path):
    records, fmt = parse_file(path)
    return finish(records), fmt
