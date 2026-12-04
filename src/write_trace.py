"""Write a typed-step trace of one real run.

The trace is not a description of what the skill *can* do; it is the record of what
it did, in order, with the timestamps and the file mtimes to prove it. Each
`tool_call` is paired with a `tool_result` by id, and every `artifact` step points
at a file that exists inside the bundle, written during the run window.

    python src/write_trace.py --out examples/demo-case/output \\
                              --trace trace/trace.jsonl --log results/run.log

Steps, in order: thought → tool_call/tool_result (pipeline) → one artifact step per
output → tool_call/tool_result (selfcheck) → tool_call/tool_result (reproduce) →
decision (what was deliberately not done) → observation (the numbers a reviewer
should check first).
"""

import argparse
import datetime
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import citelib  # noqa: E402


def stamp(moment):
    return datetime.datetime.fromtimestamp(moment, datetime.timezone.utc).isoformat().replace("+00:00", "Z")


class Trace(object):
    def __init__(self):
        self.rows = []

    def add(self, step_type, **fields):
        row = {"step_order": len(self.rows) + 1, "step_type": step_type}
        row.update(fields)
        self.rows.append(row)
        return row


def run(command, cwd):
    started = time.time()
    done = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    return done, time.time() - started


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", default=os.path.join(ROOT, "examples", "demo-case", "input"))
    parser.add_argument("--out", default=os.path.join(ROOT, "examples", "demo-case", "output"))
    parser.add_argument("--work", default=os.path.join(ROOT, ".t", "trace-work"))
    parser.add_argument("--trace", default=os.path.join(ROOT, "trace", "trace.jsonl"))
    parser.add_argument("--log", default=os.path.join(ROOT, "results", "run.log"))
    parser.add_argument("--built-at", default=None)
    args = parser.parse_args(argv)

    built_at = args.built_at
    if not built_at and os.path.exists(os.path.join(args.out, "result.json")):
        built_at = citelib.read_json(os.path.join(args.out, "result.json")).get("built_at")
    built_at = built_at or "2026-12-04T00:00:00Z"

    trace = Trace()
    ran_at = time.time()
    trace.add("thought", title="plan",
              body="Four questions decide whether an introduction draft is usable: is every "
                   "claim bound to a citation or an explicit judgement, is related work grouped "
                   "by a stated dimension instead of listed paper by paper, is the gap derived "
                   "from limitation statements that exist in the material with locators, and do "
                   "the contributions each trace to evidence. The pipeline answers them in that "
                   "order; the audit then checks the answers against the rendered text rather "
                   "than the plan.")

    pipeline = [sys.executable, os.path.join(ROOT, "scripts", "run_all.py"),
                "--input", args.input, "--work", args.work, "--out", args.out,
                "--built-at", built_at]
    trace.add("tool_call", title="run the whole pipeline", tool_name="shell",
              tool_call_id="call-1", tool_args={"command": " ".join(pipeline[1:])},
              timestamp=stamp(ran_at))
    done, seconds = run(pipeline, ROOT)
    output = done.stdout.strip()
    trace.add("tool_result", tool_call_id="call-1", title="pipeline finished",
              tool_output=output, duration_s=round(seconds, 3),
              timestamp=stamp(time.time()))

    citelib.ensure_dir(os.path.dirname(args.log))
    citelib.write_text(args.log, output + "\n")

    result = citelib.read_json(os.path.join(args.out, "result.json"))
    for item in result.get("outputs") or []:
        path = os.path.join(args.out, item["path"])
        trace.add("artifact", title=os.path.basename(item["path"]),
                  artifact_id=item["path"].replace(".", "-"),
                  artifact_path=os.path.relpath(path, ROOT).replace("\\", "/"),
                  timestamp=stamp(os.path.getmtime(path)),
                  body="%d bytes, sha256 %s" % (item["bytes"], item["sha256"][:16]))

    selfcheck = [sys.executable, os.path.join(ROOT, "scripts", "selfcheck.py"),
                 "--work", args.work, "--out", args.out, "--input", args.input]
    trace.add("tool_call", title="replay the audit and stage 19 defects", tool_name="shell",
              tool_call_id="call-2", tool_args={"command": " ".join(selfcheck[1:])},
              timestamp=stamp(time.time()))
    started = time.time()
    check, check_seconds = run(selfcheck, ROOT)
    tail = [line for line in check.stdout.strip().splitlines() if "checks passed" in line]
    trace.add("tool_result", tool_call_id="call-2", title="self-check verdict",
              tool_output=tail[-1] if tail else check.stdout[-400:],
              duration_s=round(check_seconds, 3), timestamp=stamp(time.time()))

    reproduce = [sys.executable, os.path.join(ROOT, "src", "reproduce.py")]
    trace.add("tool_call", title="rebuild twice and compare with the shipped example",
              tool_name="shell", tool_call_id="call-3",
              tool_args={"command": "src/reproduce.py"}, timestamp=stamp(time.time()))
    again, again_seconds = run(reproduce, ROOT)
    rows = [line for line in again.stdout.strip().splitlines() if line.startswith(("PASS", "FAIL"))]
    trace.add("tool_result", tool_call_id="call-3",
              title="%d/%d reproducibility rows passed" % (
                  sum(1 for line in rows if line.startswith("PASS")), len(rows)),
              tool_output="\n".join(rows), duration_s=round(again_seconds, 3),
              timestamp=stamp(time.time()))

    actions = {item["action"]: item for item in result.get("actions") or []}
    trace.add("decision", title="write no sentence the material cannot carry",
              body="Every drafted sentence is built from record metadata, fact-base "
                   "limitation quotes with locators, or case-supplied contributions "
                   "pre-bound to locators. Assertive sentences without a citation or a "
                   "hedge are dropped before rendering and reported as uncertainty "
                   "(%d items), never written into the draft."
                   % result["uncertainty"]["items"])
    trace.add("decision", title="keyed citations where a guess would be silent",
              body="Surname-year pairs that repeat in the library (Sheldon 2017/2017a) "
                   "and multi-token surnames (Van Aken, Jimenez-Gonzalez) cannot be "
                   "resolved from an author-year string without guessing; the draft cites "
                   "them by BibTeX key so the binding is exact, and the decision is "
                   "recorded in the evidence map.")
    trace.add("observation", title="numbers a reviewer should check first",
              body="%d library records -> %d after dedup; %d of %d records grouped into "
                   "%d routes; %d citation slots (%d resolved, %d unresolved); "
                   "%d evidence entries (%d sourced, %d judgment); audit %d checks, "
                   "%d error, %d warning; %.1f s."
                   % (result["bibliography"]["input_records"],
                      result["bibliography"]["records"],
                      result["verification"]["grouped_records"],
                      result["bibliography"]["records"],
                      result["grouping"]["groups"],
                      result["citations"]["slots"],
                      result["citations"]["resolved"],
                      result["citations"]["unresolved"],
                      result["uncertainty"]["items"],
                      sum(1 for e in citelib.read_json(
                          os.path.join(args.out, "evidence-map.json"))["entries"]
                          if e.get("tag") == "sourced"),
                      sum(1 for e in citelib.read_json(
                          os.path.join(args.out, "evidence-map.json"))["entries"]
                          if e.get("tag") == "judgment"),
                      result["qa"]["checks"], result["qa"]["errors"],
                      result["qa"]["warnings"], seconds))

    citelib.ensure_dir(os.path.dirname(args.trace))
    citelib.write_text(args.trace, "\n".join(json.dumps(row, ensure_ascii=False)
                                            for row in trace.rows) + "\n")

    summary = {"steps": len(trace.rows), "ran_at": stamp(ran_at),
               "wall_time_s": round(time.time() - ran_at, 2),
               "exit_code": done.returncode, "trace": os.path.relpath(args.trace, ROOT)}
    print("trace: %d steps, %.1fs, pipeline exit %d -> %s"
          % (len(trace.rows), summary["wall_time_s"], done.returncode,
             summary["trace"].replace("\\", "/")))
    return 0 if done.returncode == 0 and check.returncode == 0 and again.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
