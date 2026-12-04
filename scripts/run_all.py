"""Entry point: draft introduction + related work from a fact base and a library.

Steps: intake -> dedup -> group -> draft -> bind -> render -> audit -> assemble.
Exit codes: 0 ok, 1 audit errors, 2 input missing, 3 unreadable input.
"""

import argparse
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import citelib
import library as lib
import manuscript
import dedup
import groups as grouping_mod
import draft as draft_mod
import cite
import render
import introaudit

STEPS = ["intake", "dedup", "group", "draft", "bind", "render", "audit", "assemble"]

REQUIRED_RESULT_KEYS = [
    "case_id", "status", "built_at", "style",
    "manuscript", "citations", "bibliography", "grouping",
    "contributions", "verification", "uncertainty", "changes",
    "qa", "actions", "pipeline", "outputs", "sources",
]


def discover(input_dir):
    """Find the fact base, library and case config by name, with fallbacks."""
    found = {}
    names = os.listdir(input_dir)
    for name in names:
        low = name.lower()
        if low == "case.json" and "case" not in found:
            found["case"] = os.path.join(input_dir, name)
        elif low == "task.md" and "task" not in found:
            found["task"] = os.path.join(input_dir, name)
        elif "manuscript" in low and name.endswith(".md") and "manuscript" not in found:
            found["manuscript"] = os.path.join(input_dir, name)
        elif low.startswith("library") and low.endswith(".bib") and "library" not in found:
            found["library"] = os.path.join(input_dir, name)
        elif low.startswith("library") and low.endswith(".ris") and "library" not in found:
            found.setdefault("library", os.path.join(input_dir, name))
        elif low.startswith("library") and low.endswith(".bib.txt") and "library" not in found:
            found["library"] = os.path.join(input_dir, name)
        elif low.startswith("library") and low.endswith(".ris.txt") and "library" not in found:
            found.setdefault("library", os.path.join(input_dir, name))
    missing = [key for key in ("case", "manuscript", "library") if key not in found]
    return found, missing


def normalise_style(case):
    style_id = (case.get("style") or "gbt7714-2015").strip().lower()
    aliases = {"gbt7714": "gbt7714-2015", "gb/t 7714": "gbt7714-2015",
               "gbt 7714-2015": "gbt7714-2015", "apa": "apa-7",
               "apa7": "apa-7", "vancouver": "vancouver"}
    return aliases.get(style_id, style_id)


def write_outputs(out_dir, artefacts):
    citelib.ensure_dir(out_dir)
    written = []
    for name, content, binary in artefacts:
        path = os.path.join(out_dir, name)
        if binary:
            with open(path, "wb") as handle:
                handle.write(content)
        else:
            citelib.write_text(path, content)
        written.append({
            "path": name,
            "bytes": os.path.getsize(path),
            "sha256": citelib.sha256_file(path),
        })
    return written


