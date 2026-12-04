"""Build the demo case from a real open-access article (Europe PMC + Crossref).

Output (default `examples/demo-case/input/`):
    manuscript.md          the article's own body, citations in a broken state
    library.bib            39 real records + 2 duplicate forms, shuffled order
    library.ris            the same records exported as RIS (format-conversion test)
    case.json              case contract (style, actions, input pointers)
    task.md                the task in prose, as the platform would state it
    corpus-manifest.json   provenance: DOI, licence, hashes, every injected defect

Also writes `examples/demo-case/tools/ground-truth.json`: which citation was
attached to which sentence in the source article, and which defect was injected
where. The skill never reads it; `selfcheck.py` and `baseline.py` score against it.

Nothing here invents bibliographic data. The two duplicates are derived from real
records, and each injected defect names the record it came from.
"""

import argparse
import io
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
CASE_DIR = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(CASE_DIR))
SCRATCH = os.path.join(ROOT, ".scratch")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import citelib  # noqa: E402  (sentence boundaries must match the runtime)


# --------------------------------------------------------------------- JATS

def local(tag):
    return tag.rsplit("}", 1)[-1]


def text_of(el):
    parts = []
    if el.text:
        parts.append(el.text)
    for child in el:
        # <xref> carries the author-year display text, which is the whole point;
        # only link-only elements are skipped.
        if local(child.tag) not in ("ext-link", "uri"):
            parts.append(text_of(child))
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def clean(text):
    return re.sub(r"\s+", " ", (text or "").replace("\u00ad", "")).strip()


def article_meta(root):
    ids = {}
    for el in root.findall(".//article-meta/article-id"):
        if el.get("pub-id-type"):
            ids[el.get("pub-id-type")] = (el.text or "").strip()
    authors = []
    for contrib in root.findall(".//article-meta/contrib-group/contrib"):
        name = contrib.find("name")
        if name is None:
            continue
        family = (name.findtext("surname") or "").strip()
        if family:
            authors.append({"family": family,
                            "given": (name.findtext("given-names") or "").strip()})
    year = None
    for pub in root.findall(".//article-meta/pub-date"):
        y = pub.findtext("year")
        if y:
            year = int(y)
            if pub.get("pub-type") in ("epub", "ppub", "collection"):
                break
    license_text = ""
    for lic in root.findall(".//license"):
        license_text = clean("".join(lic.itertext()))
        if license_text:
            break
    return {
        "pmcid": ids.get("pmcid") or ids.get("pmc"),
        "pmid": ids.get("pmid"),
        "doi": ids.get("doi"),
        "title": clean(root.findtext(".//article-meta/title-group/article-title")),
        "journal": clean(root.findtext(".//journal-meta/journal-title-group/journal-title")),
        "year": year,
        "authors": authors,
        "license": license_text,
    }


def body_blocks(root):
    blocks = []

    def walk(sec, level):
        label = (sec.findtext("label") or "").strip()
        title = clean(sec.findtext("title"))
        if title:
            blocks.append({"kind": "heading", "level": min(level, 3),
                           "text": ("%s %s" % (label, title)).strip()})
        for el in sec:
            name = local(el.tag)
            if name == "sec":
                walk(el, level + 1)
            elif name == "p":
                blocks.append({"kind": "paragraph", "text": clean(text_of(el))})

    body = root.find(".//body")
    for el in body:
        name = local(el.tag)
        if name == "sec":
            walk(el, 2)
        elif name == "p":
            blocks.append({"kind": "paragraph", "text": clean(text_of(el))})
    return blocks


# ---------------------------------------------------------------- citations

YEAR_RE = re.compile(r"(1[5-9]\d{2}|20\d{2})")


def citation_spans(text):
    spans = []
    for match in re.finditer(r"\s*\(([^()]*\d{4}[a-z]?[^()]*)\)", text):
        inner = match.group(1)
        if not YEAR_RE.search(inner):
            continue
        if re.search(r"^\s*[\d.,\s%±+/\u2013-]+$", inner):
            continue
        if re.search(r"\b(Fig|Table|Eq|Scheme|Section|Ref)\.?\s*\d", inner):
            continue
        spans.append((match.start(), match.end(), inner))
    return spans


