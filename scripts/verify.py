"""Check citations against the record they point at — and say what cannot be checked.

Four questions, in descending order of how much the metadata can actually answer:

  does it resolve?     author-year text vs the record's author and year. Sharp:
                       a mistyped year or a name that is not in the library is a
                       real, provable error.
  is the metadata ok?  DOI shape, required fields, page range, duplicate DOIs
                       under different titles.
  does it support the claim?
                       lexical overlap between the claim and the record's title
                       (and abstract, when the library carries one). This is weak
                       evidence and is labelled as such: primary-literature titles
                       rarely echo the sentence that cites them, so `no_lexical_
                       support` is recorded as `undetermined`, never as an error.
  what is missing?     anything that would need full text, a resolver call or a
                       human: reported with a reason code instead of a guess.

The output separates `status` (integrity of the citation) from `support` (topical
relation), because conflating them is how a checker ends up flagging 40 sound
citations to catch one bad one.
"""

import re

import citelib
import match as match_mod

VERDICTS = ("supported", "weak", "undetermined")


def title_terms(record):
    return set(citelib.content_tokens(record.get("title")))


def abstract_terms(record):
    return set(citelib.content_tokens(record.get("abstract")))


def _coverage(text, terms, index):
    idf = index["idf"]
    default = index["default_idf"]
    if not terms:
        return 0.0, []
    present = set(citelib.content_tokens(text))
    matched = sorted(terms & present, key=lambda term: (-idf.get(term, default), term))
    weight = sum(idf.get(term, default) for term in terms)
    hit = sum(idf.get(term, default) for term in matched)
    return (round(hit / weight, 3) if weight else 0.0), matched


def coverage_score(text, record, index):
    """Best of title coverage and abstract coverage.

    Kept separate on purpose: an abstract is ten times longer than a title, so
    pooling the two sets would dilute the title signal into nothing.
    """
    title_score, title_matched = _coverage(text, title_terms(record), index)
    abstract_score, abstract_matched = _coverage(text, abstract_terms(record), index)
    if abstract_score > title_score:
        return abstract_score, abstract_matched
    return title_score, title_matched


def check_metadata(record):
    issues = []
    if record.get("doi"):
        if not citelib.is_doi(record["doi"]):
            issues.append({"code": "doi_malformed", "detail": record["doi"]})
    if record.get("pages"):
        pages = str(record["pages"])
        match = re.match(r"^(\d+)\s*-\s*(\d+)$", pages)
        if match and int(match.group(2)) < int(match.group(1)):
            issues.append({"code": "page_range_inverted", "detail": pages})
    year = record.get("year")
    if year and not (1400 < int(year) < 2100):
        issues.append({"code": "year_out_of_range", "detail": year})
    return issues


def run(model, plan, records, index):
    """Per-citation verdicts plus a summary the audit can check."""
    citations = _rebuild(model, plan, records, index)
    _group_outliers(citations)
    summary = {"citations": len(citations),
               "group_outliers": sum(1 for c in citations if c.get("group_outlier")),
               "ok": sum(1 for c in citations if c["status"] == "ok"),
               "needs_review": sum(1 for c in citations if c["status"] == "needs_review"),
               "unresolved": sum(1 for c in citations if c["status"] == "unresolved"),
               "supported": sum(1 for c in citations if c["support"] == "supported"),
               "weak": sum(1 for c in citations if c["support"] == "weak"),
               "undetermined": sum(1 for c in citations if c["support"] == "undetermined")}
    unresolved = [c for c in citations if c["status"] in ("needs_review", "unresolved")]
    return {"citations": citations, "summary": summary, "flagged": unresolved,
            "reasons": reason_counts(citations)}