def groups_markdown(grouping, compare_rows, by_id):
    lines = ["# Related-work grouping and comparison", ""]
    for row in compare_rows:
        lines.append("## %s (%s)" % (row["label"], row["dimension"]))
        lines.append("")
        lines.append("Members (%d): %s" % (row["n"], ", ".join(row["members"])))
        if row["method_terms"]:
            lines.append("Method terms: %s" % ", ".join(row["method_terms"]))
        if row["limitation_cues"]:
            lines.append("Limitation cues (from the members' own abstracts):")
            for cue in row["limitation_cues"][:6]:
                lines.append("- %s: %s" % (cue["member"], cue["cue"]))
        else:
            lines.append("Limitation cues: none found in member abstracts.")
        lines.append("")
    if grouping["ungrouped"]:
        lines.append("## Not grouped")
        lines.append("")
        for rid in grouping["ungrouped"]:
            record = by_id.get(rid, {})
            lines.append("- %s: %s (%s)" % (rid, record.get("title", ""),
                                            record.get("year", "")))
        lines.append("")
    lines.append("Grouping rule: each record is assigned to the first route "
                 "whose keyword pattern matches its title/abstract; routes "
                 "never overlap, so membership partitions the library.")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--built-at", default=None)
    args = parser.parse_args(argv)

    started = time.time()
    built_at = args.built_at or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    pipeline = []

    def step(name, status, detail=""):
        pipeline.append({"step": name, "status": status, "detail": detail})

    # ---------------------------------------------------------------- intake
    found, missing = discover(args.input)
    if missing:
        step("intake", "failed", "missing " + ",".join(missing))
        result = {"case_id": "unknown", "status": "failed", "built_at": built_at,
                  "pipeline": pipeline, "uncertainty": {"items": [{
                      "kind": "input_missing", "detail": ",".join(missing)}]}}
        citelib.ensure_dir(args.out)
        citelib.write_json(os.path.join(args.out, "result.json"), result)
        return 2
    case = citelib.read_json(found["case"])
    case_id = case.get("case_id") or os.path.basename(args.input)
    style_id = normalise_style(case)
    spec = render.style(style_id)
    system = spec["system"]
    step("intake", "done", "case=%s style=%s" % (case_id, style_id))

    fact_text_path = found["manuscript"]
    fact_text = citelib.read_text(fact_text_path)
    fact_model = manuscript.parse_text(fact_text, source_id="src-manuscript")
    fact_model = manuscript.split_bibliography(fact_model)
    if fact_model is None or not fact_model["blocks"]:
        step("intake", "failed", "fact base unreadable")
        return 3
    step("intake", "done", "fact base: %d blocks, %d chars"
         % (len(fact_model["blocks"]), len(fact_text)))

    # ---------------------------------------------------------------- dedup
    raw_records, source_format = lib.load(found["library"])
    clusters = dedup.cluster(raw_records)
    records = clusters["records"]
    by_id = {r["id"]: r for r in records}
    step("dedup", "done", "%d -> %d records (%d merges, %d refusals)"
         % (len(raw_records), len(records), len(clusters["merges"]),
            len(clusters["refusals"])))

    # ---------------------------------------------------------------- group
    route_specs = case.get("routes")
    grouping = grouping_mod.group_records(records, route_specs)
    tester = __import__("evidence").ParaphraseTester(records)
    compare_rows = grouping_mod.compare(grouping, by_id, tester)
    step("group", "done", "%d groups, %d ungrouped"
         % (len(grouping["groups"]), len(grouping["ungrouped"])))

    # ---------------------------------------------------------------- draft
    composed = draft_mod.compose(fact_model, records, grouping, case, style_id)
    citelib.ensure_dir(args.work)
    draft_path = os.path.join(args.work, "draft.md")
    citelib.write_text(draft_path, composed["markdown"])
    step("draft", "done", "%d entries, %d dropped as unsupported"
         % (len(composed["entries"]), len(composed["dropped"])))

    # ---------------------------------------------------------------- bind
    draft_model = manuscript.parse_text(composed["markdown"],
                                        source_id="src-draft")
    draft_model = manuscript.split_bibliography(draft_model) or draft_model
    index = __import__("match").build_index(records)
    index["existing_entries"] = []
    plan = cite.build(draft_model, records, index, None, system)
    plan["_records"] = records
    plan["_insert_bibliography_at"] = None
    numbering = plan["numbering"]
    # persist the intermediate state so the selfcheck can replay the audit
    # without rerunning the pipeline
    citelib.write_json(os.path.join(args.work, "records.json"), records)
    citelib.write_json(os.path.join(args.work, "numbering.json"),
                       {"order": numbering["order"], "system": numbering["system"]})
    step("bind", "done", "%d slots, %d unresolved"
         % (plan["stats"]["slots"], plan["stats"]["unresolved_items"]))

    # ---------------------------------------------------------------- render
    body_md = render.manuscript_markdown(draft_model, plan, style_id)
    bib_md = render.bibliography_markdown(draft_model, plan, style_id)
    bib_lines = [line for line in bib_md if line.strip()]
    final_md = body_md.rstrip("\n") + "\n\n" + "\n".join(bib_lines).strip("\n") + "\n"
    html = render.manuscript_html(draft_model, plan, style_id,
                                  title="Introduction and Related Work (draft)")
    docx_path = os.path.join(args.out, "introduction.draft.docx")
    render.write_docx(docx_path, draft_model, plan, style_id,
                      "Introduction and Related Work (draft)")
    step("render", "done", "markdown+html+docx")

    bibliography_lines = [line for line in bib_lines
                          if line.strip().startswith("[")]

    # ---------------------------------------------------------------- audit
    checks = introaudit.run(
        final_md, composed["entries"], grouping, records, fact_model, case,
        bibliography_lines, numbering["numbers"])
    errors = [c for c in checks if c["level"] == "error" and not c["pass"]]
    warnings = [c for c in checks if c["level"] == "warning"]
    status = "success" if not errors else "partial"
    step("audit", "done" if not errors else "partial",
         "%d checks, %d error, %d warning"
         % (len(checks), len(errors), len(warnings)))

    # ---------------------------------------------------------------- assemble
    uncertainty_items = []
    for entry in composed["dropped"]:
        uncertainty_items.append({
            "kind": "sentence_dropped_unsupported", "section": entry["section"],
            "sentence": entry["sentence"], "tag": entry["tag"],
            "reason": "assertive without citation or hedge",
        })
    for slot in plan["slots"]:
        for item in slot["items"]:
            if item["status"] != "resolved":
                uncertainty_items.append({
                    "kind": "unresolved_citation", "slot_id": slot["slot_id"],
                    "text": item["text"], "status": item["status"],
                    "reason": item.get("reason", ""),
                })
    for rid in grouping["ungrouped"]:
        uncertainty_items.append({
            "kind": "record_not_grouped", "record_id": rid,
            "reason": "no route pattern matched title/abstract",
        })
    for row in compare_rows:
        for cue in row["limitation_cues"]:
            pass  # cues are evidence, not uncertainty
    for rid, entry in by_id.items():
        missing_fields = entry.get("missing") or []
        if missing_fields:
            uncertainty_items.append({
                "kind": "record_missing_fields", "record_id": rid,
                "fields": missing_fields,
            })
    if not case.get("contributions"):
        uncertainty_items.append({
            "kind": "no_contributions_supplied",
            "reason": "case supplies no contribution statements; none invented",
        })

    citations_block = {
        "slots": plan["stats"]["slots"],
        "inserted": plan["stats"]["inserted"],
        "resolved": plan["stats"]["resolved_items"],
        "unresolved": plan["stats"]["unresolved_items"],
        "needs_review": plan["stats"]["slots_needing_review"],
        "numbering_order": numbering["order"],
    }
    bibliography_block = {
        "input_records": len(raw_records),
        "records": len(records),
        "listed": len(numbering["order"]),
        "style": style_id,
    }
    cited_ids = sorted({rid for slot in plan["slots"] for rid in slot["records"]})
    changes = {
        "blocks_changed": len(draft_model["blocks"]),
        "note": "draft composed from scratch; every sentence traced in evidence-map",
        "inputs": {
            "manuscript_sha256": citelib.sha256_text(fact_text),
            "library_sha256": citelib.sha256_file(found["library"]),
        },
    }
    artefacts = [
        ("introduction.draft.md", final_md, False),
        ("introduction.draft.html", html, False),
        ("references.%s.txt" % style_id,
         "\n".join(bibliography_lines) + "\n", False),
        ("related-work.groups.md",
         groups_markdown(grouping, compare_rows, by_id), False),
        ("related-work.groups.json", json.dumps({
            "groups": grouping["groups"], "ungrouped": grouping["ungrouped"],
            "comparison": compare_rows,
        }, ensure_ascii=False, indent=1), False),
        ("evidence-map.json", json.dumps({
            "entries": composed["entries"], "dropped": composed["dropped"],
        }, ensure_ascii=False, indent=1), False),
        ("citation-map.json", json.dumps({
            "rows": [{"slot_id": s["slot_id"], "kind": s["kind"],
                      "sentence": next((e["sentence"] for e in composed["entries"]
                                        if _norm_eq(e["sentence"],
                                                    _block_sentence(draft_model, s))),
                                       None),
                      "records": s["records"], "status": s["status"]}
                     for s in plan["slots"]],
        }, ensure_ascii=False, indent=1), False),
        ("uncertainty.json", json.dumps({
            "items": uncertainty_items,
            "limits": [
                "paraphrase support is measured against title/abstract words only",
                "limitation cues are lexical; a cue-less sentence may still be a limitation",
                "grouping keywords come from the case config; derived mode is a fallback",
                "no network access: record metadata is taken as supplied by the library",
            ],
        }, ensure_ascii=False, indent=1), False),
        ("change-log.json", json.dumps(changes, ensure_ascii=False, indent=1), False),
        ("qa-report.json", json.dumps({
            "checks": len(checks), "errors": len(errors),
            "warnings": len(warnings),
            "failed": {"error": [c["id"] for c in errors],
                       "warning": [c["id"] for c in warnings if not c["pass"]]},
            "items": checks,
        }, ensure_ascii=False, indent=1), False),
    ]
    docx_bytes = open(docx_path, "rb").read()
    artefacts.insert(2, ("introduction.draft.docx", docx_bytes, True))
    written = write_outputs(args.out, artefacts)

    sources = [{
        "kind": "fact_base", "path": os.path.basename(fact_text_path),
        "sha256": citelib.sha256_text(fact_text), "chars": len(fact_text),
    }, {
        "kind": "library", "path": os.path.basename(found["library"]),
        "format": source_format, "sha256": citelib.sha256_file(found["library"]),
        "records": len(raw_records),
    }]
    result = {
        "case_id": case_id,
        "status": status,
        "built_at": built_at,
        "style": style_id,
        "manuscript": {"source": "draft", "blocks": len(draft_model["blocks"]),
                       "sentences": sum(len(b["sentences"]) for b in draft_model["blocks"]
                                        if b.get("sentences"))},
        "citations": citations_block,
        "bibliography": bibliography_block,
        "grouping": {"groups": len(grouping["groups"]),
                     "ungrouped": len(grouping["ungrouped"]),
                     "dimension": case.get("group_dimension") or "method route"},
        "contributions": {"supplied": len(case.get("contributions") or []),
                          "with_evidence": sum(1 for c in (case.get("contributions") or [])
                                               if c.get("evidence"))},
        "verification": {"citations": len(cited_ids),
                         "grouped_records": sum(len(g["members"])
                                                for g in grouping["groups"])},
        "uncertainty": {"items": len(uncertainty_items),
                        "by_kind": _kinds(uncertainty_items)},
        "changes": changes,
        "qa": {"checks": len(checks), "errors": len(errors),
               "warnings": len(warnings)},
        "actions": _actions(case, plan, grouping, composed),
        "pipeline": pipeline,
        "outputs": written,
        "sources": sources,
    }
    citelib.write_json(os.path.join(args.out, "result.json"), result)
    sums = "\n".join("%s  %s" % (w["sha256"], w["path"]) for w in written)
    citelib.write_text(os.path.join(args.out, "SHA256SUMS"), sums + "\n")

    elapsed = time.time() - started
    print("citations: %d slots (%d unresolved) | groups: %d | audit: %d checks, "
          "%d error, %d warning" % (plan["stats"]["slots"],
                                    plan["stats"]["unresolved_items"],
                                    len(grouping["groups"]), len(checks),
                                    len(errors), len(warnings)))
    print("status: %s | %d outputs | %.1fs"
          % (status, len(written), elapsed))
    return 0 if not errors else 1


