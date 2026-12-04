"""Render the rewritten manuscript and the reference list.

Three target styles are implemented end to end — GB/T 7714—2015 (顺序编码制),
APA 7th (author-date) and Vancouver (numeric) — because the interesting failure of
citation tools is not "which style" but "does the marker, the list and the text
still agree after conversion". Numbering is passed in, never stored here.

The same segment list feeds markdown, HTML and DOCX, so the superscript you see in
the preview is the superscript that ends up in the .docx. Nothing is re-parsed
from the markdown to produce the Office file.

DOCX is written directly as OOXML (zipfile + XML), because the runtime has no
python-docx and a citation tool whose output cannot be opened in Word is not
finished.
"""

import io
import json
import os
import re
import zipfile

import citelib

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(os.path.dirname(HERE), "assets")

STYLE_CACHE = {}


def styles():
    if not STYLE_CACHE:
        data = citelib.read_json(os.path.join(ASSETS, "styles.json"))
        for style in data["styles"]:
            STYLE_CACHE[style["id"]] = style
    return STYLE_CACHE


def style(spec_id):
    table = styles()
    if spec_id in table:
        return table[spec_id]
    raise SystemExit("unknown style %r; known: %s" % (spec_id, ", ".join(sorted(table))))


# ------------------------------------------------------------------- authors

def initials(given):
    """First letter of each given-name word: "M Julia" -> "MJ"."""
    words = re.findall(r"[A-Za-z\u00c0-\u024f][A-Za-z\u00c0-\u024f'-]*", given or "")
    return "".join(word[0].upper() for word in words)


def initials_dotted(given):
    words = re.findall(r"[A-Za-z\u00c0-\u024f][A-Za-z\u00c0-\u024f'-]*", given or "")
    return " ".join("%s." % word[0].upper() for word in words)


def end(text):
    """Exactly one sentence-final period."""
    text = (text or "").rstrip()
    text = re.sub(r"\.+$", ".", text)
    return text if text.endswith(".") else text + "."


def author_list(record, spec):
    people = [a for a in record.get("authors") or [] if a.get("family")]
    form = spec["authors"]["form"]
    limit = spec["authors"].get("max") or 3
    chinese = any(re.search(r"[\u4e00-\u9fff]", a["family"]) for a in people)
    etal = spec["authors"].get("etal_zh") if chinese and spec["authors"].get("etal_zh") \
        else spec["authors"].get("etal_en", "et al.")

    def one(person):
        family = person["family"].strip()
        given = (person.get("given") or "").strip()
        if form == "family-initials-upper":
            text = "%s %s" % (family.upper(), initials(given))
        elif form == "family-initials":
            text = "%s %s" % (family, initials(given))
        elif form == "family-comma-initials":
            text = "%s, %s" % (family, initials_dotted(given))
        elif form == "family-full":
            text = "%s, %s" % (family, given)
        else:
            text = family
        return re.sub(r"\s+", " ", text).strip().rstrip(",")

    if not people:
        return spec["authors"].get("anonymous", "Anon.")
    if len(people) <= limit:
        rendered = [one(person) for person in people]
        if form == "family-comma-initials" and len(rendered) > 1:
            return ", ".join(rendered[:-1]) + ", & " + rendered[-1]
        return spec["authors"].get("separator", ", ").join(rendered)
    head = [one(person) for person in people[:limit]]
    return spec["authors"].get("separator", ", ").join(head) + spec["authors"].get("etal_sep", ", ") + etal


def author_year_label(record, spec):
    """In-text label for author-date styles."""
    people = [a for a in record.get("authors") or [] if a.get("family")]
    if not people:
        return spec["authors"].get("anonymous", "Anon.")
    if len(people) == 1:
        names = people[0]["family"]
    elif len(people) == 2:
        names = "%s and %s" % (people[0]["family"], people[1]["family"])
    else:
        names = "%s et al." % people[0]["family"]
    return "%s, %s" % (names, record.get("year") or "n.d.")


