"""Audit the rendered draft against the four evaluation targets.

The audit reads the RENDERED markdown -- what a reader would actually see --
plus the draft map, the grouping and the fact base, never the in-memory plan.
Every check is a pure function of those artefacts, so an independent
reviewer can rerun it without trusting the pipeline.
"""

import re

import citelib
import evidence
import manuscript

# filler openers that assert popularity instead of a specific problem
FILLER = [
    r"in recent years[,].*has (?:received|attracted) (?:considerable|increasing|growing) (?:attention|interest)",
    r"has attracted (?:considerable|wide|extensive|growing) attention",
    r"has received (?:considerable|wide|extensive|growing) attention",
    r"(?:越来越|日益)(?:受到广泛关注|重要|多)",
    r"近年来[，,].*(?:受到广泛关注|成为(?:研究)?热点)",
    r"越来越(?:多的人|多的研究)",
    r"it is (?:widely|well) known that",
    r"plays? an? important role in (?:modern|today'?s|our) (?:world|society|life)",
]

MARKER = manuscript.NUMERIC_ANY


def _lines(markdown):
    """Paragraph lines of the rendered draft, excluding headings, the
    bibliography and markdown furniture. One drafted sentence per line by
    construction, so no re-splitting is needed."""
    out = []
    for block in markdown.split("\n"):
        line = block.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("- "):
            out.append(line[2:])
            continue
        if MARKER.match(line) and re.match(r"^\[\d+\]", line):
            continue  # bibliography entry
        out.append(line)
    return out


def _plain(text):
    return manuscript.plain_text(text)


def _norm(text):
    return re.sub(r"\s+", " ", _plain(text)).strip().rstrip(".").lower()


def _has_marker(text):
    return bool(MARKER.search(text))


def _locator_resolves(locator, model):
    parsed = citelib.parse_locator(locator)
    if not parsed:
        return False
    block = next((b for b in model["blocks"] if b["block_id"] == parsed["block_id"]),
                 None)
    if not block:
        return False
    start, end = parsed["offset"]
    if start < block["offset"][0] or end > block["offset"][1]:
        return False
    return end > start and block["text"][start - block["offset"][0]:
                                        end - block["offset"][0]].strip()