def _norm_eq(left, right):
    import re as _re
    strip = lambda t: _re.sub(r"\s+", " ", manuscript.plain_text(t or "")).strip().lower()
    return strip(left) == strip(right)


def _block_sentence(model, slot):
    for block in model["blocks"]:
        if block["block_id"] == slot["block_id"]:
            text = block["text"]
            start, end = slot["span"]
            return text[max(0, start - 80):end + 80]
    return ""


def _kinds(items):
    kinds = {}
    for item in items:
        kinds[item["kind"]] = kinds.get(item["kind"], 0) + 1
    return kinds


def _actions(case, plan, grouping, composed):
    return [
        {"action": "background", "status": "done",
         "count": sum(1 for e in composed["entries"]
                      if not e.get("dropped") and e["section"] == "background")},
        {"action": "related_work", "status": "done",
         "count": sum(1 for e in composed["entries"]
                      if not e.get("dropped") and e["section"] == "related_work")},
        {"action": "gap", "status": "done",
         "count": sum(1 for e in composed["entries"]
                      if not e.get("dropped") and e["section"] == "gap")},
        {"action": "contributions", "status": "done" if case.get("contributions")
         else "declined",
         "count": sum(1 for e in composed["entries"]
                      if not e.get("dropped") and e["section"] == "contributions")},
        {"action": "citation_binding", "status": "done",
         "count": plan["stats"]["slots"]},
        {"action": "dedup", "status": "done",
         "count": plan["stats"]["slots"] and len(composed["entries"])},
    ]


if __name__ == "__main__":
    sys.exit(main())