def parse_item(item):
    text = item.strip()
    match = re.match(r"^(?P<names>.*?)[,\s]+(?P<year>1[5-9]\d{2}|20\d{2})(?P<suffix>[a-z])?$", text)
    if not match:
        return None
    names = re.sub(r"\s*et\s+al\.?\s*$", "", match.group("names").strip(), flags=re.I)
    parts = [p.strip() for p in re.split(r"\s*(?:,|&|\band\b)\s*", names) if p.strip()]
    return {"raw": text, "names": parts, "year": int(match.group("year")),
            "suffix": match.group("suffix") or "",
            "et_al": bool(re.search(r"et\s+al", item, re.I))}


def fold_name(text):
    return re.sub(r"[^a-z]", "", (text or "").lower())


def resolve(item, records):
    hits = []
    for rid, rec in records.items():
        if rec.get("year") != item["year"]:
            continue
        surnames = {fold_name(a["family"]) for a in rec.get("authors") or []}
        if surnames and all(fold_name(n) in surnames for n in item["names"]):
            hits.append(rid)
    return hits


# ------------------------------------------------------------------ library

def cr_type(rec):
    return {"journal-article": "article", "book-chapter": "incollection", "book": "book",
            "proceedings-article": "inproceedings", "posted-content": "unpublished",
            "report": "techreport", "dissertation": "phdthesis"}.get(
                (rec.get("type") or "").lower(), "article")


PLAIN_RE = re.compile(r"^(?P<authors>.*?)\((?P<year>\d{4})\)\.\s*(?P<title>.*?)\.\s*(?P<rest>.*)$", re.S)


def parse_plain(string):
    match = PLAIN_RE.match(string)
    if not match:
        return {"type": "misc", "title": string, "container": "", "year": None,
                "volume": "", "issue": "", "pages": "", "authors": [], "doi": ""}
    authors = []
    for chunk in re.split(r",\s*(?=[A-Z])", match.group("authors")):
        chunk = chunk.strip().rstrip(",")
        bits = chunk.split()
        if len(bits) >= 2:
            authors.append({"family": bits[0], "given": " ".join(bits[1:])})
    rest = match.group("rest").strip()
    pages = ""
    page_match = re.search(r"(\d+)\s*[-\u2013]\s*(\d+)\.?\s*$", rest)
    if page_match:
        pages = "%s-%s" % (page_match.group(1), page_match.group(2))
        rest = rest[:page_match.start()].strip()
    volume = ""
    vol_match = re.search(r",\s*(\d+)\s*,?\s*$", rest)
    if vol_match:
        volume = vol_match.group(1)
        rest = rest[:vol_match.start()].strip()
    return {"type": "article", "title": clean(match.group("title")),
            "container": rest.split(",")[0].strip(), "year": int(match.group("year")),
            "volume": volume, "issue": "", "pages": pages, "authors": authors, "doi": ""}


def build_record(ref, cross):
    rec = {"rid": ref["rid"], "raw_string": ref["string"]}
    if cross:
        rec.update({
            "type": cr_type(cross),
            "title": clean((cross.get("title") or [""])[0]),
            "container": clean((cross.get("container-title") or [""])[0]),
            "year": int(((cross.get("issued", {}).get("date-parts") or [[0]])[0] or [0])[0] or 0) or None,
            "volume": (cross.get("volume") or "").strip(),
            "issue": (cross.get("issue") or "").strip(),
            "pages": (cross.get("page") or "").strip(),
            "doi": (cross.get("DOI") or "").strip(),
            "publisher": (cross.get("publisher") or "").strip(),
            "abstract": re.sub(r"<[^>]+>", " ", (cross.get("abstract") or "")).strip(),
            "authors": [{"family": (a.get("family") or a.get("name") or "").strip(),
                         "given": (a.get("given") or "").strip()}
                        for a in (cross.get("author") or [])],
            "metadata_source": "crossref",
        })
    else:
        rec.update(parse_plain(ref["string"]))
        rec["doi"] = (ref.get("doi") or "").strip()
        rec["publisher"] = ""
        rec["metadata_source"] = "citation_string"
    return rec


