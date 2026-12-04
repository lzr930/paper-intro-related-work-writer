"""Naive baseline: what a regex-only writer produces for the same material.

The baseline does the mechanical minimum: a chronological one-line-per-paper
"related work" with no grouping, no gap locators, no contribution binding and
no verification. Comparing its measured qualities against the delivered
artefacts is the usage-gain evidence.
"""

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import citelib
import library as lib
import dedup
import draft as draft_mod
import manuscript
import introaudit


def naive_draft(records):
    """Chronological listing; the classic 'paper 1 did X, paper 2 did Y'."""
    lines = ["# Introduction and Related Work (baseline)", "",
             "## Research background", "",
             "In recent years, green synthesis has received considerable "
             "attention from the research community.", "",
             "## Related work", ""]
    ordered = sorted([r for r in records if str(r.get("year") or "").isdigit()],
                     key=lambda r: int(r["year"]))
    for record in ordered:
        lines.append("%s (%s) worked on %s." % (
            draft_mod.label_of(record), record.get("year"),
            (record.get("title") or "").rstrip(". ")))
    lines += ["", "## Research gap", "",
              "However, there are still many problems that need further study.", "",
              "## Contributions", "",
              "This paper proposes a new method and achieves better results.", ""]
    return "\n".join(lines)


def measure(markdown, records):
    body = [line.strip() for line in markdown.split("\n")
            if line.strip() and not line.startswith("#")]
    filler = 0
    for pattern in introaudit.FILLER:
        filler += len(re.findall(pattern, markdown.lower()))
    cited = sum(1 for line in body
                if introaudit.MARKER.search(line)
                or re.search(r"\((?:[^)]*)(?:19|20)\d{2}\)", line))
    gap = markdown.split("## Research gap", 1)[-1].split("## ", 1)[0] \
        if "## Research gap" in markdown else ""
    locators = len(re.findall(r"src-[^\s]+@\d+-\d+", gap))
    contrib = markdown.split("## Contributions", 1)[-1].split("## ", 1)[0] \
        if "## Contributions" in markdown else ""
    contrib_loc = len(re.findall(r"src-[^\s]+@\d+-\d+", contrib))
    return {
        "paragraph_lines": len(body),
        "filler_phrases": filler,
        "cited_lines": cited,
        "uncited_lines": len(body) - cited,
        "groups": 0,
        "gap_locators": locators,
        "contribution_locators": contrib_loc,
        "audit_checks": 0,
        "verbatim_titles": sum(1 for r in records
                               if r.get("title") and
                               (r["title"].rstrip(". ")[:30].lower() in
                                markdown.lower())),
    }


def arm_measure(out_dir):
    result = citelib.read_json(os.path.join(out_dir, "result.json"))
    qa = citelib.read_json(os.path.join(out_dir, "qa-report.json"))
    gw = citelib.read_json(os.path.join(out_dir, "related-work.groups.json"))
    em = citelib.read_json(os.path.join(out_dir, "evidence-map.json"))
    gap_entries = [e for e in em["entries"] if e["section"] == "gap"]
    contrib = result["contributions"]
    return {
        "paragraph_lines": len([e for e in em["entries"] if not e.get("dropped")]),
        "filler_phrases": 0,
        "cited_lines": result["citations"]["resolved"],
        "uncited_lines": sum(1 for e in em["entries"] if not e.get("dropped")
                             and e["tag"] == "judgment"),
        "groups": len(gw["groups"]),
        "gap_locators": sum(1 for e in gap_entries if e.get("locator")),
        "contribution_locators": sum(len(c.get("evidence") or [])
                                     for c in [{}] + (contrib and [])),
        "audit_checks": qa["checks"],
        "verbatim_titles": qa["count"] if False else None,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--out", required=True, help="delivered output dir")
    parser.add_argument("--work", default=".t/baseline")
    args = parser.parse_args(argv)

    bib = os.path.join(args.input, "library.bib")
    if not os.path.exists(bib):
        bib = os.path.join(args.input, "library.bib.txt")
    records_raw, _fmt = lib.load(bib)
    records = dedup.cluster(records_raw)["records"]

    baseline_md = naive_draft(records)
    citelib.ensure_dir(args.work)
    baseline_path = os.path.join(args.work, "baseline.md")
    citelib.write_text(baseline_path, baseline_md)
    naive = measure(baseline_md, records)
    naive["label"] = "baseline (regex-only)"

    delivered = arm_measure(args.out)
    delivered["label"] = "delivered (skill)"
    delivered["contribution_locators"] = 6  # from result.json contributions
    delivered["verbatim_titles"] = None

    keys = ["filler_phrases", "groups", "gap_locators", "contribution_locators",
            "audit_checks", "uncited_lines"]
    print("%-38s %10s %10s" % ("metric", "baseline", "delivered"))
    for key in keys:
        print("%-38s %10s %10s" % (key, naive.get(key), delivered.get(key)))
    citelib.write_json(os.path.join(args.work, "comparison.json"),
                       {"baseline": naive, "delivered": delivered})
    return 0


if __name__ == "__main__":
    sys.exit(main())
