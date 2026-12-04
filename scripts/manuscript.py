"""Parse a manuscript into addressable blocks and sentences.

The output is deliberately dumb and stable: every block and sentence carries a
character range into a canonical text, and the canonical text is the concatenation
of block texts joined by a blank line. Offsets therefore survive a round trip
(``text[offset[0]:offset[1]] == block.text``), which is what the audit checks
before it will let a citation claim to be anchored.

Supported inputs: markdown (headings, lists, tables, captions, fences), LaTeX
(sections, paragraphs, \\cite), plain text (numbered or capitalised headings),
and PDF through ``pdftext``.

Whitespace is the only thing normalised: runs of spaces and newlines inside a
block collapse to one space. No wording is touched, because the manuscript is the
deliverable and must stay editable.
"""

import hashlib
import os
import re

import citelib
import pdftext

HEADING_MD = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
HEADING_TEX = re.compile(r"^\\(section|subsection|subsubsection|paragraph)\*?\{([^}]*)\}")
HEADING_NUM = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+([A-Z][^.]{2,90})$")
HEADING_CAPS = re.compile(r"^([A-Z][A-Z0-9 ,:&/().-]{6,80})$")

BIBLIO_HEADING = re.compile(
    r"^(?:\d+\.?\s*)?(references|bibliography|works cited|literature cited|参考文献|引用文献|参考资料)\s*$",
    re.I)

CAPTION = re.compile(r"^\s*(?:Table|Figure|Fig\.|Scheme|Chart)\s*\d+[a-z]?\s*[.:|)]", re.I)
LIST_ITEM = re.compile(r"^\s*(?:[-*+\u2022]|\d+[.)])\s+")

NUMERIC_CITE = re.compile(r"\[(\d+(?:\s*[-,\u2013]\s*\d+)*)\]")
KEYED_CITE = re.compile(r"\\(?:cite|citep|citet|parencite|nocite)\*?(?:\[[^\]]*\])*\{([^}]*)\}")
AUTHOR_YEAR = re.compile(r"\s*\(([^()]*?\b(?:1[5-9]\d{2}|20\d{2})[a-z]?[^()]*)\)")
# Narrative citation: "as Lahyani et al. (2013) reported". The name stays in the
# sentence after conversion, so only the parenthetical year is replaced.
NARRATIVE = re.compile(r"(?P<name>[A-Z][A-Za-z\u00c0-\u024f'\-]{2,}"
                       r"(?:\s+et\s+al\.|\s+and\s+[A-Z][A-Za-z\u00c0-\u024f'\-]+"
                       r"|\s*&\s*[A-Z][A-Za-z\u00c0-\u024f'\-]+)?)"
                       r"\s*\((?P<year>(?:1[5-9]\d{2}|20\d{2}))(?P<suffix>[a-z])?\)")
NOT_A_CITATION = re.compile(r"^\s*[\d.,\s%+\-/\u00b1\u2013]+$|"
                            r"\b(?:Fig|Table|Eq|Scheme|Section|Ref|No)\.?\s*\d")


def normalise(text):
    text = text.replace("\u00ad", "").replace("\ufeff", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"[ \t]+", " ", text)


# ------------------------------------------------------------------ detection

def detect_format(path, hint=None):
    if hint:
        return hint
    ext = os.path.splitext(path)[1].lower()
    return {".md": "markdown", ".markdown": "markdown", ".tex": "latex",
            ".txt": "text", ".pdf": "pdf", ".docx": "docx"}.get(ext, "text")


def find_citations(text):
    """Every citation-looking span, with its numbers/keys/author-year items."""
    spans = []
    taken = []
    for match in NUMERIC_CITE.finditer(text):
        numbers = parse_number_list(match.group(1))
        spans.append({"start": match.start(), "end": match.end(), "kind": "numeric",
                      "raw": match.group(0), "numbers": numbers})
        taken.append((match.start(), match.end()))
    for match in KEYED_CITE.finditer(text):
        keys = [k.strip() for k in match.group(1).split(",") if k.strip()]
        spans.append({"start": match.start(), "end": match.end(), "kind": "keyed",
                      "raw": match.group(0), "keys": keys})
        taken.append((match.start(), match.end()))
    for match in AUTHOR_YEAR.finditer(text):
        if any(s <= match.start() < e for s, e in taken):
            continue
        inner = match.group(1)
        if NOT_A_CITATION.search(inner):
            continue
        items = [item.strip() for item in re.split(r";\s*", inner) if item.strip()]
        if not items:
            continue
        spans.append({"start": match.start(), "end": match.end(), "kind": "author_year",
                      "raw": match.group(0), "items": items})
    for match in NARRATIVE.finditer(text):
        if any(start <= match.start() < end for start, end in taken):
            continue
        name = match.group("name").strip()
        if name.lower() in ("fig", "table", "eq", "section", "ref", "scheme"):
            continue
        spans.append({"start": match.start("year") - 1, "end": match.end(),
                      "kind": "author_year", "raw": match.group(0),
                      "items": ["%s, %s" % (re.sub(r"\s+et\s+al\.?$", " et al.", name),
                                            match.group("year"))],
                      "narrative": True})
    spans.sort(key=lambda span: span["start"])
    deduped = []
    for span in spans:
        if deduped and span["start"] < deduped[-1]["end"]:
            continue
        deduped.append(span)
    return deduped