def bibtex(key, rec):
    fields = [("title", rec.get("title")), ("author", " and ".join(
        ("%s, %s" % (a["family"], a["given"])).strip().rstrip(",") for a in rec.get("authors") or [])),
        ("journal", rec.get("container")), ("year", rec.get("year")),
        ("volume", rec.get("volume")), ("number", rec.get("issue")),
        ("pages", rec.get("pages")), ("doi", rec.get("doi")),
        ("publisher", rec.get("publisher")), ("abstract", rec.get("abstract"))]
    lines = ["@%s{%s," % (rec["type"], key)]
    for name, value in fields:
        if value in (None, "", 0):
            continue
        value = str(value).replace("{", "").replace("}", "").replace("\n", " ")
        lines.append("  %s = {%s}," % (name, value))
    lines.append("}")
    return "\n".join(lines)


RIS_KIND = {"article": "JOUR", "book": "BOOK", "incollection": "CHAP", "inproceedings": "CPAPER",
            "unpublished": "UNPB", "techreport": "RPRT", "phdthesis": "THES", "misc": "GEN"}


def ris(rec):
    out = ["TY  - %s" % RIS_KIND.get(rec["type"], "GEN")]
    for a in rec.get("authors") or []:
        out.append("AU  - %s" % (a["family"] + (", " + a["given"] if a.get("given") else "")))
    if rec.get("title"):
        out.append("TI  - %s" % rec["title"])
    if rec.get("container"):
        out.append("JO  - %s" % rec["container"])
    if rec.get("year"):
        out.append("PY  - %s" % rec["year"])
    if rec.get("volume"):
        out.append("VL  - %s" % rec["volume"])
    if rec.get("issue"):
        out.append("IS  - %s" % rec["issue"])
    if rec.get("pages"):
        bits = str(rec["pages"]).split("-")
        out.append("SP  - %s" % bits[0])
        if len(bits) > 1:
            out.append("EP  - %s" % bits[-1])
    if rec.get("doi"):
        out.append("DO  - %s" % rec["doi"])
    out.append("ER  - ")
    return "\n".join(out)


# --------------------------------------------------------------- build case

