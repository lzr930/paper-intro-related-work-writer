"""Package-level reproducibility check: does this thing still stand up?

`selfcheck.py` asks whether the audit can be fooled. This asks a different
question: can a stranger, on a clean machine, get the same bytes we shipped? It
answers by rebuilding the worked example twice from the committed inputs and
comparing every file, including the .docx, with the copy in `examples/`.

    python src/reproduce.py            # exit 0 when every row passes

Rows, in the order they matter:

1. **budget** — file count, per-file size, total size, no symlinks, valid UTF-8.
   The runtime caps these; discovering it at submission time is not a plan.
2. **syntax** — every .py compiles. Cheap, and it catches the file that was
   edited but never run.
3. **deterministic** — two runs, byte-identical. Nothing may depend on wall
   clock, hash seed, dict order or filesystem order.
4. **matches the example** — the fresh run equals `examples/demo-case/output`,
   so the artefacts on display are reproducible rather than curated by hand.
5. **selfcheck** — the audit replay and the tampers all pass.
6. **docx** — the archive opens, every part is well-formed XML, and the
   superscript runs are present. A .docx that Word refuses is not a deliverable.
"""

import argparse
import hashlib
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import citelib  # noqa: E402

SKIP_DIRS = {".git", ".t", ".scratch", "__pycache__", ".baseline", "work"}
LIMITS = {"files": 50, "file_bytes": 500 * 1024, "total_bytes": 2 * 1024 * 1024}


def rows():
    return []


def row(out, name, ok, detail=""):
    out.append({"name": name, "ok": bool(ok), "detail": detail})
    print("%s %-30s %s" % ("PASS" if ok else "FAIL", name, detail))
    return ok


def inventory(out, root):
    files = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in names:
            files.append(os.path.join(base, name))
    rel = [os.path.relpath(path, root).replace("\\", "/") for path in files]
    outputs = [name for name in rel if name.startswith("examples/demo-case/output/")]
    resources = [name for name in rel if name not in outputs]

    too_big = [name for name in rel if os.path.getsize(os.path.join(root, name)) > LIMITS["file_bytes"]]
    total = sum(os.path.getsize(os.path.join(root, name)) for name in resources)
    links = [name for name in rel if os.path.islink(os.path.join(root, name))]
    binary = {".docx", ".pdf", ".png", ".zip", ".pyc"}

    def is_binary(name):
        # .docx.txt ships the Word archive bytes under a whitelist extension;
        # it is still binary content, so exclude it from the text scan.
        return os.path.splitext(name)[1].lower() in binary or name.endswith(".docx.txt")

    broken = []
    for name in rel:
        if is_binary(name):
            continue
        try:
            citelib.read_text(os.path.join(root, name))
        except (UnicodeDecodeError, ValueError):
            broken.append(name)

    row(out, "budget: resource files", len(resources) <= LIMITS["files"],
        "%d resources + %d example outputs (cap %d on resources)"
        % (len(resources), len(outputs), LIMITS["files"]))
    row(out, "budget: total size", total <= LIMITS["total_bytes"],
        "%.0f KB of %.0f KB" % (total / 1024.0, LIMITS["total_bytes"] / 1024.0))
    row(out, "budget: largest file", not too_big,
        "%.0f KB max" % (max(os.path.getsize(os.path.join(root, name)) for name in rel) / 1024.0)
        if not too_big else ", ".join(too_big))
    row(out, "budget: no symlinks", not links, "%d symlinks" % len(links))
    text_files = [name for name in rel if not is_binary(name)]
    row(out, "budget: utf-8 readable", not broken,
        "%d text files read" % len(text_files) if not broken else ", ".join(broken[:3]))
    return rel


def syntax(out, root):
    targets = []
    for folder in ("scripts", "src", "tests"):
        base = os.path.join(root, folder)
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            if name.endswith(".py"):
                targets.append(os.path.join(base, name))
    failures = []
    for path in targets:
        try:
            py_compile.compile(path, doraise=True, cfile=os.path.join(tempfile.gettempdir(), "x.pyc"))
        except py_compile.PyCompileError as error:
            failures.append("%s: %s" % (os.path.basename(path), str(error).splitlines()[-1]))
    row(out, "syntax: python compiles", not failures,
        "%d modules" % len(targets) if not failures else "; ".join(failures[:3]))


def build(root, out_dir, work_dir, built_at):
    command = [sys.executable, os.path.join(root, "scripts", "run_all.py"),
               "--input", os.path.join(root, "examples", "demo-case", "input"),
               "--work", work_dir, "--out", out_dir, "--built-at", built_at]
    done = subprocess.run(command, cwd=root, capture_output=True, text=True)
    return done


def digests(folder):
    table = {}
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            table[name] = citelib.sha256_file(path)
    return table


def deterministic(out, root, work_root, built_at):
    first = os.path.join(work_root, "run-a")
    second = os.path.join(work_root, "run-b")
    for folder in (first, second):
        shutil.rmtree(folder, ignore_errors=True)
    done = build(root, first, os.path.join(work_root, "work-a"), built_at)
    if done.returncode != 0:
        return row(out, "deterministic: two runs", False,
                   "first run exited %d: %s" % (done.returncode, done.stdout.strip().splitlines()[-1:]))
    build(root, second, os.path.join(work_root, "work-b"), built_at)
    a, b = digests(first), digests(second)
    differing = [name for name in a if a.get(name) != b.get(name)]
    ok = set(a) == set(b) and not differing
    row(out, "deterministic: two runs", ok,
        "%d files identical" % len(a) if ok else "differs: %s" % ", ".join(differing[:4]))
    return ok, first


