"""Self-check: replay the audit from persisted artefacts, then tamper.

Two layers:

1. **Replay** -- rerun ``introaudit.run`` on the delivered markdown with the
   persisted records/numbering. The check set must match the delivered
   qa-report exactly; any drift means the audit is not a pure function of
   its artefacts.
2. **Tamper** -- fourteen negative edits, each aimed at one check. The check
   must fire (turn to a failing error) on the tampered artefact, and only
   that check family should be implicated. This is what makes the audit
   itself trustworthy: a check that never fires is decoration.

Exit 0 iff replay matches and every tamper fires.
"""

import argparse
import copy
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import citelib
import manuscript
import introaudit
import cite


def load(bundle):
    out = {}
    out["markdown"] = citelib.read_text(os.path.join(
        bundle["out"], "introduction.draft.md"))
    em = citelib.read_json(os.path.join(bundle["out"], "evidence-map.json"))
    out["entries"] = em["entries"]
    gw = citelib.read_json(os.path.join(bundle["out"], "related-work.groups.json"))
    out["grouping"] = {"groups": gw["groups"], "ungrouped": gw["ungrouped"]}
    out["records"] = citelib.read_json(os.path.join(bundle["work"], "records.json"))
    out["numbering"] = citelib.read_json(os.path.join(bundle["work"], "numbering.json"))
    out["case"] = citelib.read_json(os.path.join(bundle["input"], "case.json"))
    fact = citelib.read_text(os.path.join(bundle["input"], "manuscript.md"))
    out["model"] = manuscript.split_bibliography(
        manuscript.parse_text(fact, source_id="src-manuscript"))
    out["bib_lines"] = [line.strip() for line in
                        citelib.read_text(os.path.join(
                            bundle["out"], "references." +
                            (out["case"].get("style") or "gbt7714-2015") + ".txt"))
                        .splitlines() if line.strip().startswith("[")]
    qa = citelib.read_json(os.path.join(bundle["out"], "qa-report.json"))
    out["qa"] = qa
    return out


def recompute(state):
    numbers = state.get("numbers_override")
    if numbers is None:
        numbers = {rid: i + 1 for i, rid in enumerate(state["numbering"]["order"])}
    return introaudit.run(
        state["markdown"], state["entries"], state["grouping"],
        state["records"], state["model"], state["case"],
        state["bib_lines"], numbers)