# -------------------------------------------------------------------- entry

TYPE_TAG = {"article": "J", "book": "M", "incollection": "M", "inproceedings": "C",
            "phdthesis": "D", "techreport": "R", "unpublished": "Z", "misc": "Z",
            "web": "EB/OL", "report": "R", "thesis": "D"}


def clean(text):
    text = (text or "").replace("\u2010", "-").replace("\u2011", "-")
    return re.sub(r"\s+", " ", text).strip()


def sentence_case(text):
    text = clean(text)
    if not text:
        return text
    return text[0].upper() + text[1:]


def pages_text(pages):
    if not pages:
        return ""
    return str(pages).replace("--", "-").replace("\u2013", "-")


def doi_text(doi, spec):
    if not doi:
        return ""
    template = spec.get("doi") or "DOI:{doi}."
    return template.format(doi=doi)


def format_gbt(record, number, spec):
    authors = author_list(record, spec)
    year = record.get("year") or "n.d."
    title = clean(record.get("title"))
    container = clean(record.get("container"))
    volume = clean(record.get("volume"))
    issue = clean(record.get("issue"))
    pages = pages_text(record.get("pages"))
    tag = TYPE_TAG.get(record.get("type"), "Z")
    parts = ["[%d] %s %s[%s]." % (number, end(authors), title, tag)]
    if record.get("type") in ("book", "phdthesis", "techreport"):
        place = clean(record.get("publisher")) or clean(record.get("container"))
        tail = "%s, %s" % (place, year) if place else str(year)
        parts.append(tail + ".")
    else:
        head = container or ""
        tail = "%s, %s" % (head, year) if head else str(year)
        if volume and issue:
            tail += ", %s(%s)" % (volume, issue)
        elif volume:
            tail += ", %s" % volume
        if pages:
            tail += ": %s" % pages
        parts.append(tail + ".")
    doi = doi_text(record.get("doi"), spec)
    if doi:
        parts.append(doi)
    return " ".join(parts)


def format_vancouver(record, number, spec):
    authors = author_list(record, spec)
    year = record.get("year") or "n.d."
    title = clean(record.get("title"))
    container = clean(record.get("container"))
    volume = clean(record.get("volume"))
    issue = clean(record.get("issue"))
    pages = pages_text(record.get("pages"))
    out = "%d. %s %s." % (number, end(authors), title)
    if container:
        out += " %s." % container
    locator = str(year)
    if volume:
        locator += ";%s" % volume
        if issue:
            locator += "(%s)" % issue
    if pages:
        locator += ":%s" % pages
    out += " %s." % locator
    if record.get("doi"):
        out += " doi:%s." % record["doi"]
    return out


def format_apa(record, number, spec):
    authors = author_list(record, spec)
    year = record.get("year") or "n.d."
    title = clean(record.get("title"))
    container = clean(record.get("container"))
    volume = clean(record.get("volume"))
    issue = clean(record.get("issue"))
    pages = pages_text(record.get("pages"))
    out = "%s (%s). %s." % (authors, year, title)
    if container:
        out += " %s" % container
        if volume:
            out += ", %s" % volume
            if issue:
                out += "(%s)" % issue
        if pages:
            out += ", %s" % pages
        out += "."
    if record.get("doi"):
        out += " https://doi.org/%s" % record["doi"]
    return out


FORMATTERS = {"gbt7714-2015": format_gbt, "vancouver": format_vancouver, "apa-7": format_apa}


def format_entry(record, number, style_id):
    spec = style(style_id)
    return FORMATTERS[style_id](record, number, spec)


# ------------------------------------------------------------------- markers