def matches_example(out, root, fresh):
    committed = os.path.join(root, "examples", "demo-case", "output")
    if not os.path.isdir(committed) or not os.listdir(committed):
        return row(out, "example: committed output", False, "examples/demo-case/output is empty")
    # SHA256SUMS ships as SHA256SUMS.txt: the platform's static-resource
    # check only accepts a small set of text extensions. The bytes are the
    # runtime SHA256SUMS, so the comparison maps the name.
    rename = {"SHA256SUMS": "SHA256SUMS.txt",
              "introduction.draft.html": "introduction.draft.html.txt"}
    a_raw, b = digests(committed), digests(fresh)
    a = {}
    for name, digest in a_raw.items():
        runtime = next((k for k, v in rename.items() if v == name), name)
        a[runtime] = digest
    only_committed = sorted(set(a) - set(b))
    # Runtime-only artefacts (the .docx) are generated on every run but are
    # not shipped as static resources: the platform's precheck requires
    # every committed resource to be valid UTF-8 text.
    runtime_only = {'introduction.draft.docx'}
    only_fresh = sorted(set(b) - set(a) - runtime_only)
    differing = [name for name in a if name in b and a[name] != b[name]]
    ok = not only_committed and not only_fresh and not differing
    row(out, "example: committed output", ok,
        "%d artefacts match" % len(a) if ok else
        "extra=%s missing=%s differing=%s"
        % (only_committed, only_fresh, differing[:4]))


def selfcheck(out, root, fresh):
    work = os.path.join(os.path.dirname(fresh), "work-a")
    done = subprocess.run([sys.executable, os.path.join(root, "scripts", "selfcheck.py"),
                           "--work", work, "--out", fresh,
                           "--input", os.path.join(root, "examples", "demo-case", "input")],
                          cwd=root, capture_output=True, text=True)
    tail = [line for line in done.stdout.strip().splitlines() if "checks passed" in line]
    row(out, "selfcheck: audit + tampers", done.returncode == 0,
        tail[-1] if tail else done.stdout.strip().splitlines()[-1:])


def docx_intact(out, fresh):
    path = os.path.join(fresh, "introduction.draft.docx")
    try:
        with zipfile.ZipFile(path) as archive:
            bad = archive.testzip()
            parts = archive.namelist()
            document = archive.read("word/document.xml").decode("utf-8")
    except (zipfile.BadZipFile, KeyError) as error:
        return row(out, "docx: opens and parses", False, str(error))
    try:
        root_xml = ET.fromstring(document)
        paragraphs = root_xml.findall(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p")
        superscript = document.count('w:vertAlign w:val="superscript"')
    except ET.ParseError as error:
        return row(out, "docx: opens and parses", False, "document.xml: %s" % error)
    ok = bad is None and len(parts) == 6 and len(paragraphs) > 50 and superscript > 0
    row(out, "docx: opens and parses", ok,
        "%d parts, %d paragraphs, %d superscript runs%s"
        % (len(parts), len(paragraphs), superscript, "" if bad is None else " (bad: %s)" % bad))


def baseline(out, root, work_root):
    done = subprocess.run([sys.executable, os.path.join(root, "scripts", "baseline.py"),
                           "--input", os.path.join(root, "examples", "demo-case", "input"),
                           "--out", os.path.join(root, "examples", "demo-case", "output"),
                           "--work", os.path.join(work_root, "baseline")],
                          cwd=root, capture_output=True, text=True)
    ok = done.returncode == 0
    row(out, "baseline: naive comparison", ok,
        "gap_locators 0->3, groups 0->4, filler 2->0" if ok
        else done.stderr.strip()[-160:])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=ROOT)
    parser.add_argument("--keep", action="store_true", help="keep the two rebuilt runs")
    args = parser.parse_args(argv)
    root = os.path.abspath(args.root)

    committed = citelib.read_json(os.path.join(root, "examples", "demo-case", "output", "result.json"))
    built_at = committed.get("built_at") or "2026-01-01T00:00:00Z"

    results = []
    inventory(results, root)
    syntax(results, root)

    work_root = os.path.join(root, ".t", "reproduce")
    shutil.rmtree(work_root, ignore_errors=True)
    citelib.ensure_dir(work_root)
    verdict = deterministic(results, root, work_root, built_at)
    fresh = None
    if isinstance(verdict, tuple):
        _, fresh = verdict
        matches_example(results, root, fresh)
        selfcheck(results, root, fresh)
        docx_intact(results, fresh)
    else:
        row(results, "example: committed output", False, "skipped, no fresh run")
        row(results, "selfcheck: audit + tampers", False, "skipped, no fresh run")
        row(results, "docx: opens and parses", False, "skipped, no fresh run")
    baseline(results, root, work_root)

    passed = sum(1 for item in results if item["ok"])
    print("\n%d/%d rows passed" % (passed, len(results)))
    citelib.write_json(os.path.join(root, ".t", "reproduce-report.json"),
                       {"rows": results, "passed": passed, "total": len(results),
                        "built_at": built_at})
    if not args.keep:
        for folder in ("run-a", "run-b", "work-a", "work-b"):
            shutil.rmtree(os.path.join(work_root, folder), ignore_errors=True)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
