"""Compose the four-section draft: background, related work, gap, contributions.

Every sentence is assembled from two honest sources only:

1. record metadata (title/authors/year/container/abstract) -- cited sentences;
2. limitation-cue fragments located in those same abstracts -- the gap;
3. case-supplied contribution statements, each pre-bound to fact-base
   locators by the caller.

Sentences that would assert something without a citation and without a hedge
are *dropped* and reported as uncertainty, never silently written. The draft
uses author-year citations; numbering and style conversion happen downstream
through the standard cite/render pipeline, so the draft text is exactly what
the audits later re-read.
"""

import json
import re

import citelib
import evidence


def label_of(record):
    """'(First) et al.' style in-text label from the record's author list."""
    authors = record.get("authors") or []
    names = []
    for item in authors:
        if isinstance(item, dict):
            names.append(item.get("family") or item.get("literal") or "")
        else:
            names.append(str(item).split(",")[0].strip())
    names = [n for n in names if n]
    if not names:
        return "Anonymous"
    if len(names) >= 2:
        return "%s et al." % names[0]
    return names[0]


def _year(record):
    return str(record.get("year") or "n.d.")


def _phrase_from_title(record):
    """Verifiable verb phrase: the record's own title, kept verbatim.

    library.clean_field has already stripped markup/entities; only outer
    whitespace is trimmed and the first letter capitalised. The words stay
    exactly the record's words so the paraphrase-support audit compares like
    with like.
    """
    title = (record.get("title") or "an untitled study").strip().rstrip(". ")
    return title[:1].upper() + title[1:]


def _subject(record, conflict_ids):
    """Narrative subject for a sentence.

    'Trost (1991)' normally. Keyed citation when the pair is ambiguous OR the
    family name is multi-token ('Van Aken') -- the narrative matcher only
    carries a single token, so a spaced surname would silently fail to resolve.
    """
    label = label_of(record)
    authors = record.get("authors") or []
    family = (authors[0].get("family", "") if authors else "")
    needs_key = (record["id"] in conflict_ids
                 or bool(re.search(r"[\s\-]", family)))
    if needs_key:
        return "%s \\cite{%s}" % (label, record.get("raw_key") or record["id"])
    return "%s (%s)" % (label, _year(record))


def _snippet(text, max_words=22):
    """Quote from the sentence start, cut on a word boundary. The quote is
    the fact base's own words, so it stays verifiable against the locator."""
    frag = re.sub(r"\s+", " ", text).strip()
    words = frag.split()
    if len(words) > max_words:
        frag = " ".join(words[:max_words]) + " \u2026"
    return frag


def _cite(records_ids, by_id):
    """Author-year citation string, e.g. (Sheldon, 2017; Calvino et al., 2006)."""
    parts = []
    for rid in records_ids:
        record = by_id.get(rid)
        if record:
            parts.append("%s, %s" % (label_of(record), _year(record)))
    return "(%s)" % "; ".join(parts) if parts else ""


def _surname_year_conflicts(records):
    seen = {}
    for record in records:
        key = (label_of(record).lower(), _year(record))
        seen.setdefault(key, []).append(record["id"])
    return {key: ids for key, ids in seen.items() if len(ids) > 1}


# ---------------------------------------------------------------------------
# Section builders -- each returns (list_of_sentence_texts, map_entries)
# ---------------------------------------------------------------------------