def compress(numbers):
    """[1,2,3,5] -> "1-3,5" (runs of three or more collapse, as GB/T allows)."""
    numbers = sorted(set(numbers))
    if not numbers:
        return ""
    chunks = []
    start = previous = numbers[0]
    for number in numbers[1:] + [None]:
        if number is not None and number == previous + 1:
            previous = number
            continue
        if previous - start >= 2:
            chunks.append("%d-%d" % (start, previous))
        elif previous == start:
            chunks.append(str(start))
        else:
            chunks.extend([str(start), str(previous)])
        if number is not None:
            start = previous = number
    return ",".join(chunks)


def marker_text(record_ids, numbers, style_id, by_id, missing=False):
    spec = style(style_id)
    if spec["system"] == "numeric":
        nums = [numbers["numbers"][rid] for rid in record_ids if rid in numbers["numbers"]]
        body = compress(nums) if nums else ""
        if missing:
            body = (body + ",?") if body else "?"
        return spec["marker"]["template"].format(numbers=body)
    labels = [author_year_label(by_id[rid], spec) for rid in record_ids if rid in by_id]
    if missing:
        labels.append("?")
    return "(" + "; ".join(labels) + ")" if labels else "(?)"


def marker_superscript(style_id):
    return bool(style(style_id)["marker"].get("superscript"))


# ------------------------------------------------------------------ assembly

def block_segments(block, slots, numbers, style_id, by_id):
    """[(text, kind)] where kind is 'text' or 'marker'."""
    text = block["text"]
    base = block["offset"][0]
    spans = []
    for slot in slots:
        start, end = slot["absolute"][0] - base, slot["absolute"][1] - base
        spans.append((start, end, slot))
    spans.sort(key=lambda row: (row[0], row[1]))
    segments, cursor = [], 0
    for start, end, slot in spans:
        if start < cursor:
            continue
        if start > cursor:
            segments.append((text[cursor:start], "text"))
        resolved = [rid for rid in slot["records"] if rid in numbers["numbers"]]
        missing = slot["status"] == "needs_review"
        if slot["kind"] == "inserted" and not resolved:
            segments.append((text[start:end], "text"))
        elif slot["inserted"]:
            marker = marker_text(resolved, numbers, style_id, by_id, missing)
            segments.append((marker, "marker"))
        else:
            marker = marker_text(resolved, numbers, style_id, by_id, missing)
            segments.append((marker, "marker"))
        cursor = max(cursor, end)
    if cursor < len(text):
        segments.append((text[cursor:], "text"))
    merged = []
    for chunk, kind in segments:
        if merged and merged[-1][1] == kind == "text":
            merged[-1] = (merged[-1][0] + chunk, kind)
        else:
            merged.append((chunk, kind))
    return merged


def manuscript_markdown(model, plan, style_id):
    by_id = {record["id"]: record for record in plan["_records"]}
    numbers = plan["numbering"]
    out = []
    for block in model["blocks"]:
        slots = [slot for slot in plan["slots"] if slot["block_id"] == block["block_id"]]
        segments = block_segments(block, slots, numbers, style_id, by_id)
        text = "".join(chunk for chunk, _ in segments)
        if block["kind"] == "heading":
            out.extend(["#" * min(block["level"], 6) + " " + text, ""])
        elif block["kind"] == "front":
            out.extend([text, ""])
        elif block["kind"] == "table":
            out.extend([text, ""])
        elif block["kind"] == "caption":
            out.extend([text, ""])
        else:
            out.extend([text, ""])
        if plan.get("_insert_bibliography_at") == block["block_id"]:
            out.extend(bibliography_markdown(model, plan, style_id))
    return "\n".join(out).rstrip() + "\n"


def bibliography_markdown(model, plan, style_id):
    by_id = {record["id"]: record for record in plan["_records"]}
    numbers = plan["numbering"]
    spec = style(style_id)
    lines = ["## " + spec.get("bibliography_heading", "References"), ""]
    for position, record_id in enumerate(numbers["order"]):
        record = by_id[record_id]
        number = numbers["numbers"][record_id]
        lines.append(format_entry(record, number, style_id))
        lines.append("")
    return lines