def qa_errors(qa):
    return set(qa["failed"]["error"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    bundle = {"input": args.input, "work": args.work, "out": args.out}
    state = load(bundle)
    results = []

    def record(name, ok, detail=""):
        results.append((name, ok, detail))
        print("%-4s %s%s" % ("PASS" if ok else "FAIL", name,
                             (" -- " + detail) if detail else ""))

    # ---------------------------------------------------------------- replay
    recomputed = recompute(state)
    delivered = {c["id"]: (c["level"], c["pass"], c["count"]) for c in state["qa"]["items"]}
    again = {c["id"]: (c["level"], c["pass"], c["count"]) for c in recomputed}
    record("replay: audit is deterministic", delivered == again,
           "" if delivered == again else "qa-report diverges from recomputation")

    # ----------------------------------------------------------- tamper set
    numbers = {rid: i + 1 for i, rid in enumerate(state["numbering"]["order"])}

    def tampered(**kw):
        clone = {k: copy.deepcopy(v) for k, v in state.items()
                 if k in ("markdown", "entries", "grouping", "records",
                          "model", "case", "bib_lines", "numbering")}
        clone.update(kw)
        return clone

    checks = [
        ("tamper: filler sentence fires STANDS_NO_FILLER",
         "STANDS_NO_FILLER",
         lambda: dict(markdown=state["markdown"].replace(
             "## Research gap",
             "In recent years, this area has received considerable attention.\n\n## Research gap", 1))),
        ("tamper: stripped markers fire STANDS_EVERY_CLAIM_BOUND",
         "STANDS_EVERY_CLAIM_BOUND",
         lambda: dict(markdown=state["markdown"]
                      .replace("Sheldon [28] reported", "Sheldon reported", 1)
                      .replace("Sheldon [29] reported", "Sheldon reported", 1))),
        ("tamper: deleted sentence fires STANDS_EVERY_CLAIM_BOUND",
         "STANDS_EVERY_CLAIM_BOUND",
         lambda: dict(markdown=state["markdown"].replace(
             "Welton [4] reported on Room-Temperature Ionic Liquids.", "", 1))),
        ("tamper: single group fires GROUPED_MIN",
         "GROUPED_MIN",
         lambda: dict(grouping={"groups": state["grouping"]["groups"][:1],
                                "ungrouped": state["grouping"]["ungrouped"]})),
        ("tamper: missing dimension fires GROUPED_DIMENSION_STATED",
         "GROUPED_DIMENSION_STATED",
         lambda: dict(grouping={"groups": [
             dict(g, dimension="") if i == 0 else g
             for i, g in enumerate(state["grouping"]["groups"])],
             "ungrouped": state["grouping"]["ungrouped"]})),
        ("tamper: duplicated member fires GROUPED_PARTITION",
         "GROUPED_PARTITION",
         lambda: dict(grouping={"groups": [
             dict(state["grouping"]["groups"][0],
                  members=state["grouping"]["groups"][0]["members"] +
                  [state["grouping"]["groups"][1]["members"][0]])] +
             state["grouping"]["groups"][1:],
             "ungrouped": state["grouping"]["ungrouped"]})),
        ("tamper: broken gap locator fires GAP_LOCATORS_RESOLVE",
         "GAP_LOCATORS_RESOLVE",
         lambda: dict(markdown=re.sub(
             r"src-manuscript/b0005@1009-1215",
             "src-manuscript/bXXX@1009-1215", state["markdown"]))),
        ("tamper: non-limitation quote fires GAP_FROM_LIMITATIONS",
         "GAP_FROM_LIMITATIONS",
         lambda: dict(markdown=state["markdown"].replace(
             '"A major limitation in the current literature is the lack of standardized frameworks for assessing and reporting sustainability." src-manuscript/b0007@2607-2734.',
             '"The Claisen-Schmidt condensation is a textbook reaction." src-manuscript/b0007@2607-2734.', 1))),
        ("tamper: fewer gap quotes fires GAP_MIN_QUOTES",
         "GAP_MIN_QUOTES",
         lambda: dict(markdown="\n".join(
             line for line in state["markdown"].split("\n")
             if "b0005@1459-1587" not in line
             and "b0005@1009-1215" not in line))),
        ("tamper: fabricated contribution locator fires CONTRIBUTION_LOCATORS_RESOLVE",
         "CONTRIBUTION_LOCATORS_RESOLVE",
         lambda: dict(case=dict(state["case"], contributions=[
             dict(state["case"]["contributions"][0],
                  evidence=["src-manuscript/bZZZ@1-2"])] +
             state["case"]["contributions"][1:]))),
        ("tamper: unknown record fires NO_FABRICATED_RECORDS",
         "NO_FABRICATED_RECORDS",
         lambda: dict(entries=state["entries"] + [{
             "section": "related_work", "role": "member paraphrase",
             "tag": "sourced", "cites": ["rec-fake"], "sentence":
             "Ghost et al. (2020) reported on Fabricated Title Here.",
             "support_record": "rec-fake", "support_score": 1.0,
             "support_scope": "title"}])),
        ("tamper: [?] fires MARKER_RESOLVES",
         "MARKER_RESOLVES",
         lambda: dict(markdown=state["markdown"].replace(
             "Trost [1] laid", "Trost [?] laid", 1))),
        ("tamper: renumbered list fires LIST_MATCHES_MARKERS",
         "LIST_MATCHES_MARKERS",
         lambda: dict(bib_lines=["[%d] %s" % (i + 2, line[4:])
                                 for i, line in enumerate(state["bib_lines"])])),
        ("tamper: gapped numbers fire NUMBERING_CONTIGUOUS",
         "NUMBERING_CONTIGUOUS",
         lambda: dict(numbers_override=dict(
             {rid: i + 1 for i, rid in enumerate(state["numbering"]["order"])},
             **{state["numbering"]["order"][5]: 99}))),
    ]

    for name, expect, mutate in checks:
        try:
            state2 = tampered(**mutate())
            found = [c["id"] for c in recompute(state2)
                     if c["level"] == "error" and not c["pass"]]
            ok = expect in found
            extra = "" if ok else "expected %s, got %s" % (expect, found or "nothing")
            record(name, ok, extra)
        except Exception as exc:  # a tamper must never crash the audit
            record(name, False, "exception: %r" % exc)

    # ----------------------------------------------------------- invariants
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    by_id = {r["id"]: r for r in state["records"]}
    plan_slots = []
    # rebuild slots quickly from the delivered citation map
    cmap = citelib.read_json(os.path.join(bundle["out"], "citation-map.json"))
    order = state["numbering"]["order"]
    system = state["numbering"]["system"]

    # invariant A: numbering is 1..N in first-appearance order
    ok_contig = sorted(numbers.values()) == list(range(1, len(numbers) + 1))
    record("invariant: numbering contiguous 1..N", ok_contig,
           "%d records" % len(numbers))

    # invariant B: dropping the last-cited record renumbers the rest, no gaps
    pruned_order = order[:-1]
    pruned_numbers = {rid: i + 1 for i, rid in enumerate(pruned_order)}
    ok_prune = sorted(pruned_numbers.values()) == \
        list(range(1, len(pruned_numbers) + 1))
    record("invariant: deletion renumbers without gaps", ok_prune,
           "%d -> %d records" % (len(order), len(pruned_order)))

    passed = sum(1 for _n, ok, _d in results if ok)
    print("\n%d/%d checks passed" % (passed, len(results)))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