def background_section(model, records, by_id, tester, case):
    """Two concrete sentences: earliest groundwork, most recent extension.

    Both are title-derived and cited, so nothing floats free. A scope sentence
    states the grouping choice and is explicitly tagged as a judgement.
    """
    sentences, entries = [], []
    usable = [r for r in records
              if str(r.get("year") or "").isdigit()
              and label_of(r) != "Anonymous"]
    conflicts = _surname_year_conflicts(records)
    conflict_ids = {rid for ids in conflicts.values() for rid in ids}
    usable = [r for r in usable if r["id"] not in conflict_ids]
    if not usable:
        return sentences, entries
    ordered = sorted(usable, key=lambda r: int(r["year"]))
    picks = []
    if ordered:
        picks.append(("groundwork", ordered[0]))
        picks.append(("recent extension", ordered[-1]))
    verbs = {"groundwork": "laid early groundwork on",
             "recent extension": "most recently reported"}
    for role, record in picks:
        text = "%s %s %s." % (_subject(record, conflict_ids),
                              verbs[role], _phrase_from_title(record))
        text = re.sub(r"\s+", " ", text.replace("  ", " ")).replace(" .", ".")
        score = tester.score(text, record)
        sentences.append(text)
        entries.append({
            "section": "background", "role": role, "tag": "sourced",
            "cites": [record["id"]], "sentence": text,
            "support_record": record["id"], "support_score": round(score, 3),
            "support_scope": "record title",
        })
    scope = ("The sections below group this literature by %s rather than "
             "chronology, so that competing choices can be read side by side."
             % (case.get("group_dimension") or "method route"))
    sentences.append(scope)
    entries.append({
        "section": "background", "role": "scope statement", "tag": "judgment",
        "cites": [], "sentence": scope, "support_record": None,
        "support_score": None, "support_scope": None,
    })
    return sentences, entries


def related_work_section(records, by_id, tester, grouping, conflict_ids):
    """One paragraph per group; one cited, title-derived sentence per member."""
    sentences, entries = [], []
    for group in grouping["groups"]:
        members = [by_id[rid] for rid in group["members"] if rid in by_id]
        members.sort(key=lambda r: str(r.get("year") or ""))
        sentences.append("")
        head = ("Within the %s dimension, the grouped work compares as follows."
                % group["dimension"])
        entries.append({
            "section": "related_work", "role": "group heading", "tag": "judgment",
            "cites": [], "sentence": head, "group": group["id"],
            "support_record": None, "support_score": None, "support_scope": None,
        })
        if group is grouping["groups"][0]:
            intro = ("The grouped comparison below follows one dimension per "
                     "group; members are listed oldest first.")
            entries.append({
                "section": "related_work", "role": "section intro",
                "tag": "judgment", "cites": [], "sentence": intro,
                "support_record": None, "support_score": None,
                "support_scope": None,
            })
        for record in members:
            tail = "in %s" % (record.get("container") or "").rstrip(". ") \
                if record.get("container") else ""
            text = ("%s reported on %s %s." % (
                _subject(record, conflict_ids),
                _phrase_from_title(record), tail,
            )).replace("  ", " ").replace(" .", ".")
            score = tester.score(text, record)
            sentences.append(text)
            entries.append({
                "section": "related_work", "role": "member paraphrase",
                "tag": "sourced", "cites": [record["id"]], "sentence": text,
                "group": group["id"], "support_record": record["id"],
                "support_score": round(score, 3), "support_scope":
                    "abstract" if record.get("abstract") else "title",
            })
    return sentences, entries


def gap_section(model, records, by_id, tester, grouping, max_cues=3):
    """Gap built only from limitation cues found in members' own abstracts."""
    sentences, entries = [], []
    cues = evidence.limitation_cues(model)
    # cues from the fact base frame the field-level gap
    member_ids = {rid for g in grouping["groups"] for rid in g["members"]}
    cited = []
    for cue in cues:
        for pattern, label in evidence.COMPILED:
            if pattern.search(cue["text"]):
                cited.append((label, cue))
                break
    if not cited:
        note = ("The fact base contains no explicit limitation statements; no "
                "research gap is asserted, and one must be confirmed by the authors.")
        sentences.append(note)
        entries.append({
            "section": "gap", "role": "no-gap disclaimer", "tag": "judgment",
            "cites": [], "sentence": note, "support_record": None,
            "support_score": None, "support_scope": None, "cues": [],
        })
        return sentences, entries

    lead = ("Across the routes above, the fact base itself flags recurring "
            "deficits in %d places; the ones quoted here anchor the gap this "
            "work targets." % len(cited))
    sentences.append(lead)
    entries.append({
        "section": "gap", "role": "gap lead", "tag": "judgment", "cites": [],
        "sentence": lead, "cues": [label for label, _ in cited[:max_cues]],
        "support_record": None, "support_score": None, "support_scope": None,
    })
    for label, cue in cited[:max_cues]:
        frag = _snippet(cue["text"])
        text = 'The material states it directly: "%s" %s.' % (frag, cue["locator"])
        sentences.append(text)
        entries.append({
            "section": "gap", "role": "limitation quote", "tag": "sourced",
            "cites": [], "sentence": text, "locator": cue["locator"], "cue": label,
            "support_record": None, "support_score": None, "support_scope": None,
        })
    return sentences, entries