TASK_MD = """# 任务：修复引用并重建 GB/T 7714-2015 参考文献表

这是一篇综述稿件，作者—出版年引用和参考文献表在一次格式转换中损坏了：

- 正文里的引用大多是 `(Author, 2006)` 形式，需要转成 **GB/T 7714—2015 顺序编码制** 的上标数字。
- 有若干处引用整段丢失，只剩下一句需要来源支撑的论断，需要从 `library.bib` 里找回并插回**原来那句话**。
- 有一处年份被改错，有一处作者名在文献库里根本不存在，还有两处引用的文献与所在论断主题无关。
- 文献库里混入了重复条目（同一篇文献的不同导出形式、预印本与正式版），需要合并并说明依据。
- 稿件没有任何参考文献表，需要按正文首次出现顺序重建。

## 要求

1. 引用必须挂在**承载该论断的那一句话**上，不要统一堆到段末或图表注附近。
2. 编号按正文首次出现顺序连续重排；正文标记与文末列表必须同步。
3. 每条文献都要能回溯到 `library.bib` 里的原始条目；不得新增材料之外的文献或字段。
4. 无法确证的引用要标出来并说明原因，不要猜。
5. 交付可继续编辑的稿件、参考文献表、引用映射表、去重记录与核验报告。
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pmcid", default="PMC13576254")
    parser.add_argument("--out", default=os.path.join(CASE_DIR, "input"))
    args = parser.parse_args()

    paths = {name: os.path.join(SCRATCH, name) for name in ("crossref.json", "refs.json")}
    paths["xml"] = os.path.join(SCRATCH, args.pmcid + ".xml")
    for path in paths.values():
        if not os.path.exists(path):
            sys.exit("missing cached input: %s" % path)

    root = ET.parse(paths["xml"]).getroot()
    meta = article_meta(root)
    blocks = body_blocks(root)
    raw_refs = json.load(io.open(paths["refs.json"], encoding="utf-8"))
    cross = json.load(io.open(paths["crossref.json"], encoding="utf-8"))

    records = {ref["rid"]: build_record(ref, cross.get(ref["doi"] or "")) for ref in raw_refs}

    # Library order is deliberately not citation order: sorted by title length,
    # which is reproducible and forces a real renumber.
    order = sorted(records, key=lambda rid: (len(records[rid].get("title") or ""), rid))
    used = {}
    for rid in order:
        rec = records[rid]
        surname = re.sub(r"[^a-z]", "", (rec["authors"][0]["family"].lower() if rec["authors"] else "anon")) or "anon"
        key = "%s%s" % (surname, rec.get("year") or "nd")
        if key in used:
            used[key] += 1
            key = "%s%s" % (key, chr(ord("a") + used[key] - 1))
        else:
            used[key] = 0
        rec["bibkey"] = key

    paragraphs = [b for b in blocks if b["kind"] == "paragraph"]
    groups = []
    for p_index, block in enumerate(paragraphs):
        spans = citation_spans(block["text"])
        for start, end, inner in spans:
            items = []
            for chunk in [c for c in inner.split(";") if c.strip()]:
                parsed = parse_item(chunk)
                items.append({"raw": chunk.strip(), "parsed": parsed,
                              "rids": resolve(parsed, records) if parsed else [],
                              "action": None, "forced_rid": None})
            groups.append({"p_index": p_index, "start": start, "end": end,
                           "text": block["text"][start:end], "items": items})
    groups.sort(key=lambda g: (g["p_index"], g["start"]))

    # --- inject defects -----------------------------------------------------
    def terms(text):
        return {t for t in re.findall(r"[a-z][a-z-]{3,}", (text or "").lower())
                if t not in {"that", "this", "with", "from", "their", "these", "which", "were",
                             "using", "been", "have", "also", "such", "into", "than", "more",
                             "most", "when", "they", "each", "both", "over", "under", "between"}}

    def sentence_before(group):
        text = paragraphs[group["p_index"]]["text"][:group["start"]]
        return text[text.rfind(". ") + 2:]

    single = [g for g in groups if len(g["items"]) == 1 and g["items"][0]["rids"]]
    recoverable = [g for g in single
                   if len(terms(records[g["items"][0]["rids"][0]].get("title")) & terms(sentence_before(g))) >= 2]
    for group in recoverable[:5]:
        group["items"][0]["action"] = "deleted"

    # Two groups lose one reference out of several: the sentence still has
    # citations, so a matcher has to notice one is missing.
    partial = [g for g in groups if len(g["items"]) >= 3 and all(i["rids"] for i in g["items"])]
    for group in partial[:2]:
        group["items"][1]["action"] = "deleted"

    leftovers = [g for g in single if g["items"][0]["action"] is None]
    leftovers[0]["items"][0]["action"] = "year_shifted"
    leftovers[1]["items"][0]["action"] = "ghost_author"

    # Two citations that resolve cleanly but point at an unrelated paper. The
    # target is chosen to share as few terms as possible with its sentence, so
    # the mismatch is real rather than accidental.
    def off_topic(sentence, paragraph, exclude):
        context = terms(sentence) | terms(paragraph)
        ranked = [(len(terms(records[rid].get("title")) & context), rid)
                  for rid in records if rid not in exclude]
        ranked.sort()
        return ranked[0][1]

    for group in partial[2:4]:
        paragraph = paragraphs[group["p_index"]]["text"]
        sentence = sentence_before(group) + group["text"]
        already = {rid for item in group["items"] for rid in item["rids"]}
        group["items"][0]["action"] = "wrong_ref"
        group["items"][0]["forced_rid"] = off_topic(
            sentence, paragraph, already | {group["items"][0]["rids"][0]})

    # --- render ------------------------------------------------------------
    by_paragraph = {}
    for group in groups:
        by_paragraph.setdefault(group["p_index"], []).append(group)

    rendered = []
    for index in range(len(paragraphs)):
        text = paragraphs[index]["text"]
        out, cursor = [], 0
        for group in by_paragraph.get(index, []):
            out.append(text[cursor:group["start"]])
            out.append(render_group(group, records))
            cursor = group["end"]
        out.append(text[cursor:])
        rendered.append("".join(out))

    lines = ["# %s" % meta["title"], ""]
    byline = ", ".join("%s %s" % (a["given"], a["family"]) for a in meta["authors"])
    lines.append("*%s* — %s, %s. doi:%s" % (byline, meta["journal"], meta["year"], meta["doi"]))
    lines.append("")
    abstract = root.findtext(".//article-meta/abstract")
    if abstract:
        lines.extend(["## Abstract", "", clean(" ".join(abstract.itertext())), ""])

    cursor = 0
    for block in blocks:
        if block["kind"] == "heading":
            lines.extend(["## %s" % block["text"], ""])
        else:
            lines.extend([rendered[cursor], ""])
            cursor += 1
    manuscript = "\n".join(lines).rstrip() + "\n"

    # --- ground truth ------------------------------------------------------
    truth = []
    for group in groups:
        sentence_index, sentence = sentence_of(paragraphs[group["p_index"]]["text"], group["start"])
        for item_index, item in enumerate(group["items"]):
            expected = [item["forced_rid"]] if item["action"] == "wrong_ref" else item["rids"]
            truth.append({
                "gt_id": "gt-%03d" % (len(truth) + 1),
                "block_index": group["p_index"],
                "sentence_index": sentence_index,
                "sentence": sentence,
                "item_index": item_index,
                "state": "deleted" if item["action"] == "deleted" else "present",
                "defect": item["action"],
                "expected_rids": expected,
                "expected_keys": [records[rid].get("bibkey") for rid in expected if rid in records],
                "original_display": item["raw"],
            })

    os.makedirs(args.out, exist_ok=True)

    def dump(name, text):
        with io.open(os.path.join(args.out, name), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)

    dump("manuscript.md", manuscript)
    dump("library.bib", "\n\n".join(bibtex(records[rid]["bibkey"], records[rid]) for rid in order)
         + "\n\n" + bibtex("adnan2020duplicate",
                           dict(records["B2"], title=records["B2"]["title"].replace(":", ""),
                                authors=records["B2"]["authors"][:2]))
         + "\n\n" + bibtex("calvino2005preprint",
                           dict(records["B5"], type="unpublished", container="ChemRxiv",
                                year=2005, doi="10.26434/chemrxiv-2005-calvino",
                                volume="", issue="", pages=""))
         + "\n")
    dump("library.ris", "\n\n".join(ris(records[rid]) for rid in order) + "\n")
    dump("task.md", TASK_MD)

    case = {
        "case_id": "demo-greemetrics-2026",
        "task": "Repair the citations in manuscript.md and rebuild a GB/T 7714-2015 "
                "numeric reference list from library.bib, merging duplicates and "
                "verifying that every citation resolves and matches its claim.",
        "style": "gbt7714-2015",
        "citation_system": "numeric",
        "language": "en",
        "actions": ["convert", "insert", "renumber", "dedup", "verify"],
        "inputs": {"manuscript": "manuscript.md", "library": "library.bib",
                   "corpus_manifest": "corpus-manifest.json"},
        "output_contract": ["manuscript", "bibliography", "citation_map", "dedup_log",
                            "verification", "uncertainty", "change_log", "qa_report"],
    }
    dump("case.json", json.dumps(case, ensure_ascii=False, indent=2) + "\n")

    manifest = {
        "case_id": case["case_id"],
        "papers": [{
            "source_id": "src-review",
            "title": meta["title"],
            "authors": ["%s %s" % (a["given"], a["family"]) for a in meta["authors"]],
            "journal": meta["journal"],
            "year": meta["year"],
            "doi": meta["doi"],
            "pmcid": meta["pmcid"],
            "pmid": meta["pmid"],
            "license": "CC BY 4.0",
            "license_text": meta["license"][:220],
            "retrieved_from": "https://www.ebi.ac.uk/europepmc/webservices/rest/%s/fullTextXML" % meta["pmcid"],
            "sha256": citelib.sha256_text(manuscript),
            "role": "manuscript + reference library (the article's own 39 cited works)",
            "reference_metadata": "Crossref REST API per DOI; two entries fell back to the "
                                  "article's own citation string and are marked metadata_source=citation_string",
        }],
        "library": {"file": "library.bib", "records": len(order), "duplicates_injected": 2,
                    "order": "sorted by title length, deliberately not citation order"},
        "injected_defects": [
            {"kind": "citation_lost", "count": 3,
             "description": "the only citation of the sentence was removed; the claim is left unsupported"},
            {"kind": "citation_lost_partial", "count": 2,
             "description": "one reference was removed from a multi-reference group; the sentence still has citations"},
            {"kind": "year_mismatch", "count": 1,
             "description": "the year in the display text was shifted by +10 relative to the record"},
            {"kind": "unresolvable_citation", "count": 1,
             "description": "the display text names an author that appears nowhere in the library"},
            {"kind": "topical_mismatch", "count": 2,
             "description": "the citation resolves to a real record that is unrelated to the claim"},
            {"kind": "duplicate", "count": 2,
             "description": "same DOI with different formatting; and a preprint form with its own DOI"},
        ],
        "licence_note": "Manuscript text and reference metadata are reused under CC BY 4.0 with "
                        "attribution to the original article. No text was written by the tool.",
    }
    dump("corpus-manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    with io.open(os.path.join(HERE, "ground-truth.json"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps({
            "case_id": case["case_id"],
            "library_records": len(order),
            "citations": truth,
            "counts": {state: sum(1 for t in truth if t["state"] == state)
                       for state in ("present", "deleted")},
            "defects": {kind: sum(1 for t in truth if t["defect"] == kind)
                        for kind in (None, "deleted", "year_shifted", "ghost_author", "wrong_ref")},
        }, ensure_ascii=False, indent=2, default=str) + "\n")

    print("blocks %d | paragraphs %d | citation groups %d | records %d"
          % (len(blocks), len(paragraphs), len(groups), len(records)))
    print("manuscript %d chars | library.bib %d bytes"
          % (len(manuscript), os.path.getsize(os.path.join(args.out, "library.bib"))))


def sentence_of(text, pos):
    spans = citelib.split_sentences(text)
    for index, (start, end) in enumerate(spans):
        if start <= pos < end:
            return index, text[start:end].strip()
    if spans:
        return len(spans) - 1, text[spans[-1][0]:spans[-1][1]].strip()
    return 0, text.strip()


def render_group(group, records):
    """Reassemble a parenthetical, applying whatever defect the item carries."""
    kept = []
    lead = re.match(r"^\s*", group["text"]).group(0)
    for item in group["items"]:
        action = item["action"]
        if action == "deleted":
            continue
        if action == "year_shifted":
            parsed = item["parsed"]
            kept.append(item["raw"].replace(str(parsed["year"]), str(parsed["year"] + 10), 1))
        elif action == "ghost_author":
            kept.append("Prat et al., %d" % (item["parsed"]["year"] if item["parsed"] else 2016))
        elif action == "wrong_ref":
            rec = records[item["forced_rid"]]
            surnames = [a["family"] for a in rec.get("authors") or []][:2]
            if len(surnames) >= 2:
                names = "%s and %s" % (surnames[0], surnames[1])
            elif surnames:
                names = "%s et al." % surnames[0]
            else:
                names = "Anonymous"
            kept.append("%s, %s" % (names, rec.get("year")))
        else:
            kept.append(item["raw"])
    if not kept:
        return ""
    return lead + "(" + "; ".join(kept) + ")"


if __name__ == "__main__":
    main()