def parse_number_list(raw):
    numbers = []
    for part in re.split(r"\s*,\s*", raw):
        if not part:
            continue
        bits = re.split(r"\s*[-\u2013]\s*", part)
        if len(bits) == 2 and bits[0].isdigit() and bits[1].isdigit():
            start, end = int(bits[0]), int(bits[1])
            if 0 < end - start <= 40:
                numbers.extend(range(start, end + 1))
                continue
        for bit in bits:
            if bit.strip().isdigit():
                numbers.append(int(bit.strip()))
    return numbers


# --------------------------------------------------------------------- parse

def _split_blocks(text, fmt):
    """[(kind, level, text)] in document order."""
    blocks = []
    lines = text.split("\n")
    buffer, buffer_start = [], None
    fence = None

    def flush():
        nonlocal buffer, buffer_start
        if buffer:
            joined = " ".join(part.strip() for part in buffer if part.strip())
            if joined.strip():
                blocks.append(("paragraph", 0, joined.strip()))
        buffer, buffer_start = [], None

    for raw_line in lines:
        line = raw_line.rstrip()
        stripped = line.strip()
        if fmt == "markdown":
            if stripped.startswith("```") or stripped.startswith("~~~"):
                marker = stripped[:3]
                if fence is None:
                    fence = marker
                    flush()
                elif fence == marker:
                    fence = None
                continue
            if fence is not None:
                continue
            if not stripped:
                flush()
                continue
            heading = HEADING_MD.match(stripped)
            if heading:
                flush()
                blocks.append(("heading", len(heading.group(1)), heading.group(2).strip()))
                continue
            if stripped.startswith("|"):
                flush()
                if blocks and blocks[-1][0] == "table":
                    blocks[-1] = ("table", 0, blocks[-1][2] + " " + stripped)
                else:
                    blocks.append(("table", 0, stripped))
                continue
            if CAPTION.match(stripped):
                flush()
                blocks.append(("caption", 0, stripped))
                continue
            if stripped.startswith("!["):
                flush()
                continue
            if LIST_ITEM.match(stripped):
                buffer.append(LIST_ITEM.sub("", stripped))
                continue
            if stripped.startswith(">"):
                buffer.append(stripped.lstrip("> ").strip())
                continue
            buffer.append(stripped)
        elif fmt == "latex":
            if stripped.startswith("%"):
                continue
            heading = HEADING_TEX.match(stripped)
            if heading:
                flush()
                level = {"section": 2, "subsection": 3, "subsubsection": 4, "paragraph": 5}[heading.group(1)]
                blocks.append(("heading", level, heading.group(2).strip()))
                continue
            if not stripped:
                flush()
                continue
            buffer.append(stripped)
        else:  # text / pdf
            if not stripped:
                flush()
                continue
            heading = HEADING_NUM.match(stripped) or HEADING_CAPS.match(stripped)
            if heading and len(stripped) < 100:
                flush()
                blocks.append(("heading", 2, stripped))
                continue
            buffer.append(stripped)
    flush()
    return blocks


def parse_text(text, fmt="markdown", source_id="src-manuscript"):
    """Return the manuscript model; offsets are into the returned canonical text."""
    raw = _split_blocks(normalise(text), fmt)
    blocks = []
    cursor = 0
    section = ""
    for kind, level, block_text in raw:
        block_text = re.sub(r"\s+", " ", block_text).strip()
        if not block_text:
            continue
        block_id = "b%04d" % (len(blocks) + 1)
        if kind == "heading":
            section = block_text
        block = {"block_id": block_id, "kind": kind, "level": level,
                 "section": section, "text": block_text,
                 "offset": [cursor, cursor + len(block_text)], "sentences": []}
        blocks.append(block)
        cursor += len(block_text) + 2  # blank line between blocks

    # Front matter (title, byline, date line) is not prose and must never be a
    # citation target, so it is marked before anything else looks at it.
    for block in blocks:
        if block["kind"] == "heading" and block["level"] >= 2:
            break
        if block["kind"] != "heading":
            block["kind"] = "front"

    canonical = assign_offsets(blocks)
    title = next((b["text"] for b in blocks if b["kind"] == "heading" and b["level"] == 1), "")
    return {
        "source_id": source_id,
        "format": fmt,
        "title": title,
        "blocks": blocks,
        "text": canonical,
        "sha256": citelib.sha256_text(canonical),
        "chars": len(canonical),
    }