def _rebuild(model, plan, records, index):
    """One entry per (slot, item), with record-level checks applied."""
    by_id = {record["id"]: record for record in records}
    blocks = {block["block_id"]: block for block in model["blocks"]}
    sentences = {}
    for block in model["blocks"]:
        for sentence in block["sentences"]:
            sentences[sentence["sid"]] = sentence
    out = []
    for slot in plan["slots"]:
        block = blocks.get(slot["block_id"], {})
        sentence = sentences.get(slot["sid"], {})
        for item in slot["items"]:
            entry = {
                "slot_id": slot["slot_id"], "sid": slot["sid"],
                "block_id": slot["block_id"], "block_kind": block.get("kind"),
                "section": block.get("section"), "display": item.get("text"),
                "record_id": item.get("record_id"), "mode": slot["kind"],
                "status": "ok", "support": "undetermined", "reasons": [],
                "evidence": {"claim": sentence.get("text", ""),
                             "locator": citelib.make_locator(model["source_id"], slot["block_id"],
                                                             sentence["offset"]) if sentence else None},
            }
            record = by_id.get(item.get("record_id"))
            if record is None:
                entry["status"] = "needs_review" if item["status"] == "ambiguous" else "unresolved"
                entry["reasons"].append({
                    "code": "ambiguous_citation" if item["status"] == "ambiguous" else "unresolved_citation",
                    "detail": item.get("reason") or "no record could be matched"})
                out.append(entry)
                continue
            entry["record"] = {"title": record.get("title"), "year": record.get("year"),
                               "doi": record.get("doi"),
                               "authors": [a["family"] for a in record.get("authors") or []][:6],
                               "metadata_source": record.get("metadata_source") or "library"}
            if item.get("year_tolerance"):
                entry["reasons"].append({"code": "year_off_by_one",
                                         "detail": "text cites %s, record is dated %s"
                                                   % (item.get("cited_year"), item["year_tolerance"])})
            for issue in check_metadata(record):
                entry["reasons"].append(issue)
                entry["status"] = "needs_review"
            if record.get("missing"):
                entry["reasons"].append({"code": "missing_fields",
                                         "detail": ", ".join(record["missing"])})
            sentence_score, matched_s = coverage_score(sentence.get("text", ""), record, index)
            block_score, matched_b = coverage_score(block.get("text", ""), record, index)
            entry["support_score"] = sentence_score
            entry["support_scope"] = "abstract" if record.get("abstract") else "title"
            if sentence_score >= 0.5:
                entry["support"] = "supported"
                entry["evidence"]["matched_terms"] = matched_s
            elif sentence_score >= 0.2 or block_score >= 0.45:
                entry["support"] = "weak"
                entry["evidence"]["matched_terms"] = matched_s or matched_b
            else:
                entry["support"] = "undetermined"
                entry["reasons"].append({
                    "code": "no_lexical_support",
                    "detail": "no title term of the record appears in the claim or its paragraph; "
                              "with %s-level metadata this cannot be adjudicated" % entry["support_scope"]})
            out.append(entry)
    return out


def _group_outliers(citations):
    """A citation with no lexical support inside a group that has plenty.

    When four references support one sentence and three of them echo its wording,
    the fourth is either a general reference or the wrong paper. That is a
    question for a human, so it is a warning, never an error. Measured on the demo
    corpus: it caught both injected mismatches and also flagged two legitimate
    citations whose titles simply share nothing with the sentence.
    """
    by_slot = {}
    for citation in citations:
        by_slot.setdefault(citation["slot_id"], []).append(citation)
    for items in by_slot.values():
        resolved = [c for c in items if c.get("record_id")]
        if len(resolved) < 2:
            continue
        top = max(c.get("support_score", 0) for c in resolved)
        if top < 0.3:
            continue
        for citation in resolved:
            if citation.get("support_score", 0) == 0:
                citation["group_outlier"] = True
                citation["reasons"].append({
                    "code": "no_support_in_group",
                    "detail": "no term of this record appears in the claim, while another "
                              "citation of the same sentence matches %.2f of its terms" % top})


def reason_counts(citations):
    counts = {}
    for citation in citations:
        for reason in citation["reasons"]:
            counts[reason["code"]] = counts.get(reason["code"], 0) + 1
    return counts


def citation_for_record(citations, record_id):
    return [c for c in citations if c["record_id"] == record_id]