# ---------------------------------------------------------------------- HTML

HTML_HEAD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>%(title)s</title>
<style>
:root { --ink:#1a1a1a; --muted:#5b6470; --rule:#d8dee6; --mark:#b3261e; }
body { margin:0; background:#f6f7f9; color:var(--ink);
  font:16px/1.65 "Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif; }
main { max-width: 46rem; margin: 0 auto; padding: 3rem 1.5rem 6rem; background:#fff;
  box-shadow: 0 0 0 1px #e6e9ee; }
h1 { font-size:1.6rem; line-height:1.3; margin:0 0 .4rem; }
h2 { font-size:1.12rem; margin:2rem 0 .5rem; }
p { margin:0 0 .9rem; text-align:justify; }
sup { font-size:.72em; }
.meta { color:var(--muted); font-size:.9rem; margin-bottom:1.6rem;
  border-bottom:1px solid var(--rule); padding-bottom:1rem; }
.marker { color:var(--mark); font-weight:600; }
.refs { border-top:1px solid var(--rule); margin-top:2.4rem; padding-top:1rem; }
.refs p { text-align:left; font-size:.92rem; padding-left:2rem; text-indent:-2rem;
  margin:0 0 .55rem; }
.note { background:#fff8e6; border-left:3px solid #d9a441; padding:.6rem .8rem;
  font-size:.86rem; color:#5a4a26; margin:1.5rem 0; }
</style></head><body><main>
"""


def esc(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def manuscript_html(model, plan, style_id, title, note=""):
    by_id = {record["id"]: record for record in plan["_records"]}
    numbers = plan["numbering"]
    spec = style(style_id)
    sup = spec["marker"].get("superscript", False)
    body = [HTML_HEAD % {"title": esc(title or "manuscript")}]
    body.append("<h1>%s</h1>" % esc(title or ""))
    body.append('<div class="meta">%s citations · %s records · style %s</div>'
                % (len(plan["slots"]), len(numbers["order"]), spec["label"]))
    if note:
        body.append('<div class="note">%s</div>' % esc(note))
    for block in model["blocks"]:
        slots = [slot for slot in plan["slots"] if slot["block_id"] == block["block_id"]]
        segments = block_segments(block, slots, numbers, style_id, by_id)
        inner = []
        for chunk, kind in segments:
            if kind == "text":
                inner.append(esc(chunk))
            elif sup:
                inner.append('<sup class="marker">%s</sup>' % esc(chunk))
            else:
                inner.append('<span class="marker">%s</span>' % esc(chunk))
        text = "".join(inner)
        if block["kind"] == "heading":
            tag = "h1" if block["level"] == 1 else ("h2" if block["level"] <= 2 else "h3")
            body.append("<%s>%s</%s>" % (tag, text, tag))
        elif block["kind"] == "front":
            body.append('<p class="meta">%s</p>' % text)
        else:
            body.append("<p>%s</p>" % text)
        if plan.get("_insert_bibliography_at") == block["block_id"]:
            body.extend(bibliography_html(model, plan, style_id))
    if not plan.get("_insert_bibliography_at"):
        body.extend(bibliography_html(model, plan, style_id))
    body.append("</main></body></html>")
    return "\n".join(body)


def bibliography_html(model, plan, style_id):
    spec = style(style_id)
    by_id = {record["id"]: record for record in plan["_records"]}
    numbers = plan["numbering"]
    out = ['<div class="refs"><h2>%s</h2>' % esc(spec.get("bibliography_heading", "References"))]
    for record_id in numbers["order"]:
        out.append("<p>%s</p>" % esc(format_entry(by_id[record_id],
                                                  numbers["numbers"][record_id], style_id)))
    out.append("</div>")
    return out


# ---------------------------------------------------------------------- DOCX

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>"""

DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr>
<w:rFonts w:ascii="Cambria" w:hAnsi="Cambria" w:eastAsia="Songti SC"/><w:sz w:val="22"/>
</w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="288" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:styleId="Normal" w:default="1"><w:name w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>
<w:pPr><w:spacing w:before="240" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr>
<w:rPr><w:b/><w:sz w:val="34"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>
<w:pPr><w:spacing w:before="240" w:after="100"/><w:outlineLvl w:val="1"/></w:pPr>
<w:rPr><w:b/><w:sz w:val="26"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Bibliography"><w:name w:val="Bibliography"/><w:basedOn w:val="Normal"/>
<w:pPr><w:spacing w:after="60"/><w:ind w:left="567" w:hanging="567"/></w:pPr>
<w:rPr><w:sz w:val="19"/></w:rPr></w:style>
</w:styles>"""


def docx_runs(segments, sup):
    runs = []
    for chunk, kind in segments:
        if not chunk:
            continue
        props = "<w:rPr><w:vertAlign w:val=\"superscript\"/></w:rPr>" if (kind == "marker" and sup) else ""
        runs.append('<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>' % (props, esc(chunk)))
    return "".join(runs)


def docx_paragraph(segments, sup, style_id="Normal", extra=""):
    ppr = '<w:pPr><w:pStyle w:val="%s"/>%s</w:pPr>' % (style_id, extra)
    return "<w:p>%s%s</w:p>" % (ppr, docx_runs(segments, sup))


def write_docx(path, model, plan, style_id, title):
    by_id = {record["id"]: record for record in plan["_records"]}
    numbers = plan["numbering"]
    spec = style(style_id)
    sup = spec["marker"].get("superscript", False)
    body = []
    body.append(docx_paragraph([(title or "Manuscript", "text")], False, "Heading1"))
    for block in model["blocks"]:
        slots = [slot for slot in plan["slots"] if slot["block_id"] == block["block_id"]]
        segments = block_segments(block, slots, numbers, style_id, by_id)
        if block["kind"] == "heading":
            level = "Heading1" if block["level"] == 1 else "Heading2"
            body.append(docx_paragraph(segments, sup, level))
        else:
            body.append(docx_paragraph(segments, sup))
        if plan.get("_insert_bibliography_at") == block["block_id"]:
            body.extend(docx_bibliography(model, plan, style_id))
    if not plan.get("_insert_bibliography_at"):
        body.extend(docx_bibliography(model, plan, style_id))

    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body>%s<w:sectPr><w:pgSz w:w=\"11906\" w:h=\"16838\"/>"
                "<w:pgMar w:top=\"1440\" w:right=\"1440\" w:bottom=\"1440\" w:left=\"1440\"/>"
                "</w:sectPr></w:body></w:document>" % "".join(body))
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"'
            ' xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>%s</dc:title><dc:creator>paper-citation-manager</dc:creator>"
            "</cp:coreProperties>" % esc(title or ""))

    citelib.ensure_dir(os.path.dirname(path))
    # A fixed timestamp per part: two runs over the same input must produce the
    # same bytes, or "reproducible" only means "similar".
    stamp = (1980, 1, 1, 0, 0, 0)
    parts = [("[Content_Types].xml", CONTENT_TYPES), ("_rels/.rels", ROOT_RELS),
             ("word/_rels/document.xml.rels", DOC_RELS), ("word/document.xml", document),
             ("word/styles.xml", STYLES_XML), ("docProps/core.xml", core)]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts:
            info = zipfile.ZipInfo(name, date_time=stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            archive.writestr(info, data)


def docx_bibliography(model, plan, style_id):
    spec = style(style_id)
    by_id = {record["id"]: record for record in plan["_records"]}
    numbers = plan["numbering"]
    out = [docx_paragraph([(spec.get("bibliography_heading", "References"), "text")], False, "Heading2")]
    for record_id in numbers["order"]:
        text = format_entry(by_id[record_id], numbers["numbers"][record_id], style_id)
        out.append(docx_paragraph([(text, "text")], False, "Bibliography"))
    return out