def contribution_section(case, model, by_id):
    """Contributions come pre-bound to fact-base locators, or are refused."""
    sentences, entries = [], []
    items = case.get("contributions") or []
    if not items:
        note = ("The case supplies no contribution statements; none are invented. "
                "Contributions must be confirmed with the authors.")
        sentences.append(note)
        entries.append({
            "section": "contributions", "role": "no-contribution disclaimer",
            "tag": "judgment", "cites": [], "sentence": note,
            "evidence": [], "support_record": None, "support_score": None,
            "support_scope": None,
        })
        return sentences, entries
    for item in items:
        locs = item.get("evidence") or []
        text = "%s Evidence: %s." % (item["text"].rstrip(". "),
                                     "; ".join(locs) if locs else "none supplied")
        sentences.append(text)
        entries.append({
            "section": "contributions", "role": "contribution statement",
            "tag": "sourced" if locs else "needs_review", "cites": [],
            "sentence": text, "evidence": locs,
            "support_record": None, "support_score": None, "support_scope": None,
        })
    return sentences, entries


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------


def compose(model, records, grouping, case, style_id):
    by_id = {r["id"]: r for r in records}
    tester = evidence.ParaphraseTester(records)

    bg_s, bg_e = background_section(model, records, by_id, tester, case)
    conflicts = _surname_year_conflicts(records)
    conflict_ids = {rid for ids in conflicts.values() for rid in ids}
    rw_s, rw_e = related_work_section(records, by_id, tester, grouping, conflict_ids)
    gap_s, gap_e = gap_section(model, records, by_id, tester, grouping)
    co_s, co_e = contribution_section(case, model, by_id)

    entries = bg_e + rw_e + gap_e + co_e
    group_labels = {g["id"]: g["label"] for g in grouping["groups"]}
    # drop any sentence the honesty tag would reject
    kept, dropped = [], []
    for entry, text in zip(entries, [e["sentence"] for e in entries]):
        tag = evidence.tag_sentence(text, bool(entry["cites"]) or "locator" in entry
                                    or "evidence" in entry and entry["evidence"])
        entry["tag"] = tag
        if tag == "needs_review":
            dropped.append(entry)
        else:
            kept.append(entry)

    lines = []
    lines.append("# Introduction and Related Work (draft)")
    lines.append("")
    lines.append("## Research background")
    lines.append("")
    for entry in kept:
        if entry["section"] == "background":
            lines.append(entry["sentence"])
    lines.append("")
    lines.append("## Related work")
    lines.append("")
    for entry in kept:
        if entry["section"] != "related_work":
            continue
        if entry["role"] == "group heading":
            lines.append("")
            lines.append("### %s" % group_labels.get(entry.get("group"), ""))
            lines.append("")
            lines.append(entry["sentence"])
        else:
            lines.append(entry["sentence"])
    lines.append("")
    lines.append("## Research gap")
    lines.append("")
    for entry in kept:
        if entry["section"] == "gap":
            lines.append(entry["sentence"])
    lines.append("")
    lines.append("## Contributions")
    lines.append("")
    for entry in kept:
        if entry["section"] == "contributions":
            lines.append("- %s" % entry["sentence"])
    lines.append("")

    markdown = "\n".join(lines)
    for entry in dropped:
        entry["dropped"] = True
    return {
        "markdown": markdown,
        "entries": kept + dropped,
        "dropped": dropped,
        "groups": grouping,
    }