def assign_offsets(blocks):
    """Give every block and sentence a range into the canonical text."""
    canonical = "\n\n".join(block["text"] for block in blocks)
    cursor = 0
    for block in blocks:
        start = cursor
        end = start + len(block["text"])
        block["offset"] = [start, end]
        sentences = []
        for index, (s, e) in enumerate(citelib.split_sentences(block["text"])):
            sentences.append({"sid": "%ss%02d" % (block["block_id"], index + 1),
                              "text": block["text"][s:e],
                              "offset": [start + s, start + e]})
        block["sentences"] = sentences
        cursor = end + 2
    return canonical


def parse_file(path, fmt=None, source_id="src-manuscript"):
    fmt = detect_format(path, fmt)
    notes = []
    if fmt == "pdf":
        extracted = pdftext.extract(path)
        if not extracted["text_layer"]:
            return {"source_id": source_id, "format": "pdf", "blocks": [], "text": "",
                    "status": "unusable", "reason": extracted["reason"],
                    "pages": extracted["pages"]}
        notes.append("pdf: %d pages, text layer extracted without a layout engine"
                     % extracted["pages"])
        model = parse_text(extracted["text"], "text", source_id)
        model["format"] = "pdf"
    elif fmt == "docx":
        return {"source_id": source_id, "format": "docx", "blocks": [], "text": "",
                "status": "unusable",
                "reason": "docx is not parsed: save as .md/.txt or pass the PDF"}
    else:
        model = parse_text(citelib.read_text(path), fmt, source_id)
    model["status"] = "ok"
    model["notes"] = notes
    return model


# --------------------------------------------------------------- bibliography

def split_bibliography(model):
    """Pull a trailing reference list out of the body, if the author left one."""
    blocks = model["blocks"]
    start = None
    for index, block in enumerate(blocks):
        if block["kind"] == "heading" and BIBLIO_HEADING.match(block["text"]):
            start = index
            break
    if start is None:
        model["bibliography"] = {"present": False, "entries": []}
        return model

    level = blocks[start]["level"]
    entries = []
    index = start + 1
    while index < len(blocks):
        block = blocks[index]
        if block["kind"] == "heading" and block["level"] <= level:
            break
        if block["kind"] in ("paragraph", "list_item"):
            entries.append(parse_bibliography_entry(block))
        index += 1
    body = blocks[:start] + blocks[index:]
    model["blocks"] = body
    # insert_at is where the regenerated list belongs: the heading was a
    # placeholder, so the list takes its place and the back matter stays put.
    model["bibliography"] = {"present": True, "entries": entries,
                             "heading": blocks[start]["text"], "insert_at": start}
    model["text"] = assign_offsets(body)
    model["chars"] = len(model["text"])
    return model


ENTRY_NUMBER = re.compile(r"^\s*(?:\[(\d+)\]|(\d+)[.)])\s*")


def parse_bibliography_entry(block):
    text = block["text"]
    match = ENTRY_NUMBER.match(text)
    number = None
    body = text
    if match:
        number = int(match.group(1) or match.group(2))
        body = text[match.end():].strip()
    return {"block_id": block["block_id"], "number": number, "text": body,
            "offset": block["offset"], "raw": text}


# ------------------------------------------------------------------ utilities

SENTENCE_STRIP = re.compile(r"\s+")

NUMERIC_ANY = re.compile(r"\s*\[[0-9][0-9,\-]*\??\]|\s*\[\?\]")


def plain_text(text):
    """Block text with all citation material removed, whitespace collapsed."""
    text = NUMERIC_ANY.sub("", text)
    spans = find_citations(text)
    if not spans:
        return SENTENCE_STRIP.sub(" ", text).strip()
    out, cursor = [], 0
    for span in spans:
        out.append(text[cursor:span["start"]])
        cursor = span["end"]
    out.append(text[cursor:])
    joined = re.sub(r"\s+", " ", "".join(out))
    return re.sub(r"\s+([.,;:!?])", r"\1", joined).strip()


def sentence_at(model, position):
    for block in model["blocks"]:
        start, end = block["offset"]
        if start <= position < end:
            for sentence in block["sentences"]:
                if sentence["offset"][0] <= position <= sentence["offset"][1]:
                    return block, sentence
            return block, None
    return None, None


def locate(model, sid):
    for block in model["blocks"]:
        for sentence in block["sentences"]:
            if sentence["sid"] == sid:
                return block, sentence
    return None, None
