"""Minimal PDF text extraction, standard library only.

The platform may hand a case a real PDF. There is no guarantee that a text layer
exists, and no third-party parser is available in the runtime image, so this
module does the smallest honest thing:

  * inflate content streams (FlateDecode), ignore images and fonts
  * follow BT/ET, Tf, Td/TD/Tm/T*, Tj/TJ/'/" and rebuild lines from the text
    matrix, so paragraph order follows the visual page rather than stream order
  * decode literal and hex strings, including UTF-16BE with BOM and the standard
    PDFDocEncoding subset

It does not map fonts through /ToUnicode, so a PDF that stores text as glyph ids
or with a custom encoding extracts as mojibake. That is detected (the ratio of
replacement characters) and reported as `text_layer: false` instead of being
passed downstream as if it were readable. Callers must treat that as a failure,
not as an empty document.
"""

import re
import zlib

WHITESPACE = b" \t\r\n\f\x00"

OBJ_RE = re.compile(rb"(\d+)\s+(\d+)\s+obj\b(.*?)\bendobj\b", re.S)
STREAM_RE = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.S)


def _inflate(data):
    for wbits in (15, -15):
        try:
            return zlib.decompress(data, wbits)
        except zlib.error:
            continue
    try:
        return zlib.decompressobj().decompress(data)
    except zlib.error:
        return b""


def _content_streams(raw):
    """Every decompressed content stream, in file order."""
    out = []
    for match in OBJ_RE.finditer(raw):
        header = match.group(3)
        stream = STREAM_RE.search(header)
        if not stream:
            continue
        body = stream.group(1)
        if b"/FlateDecode" in header:
            body = _inflate(body)
        elif b"/Filter" in header:
            # DCTDecode (images) and friends: not text.
            continue
        if body:
            out.append(body)
    return out


def _decode_string(token):
    """Decode a PDF string token body (without delimiters)."""
    if token.startswith(b"<"):
        hexes = re.sub(rb"[^0-9A-Fa-f]", b"", token)
        if len(hexes) % 2:
            hexes += b"0"
        raw = bytes.fromhex(hexes.decode("ascii"))
    else:
        raw = token
        out = bytearray()
        index = 0
        while index < len(raw):
            byte = raw[index]
            if byte == 0x5C and index + 1 < len(raw):
                nxt = raw[index + 1]
                mapping = {0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12}
                if nxt in mapping:
                    out.append(mapping[nxt])
                    index += 2
                    continue
                if 0x30 <= nxt <= 0x37:
                    digits = raw[index + 1:index + 4]
                    octal = re.match(rb"[0-7]{1,3}", digits)
                    out.append(int(octal.group(0), 8) & 0xFF)
                    index += 1 + len(octal.group(0))
                    continue
                if nxt in b"()\\":
                    out.append(nxt)
                    index += 2
                    continue
                index += 1
                continue
            out.append(byte)
            index += 1
        raw = bytes(out)
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", "replace")
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le", "replace")
    return raw.decode("latin-1", "replace")


TEXT_RE = re.compile(rb"(?P<str>\((?:[^()\\]|\\.|\([^()]*\))*\)|<[0-9A-Fa-f\s]*>)"
                     rb"\s*(?P<op>Tj|TJ|'|\")|(?P<op2>T\*|Td|TD|Tm|BT|ET|Tf)\b")


def _stream_text(stream):
    """Rebuild lines from one content stream."""
    lines, current = [], []
    last_y = None
    pending_space = False
    index = 0
    while index < len(stream):
        match = TEXT_RE.search(stream, index)
        if not match:
            break
        index = match.end()
        op = match.group("op") or match.group("op2")
        if op in (b"Td", b"TD", b"Tm", b"T*"):
            # A move in the text matrix usually starts a new line.
            tail = stream[max(0, match.start() - 60):match.start()]
            numbers = re.findall(rb"-?\d+(?:\.\d+)?", tail)[-2:]
            y = float(numbers[-1]) if numbers else None
            if current and (op in (b"T*", b"TD") or (y is not None and last_y is not None and abs(y - last_y) > 1)):
                lines.append("".join(current))
                current = []
            if y is not None:
                last_y = y
            if op in (b"Td", b"TD") and current:
                pending_space = True
            continue
        if op in (b"BT", b"ET", b"Tf"):
            continue
        token = match.group("str") or b""
        text = _decode_string(token)
        if pending_space and current:
            current.append(" ")
            pending_space = False
        if op == b"TJ":
            current.append(text)
        elif op == b"'":
            if current:
                lines.append("".join(current))
            current = [text]
        elif op == b'"':
            if current:
                lines.append("".join(current))
            current = [text]
        else:
            current.append(text)
    if current:
        lines.append("".join(current))
    return lines


def extract(path):
    """Return {"text": str, "pages": int, "text_layer": bool, "reason": str}."""
    with open(path, "rb") as handle:
        raw = handle.read()
    pages = raw.count(b"/Type /Page") + raw.count(b"/Type/Page")
    lines = []
    for stream in _content_streams(raw):
        lines.extend(_stream_text(stream))
    text = "\n".join(line for line in lines if line.strip())
    text = re.sub(r"[ \t]{2,}", " ", text)
    replacement = text.count("\ufffd") + text.count("\x00")
    latin_noise = sum(1 for ch in text if 0x80 <= ord(ch) < 0xA0)
    readable = len(re.sub(r"[^A-Za-z0-9\u4e00-\u9fff\s.,;:()%\-]", "", text))
    total = max(1, len(text.replace("\n", "")))
    text_layer = (len(text) >= 200 and (replacement + latin_noise) / float(total) < 0.05
                  and readable / float(total) > 0.55)
    reason = ""
    if not text_layer:
        if len(text) < 200:
            reason = "almost no text operator output; the PDF is probably a scan"
        else:
            reason = ("text did not decode cleanly (%.0f%% noise); the font encoding needs "
                      "/ToUnicode, which this extractor does not implement"
                      % (100.0 * (replacement + latin_noise) / total))
    return {"text": text, "pages": max(pages, 1), "text_layer": text_layer, "reason": reason}