def run(markdown, entries, grouping, records, model, case, bibliography_lines,
        numbers):
    checks = []

    def row(check_id, level, ok, count=0, detail=""):
        checks.append({"id": check_id, "level": level, "pass": bool(ok),
                       "count": count, "detail": detail})

    by_norm = {}
    for entry in entries:
        if entry.get("dropped"):
            continue
        by_norm[_norm(entry["sentence"])] = entry

    # ---------------------------------------------------------------- target 1 立得住
    filler_hits = []
    low = markdown.lower()
    for pattern in FILLER:
        filler_hits.extend(re.findall(pattern, low))
    row("STANDS_NO_FILLER", "error", not filler_hits, len(filler_hits),
        "; ".join(sorted(set(filler_hits))[:3]))

    body = _lines(markdown)
    line_norms = [_norm(line) for line in body]
    unbound = []
    for key, entry in by_norm.items():
        if not key:
            continue
        if not any(key in ln for ln in line_norms):
            unbound.append("(text missing) " + entry["sentence"][:55])
    # every paragraph must carry at least one marker per sourced sentence in
    # it -- citations are inserted exactly once per cited sentence, so a
    # paragraph with fewer markers than sourced sentences has lost one.
    for line, ln in zip(body, line_norms):
        matched = [e for k, e in by_norm.items() if k and k in ln]
        sourced = [e for e in matched
                   if e["tag"] == "sourced"
                   and not e.get("evidence") and not e.get("locator")]
        if sourced and len(MARKER.findall(line)) < len(sourced):
            unbound.append("(marker deficit %d<%d) %s"
                           % (len(MARKER.findall(line)), len(sourced), line[:45]))
    row("STANDS_EVERY_CLAIM_BOUND", "error", not unbound, len(unbound),
        "; ".join(unbound[:3]))

    # ---------------------------------------------------------------- target 2 分得清
    groups = grouping["groups"]
    row("GROUPED_MIN", "error", len(groups) >= 2, len(groups))
    no_dimension = [g["id"] for g in groups if not g.get("dimension")]
    row("GROUPED_DIMENSION_STATED", "error", not no_dimension, len(no_dimension),
        ",".join(no_dimension[:4]))
    seen = {}
    for group in groups:
        for rid in group["members"]:
            seen.setdefault(rid, []).append(group["id"])
    overlap = {rid: ids for rid, ids in seen.items() if len(ids) > 1}
    row("GROUPED_PARTITION", "error", not overlap, len(overlap),
        ";".join("%s:%s" % kv for kv in list(overlap.items())[:3]))

    weak = [e for e in entries if not e.get("dropped")
            and e.get("support_score") is not None
            and e["support_score"] < 0.5]
    row("PARAPHRASE_SUPPORT", "error",
        all(e["support_score"] >= 0.35 for e in entries
            if e.get("support_score") is not None),
        len(weak), "n=%d below 0.5" % len(weak))

    # ---------------------------------------------------------------- target 3 说得实
    gap_section = markdown.split("## Research gap", 1)[-1].split("## ", 1)[0] \
        if "## Research gap" in markdown else ""
    gap_quotes = re.findall(r'"([^"]+)"\s+(src-[^.\s]+)', gap_section)
    row("GAP_MIN_QUOTES", "error", len(gap_quotes) >= 2, len(gap_quotes))
    bad_locators = [loc for _quote, loc in gap_quotes
                    if not _locator_resolves(loc, model)]
    row("GAP_LOCATORS_RESOLVE", "error", not bad_locators, len(bad_locators),
        ",".join(bad_locators[:3]))
    cueless = []
    for quote, _loc in gap_quotes:
        plain = _plain(quote).lower()
        if not any(p.search(plain) for p, _l in evidence.COMPILED):
            cueless.append(quote[:50])
    row("GAP_FROM_LIMITATIONS", "error", not cueless, len(cueless),
        "; ".join(cueless[:2]))

    # ---------------------------------------------------------------- target 4 对得上
    contributions = case.get("contributions") or []
    bad_contrib = []
    for item in contributions:
        locs = item.get("evidence") or []
        if not locs:
            bad_contrib.append(item.get("text", "")[:40] + ": no locator")
        for loc in locs:
            if not _locator_resolves(loc, model):
                bad_contrib.append("%s -> %s" % (item.get("text", "")[:30], loc))
    row("CONTRIBUTION_LOCATORS_RESOLVE", "error", not bad_contrib,
        len(bad_contrib), "; ".join(bad_contrib[:3]))
    row("CONTRIBUTION_PRESENT", "error", bool(contributions), len(contributions))

    record_ids = {r["id"] for r in records}
    cited_ids = {e["cites"][0] for e in entries
                 if not e.get("dropped") and e.get("cites")}
    fabricated = sorted(cited_ids - record_ids)
    row("NO_FABRICATED_RECORDS", "error", not fabricated, len(fabricated),
        ",".join(fabricated[:4]))

    unresolved_markers = len(re.findall(r"\[\?\]", markdown))
    row("MARKER_RESOLVES", "error", unresolved_markers == 0, unresolved_markers)

    nums = sorted(numbers.values())
    row("NUMBERING_CONTIGUOUS", "error",
        nums == list(range(1, len(nums) + 1)), len(nums))
    list_nums = []
    for line in bibliography_lines:
        m = re.match(r"^\[(\d+)\]", line.strip())
        if m:
            list_nums.append(int(m.group(1)))
    row("LIST_MATCHES_MARKERS", "error",
        list_nums and list_nums == list(range(1, len(list_nums) + 1))
        and len(list_nums) == len(nums), len(list_nums))

    # ---------------------------------------------------------------- coverage & hygiene
    covered_groups = {e.get("group") for e in entries
                      if not e.get("dropped") and e.get("group")}
    empty_groups = [g["id"] for g in groups if g["id"] not in covered_groups]
    row("GROUP_HAS_SENTENCES", "error", not empty_groups, len(empty_groups),
        ",".join(empty_groups[:4]))

    uncited = [r["id"] for r in records if r["id"] not in cited_ids]
    row("UNCITED_RECORD", "warning", True, len(uncited),
        "declared: %d records not cited in the draft" % len(uncited))

    row("PARAPHRASE_WEAK", "warning", True, len(weak),
        "declared: %d paraphrases score below 0.5" % len(weak))

    row("UNGROUPED_RECORD", "warning", True, len(grouping["ungrouped"]),
        "declared: %s" % ",".join(grouping["ungrouped"][:5]))

    if len(records) < 3:
        row("LIBRARY_SMALL", "warning", True, len(records),
            "library too small for grouping statistics")

    short_sections = []
    section_of = {"Research background": "background", "Related work": "related_work",
                  "Research gap": "gap", "Contributions": "contributions"}
    for heading, section in section_of.items():
        marker = "## " + heading
        if marker not in markdown:
            short_sections.append(heading + ": missing")
            continue
        n = len([e for e in entries if not e.get("dropped")
                 and e["section"] == section])
        if n < 2:
            short_sections.append("%s: %d sentences" % (heading, n))
    row("SECTION_MIN_SENTENCES", "warning", not short_sections,
        len(short_sections), "; ".join(short_sections[:3]))

    return checks
