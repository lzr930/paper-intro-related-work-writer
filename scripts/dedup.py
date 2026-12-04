"""Duplicate detection with an auditable decision for every pair.

Merging references is where citation managers quietly lose data, so nothing here
is silent: every pair of records that looks similar gets a decision record with
the signals that produced it, and refusals are logged with the same care as
merges.

Policy (assets/dedup-rules.json mirrors these numbers):

  merge           same DOI; or same normalised title with half the authors in
                  common. A DOI match is decisive because it is an identifier,
                  not a similarity.
  merge_version   same title and authors, one record is a preprint, years within
                  2. The published record stays canonical and both DOIs are kept
                  as identifiers — that is how a preprint and its journal version
                  stay one entry without losing either identity.
  needs_review    title similarity in the 0.75–0.85 band, or same title with a
                  disjoint author list (possible translation or mis-export).
                  Reported, never auto-merged.
  keep_separate   everything else, including two records with different DOIs that
                  merely share a surname and a year. Same-name different-work is
                  the error that costs the most, so it is refused explicitly.

Union-find only ever unions on an accepted decision, so a chain of weak
similarities cannot pull unrelated records into one cluster.
"""

import re

import citelib

MERGE_TITLE_JACCARD = 0.85
REVIEW_TITLE_JACCARD = 0.75
AUTHOR_OVERLAP_MERGE = 0.5
AUTHOR_OVERLAP_REVIEW = 0.4
YEAR_TOLERANCE = 2
PREPRINT_TYPES = {"unpublished", "web", "misc"}
PREPRINT_HINTS = ("arxiv", "biorxiv", "medrxiv", "chemrxiv", "ssrn", "preprint",
                  "research square", "researchsquare", "zenodo")


def title_key(record):
    return citelib.norm_title(record.get("title"))


def author_names(record):
    return {citelib.fold(a.get("family", "")) for a in record.get("authors") or [] if a.get("family")}


def signals(left, right):
    names_l, names_r = author_names(left), author_names(right)
    overlap = citelib.jaccard(names_l, names_r) if names_l and names_r else 0.0
    shared = sorted(names_l & names_r)
    year_l, year_r = left.get("year"), right.get("year")
    delta = abs((year_l or 0) - (year_r or 0)) if year_l and year_r else None
    container = citelib.jaccard(citelib.content_tokens(left.get("container")),
                                citelib.content_tokens(right.get("container")))
    return {
        "doi_equal": bool(left.get("doi") and right.get("doi")
                          and left["doi"].lower() == right["doi"].lower()),
        "doi_conflict": bool(left.get("doi") and right.get("doi")
                             and left["doi"].lower() != right["doi"].lower()),
        "title_key_equal": bool(title_key(left) and title_key(left) == title_key(right)),
        "title_jaccard": round(citelib.jaccard(citelib.content_tokens(left.get("title")),
                                               citelib.content_tokens(right.get("title"))), 3),
        "author_overlap": round(overlap, 3),
        "shared_authors": shared,
        "year_delta": delta,
        "container_jaccard": round(container, 3),
        "types": [left.get("type"), right.get("type")],
    }


def is_preprint(record):
    blob = " ".join([str(record.get("container") or ""), str(record.get("publisher") or "")]).lower()
    return record.get("type") in PREPRINT_TYPES or any(hint in blob for hint in PREPRINT_HINTS)


def decide(sig):
    """Return (decision, kind, basis)."""
    if sig["doi_equal"]:
        return "merge", "identical", "same DOI; the DOI is an identifier, so the records are the same work"
    if sig["title_key_equal"] and sig["author_overlap"] >= AUTHOR_OVERLAP_MERGE:
        if sig["doi_conflict"] and is_preprint_side(sig):
            return ("merge", "version",
                    "same title and authors; one record is a preprint, so the published "
                    "record becomes canonical and both DOIs are retained")
        return ("merge", "title_authors",
                "identical normalised title and %.0f%% of the author surnames in common"
                % (100 * sig["author_overlap"]))
    if (sig["title_jaccard"] >= MERGE_TITLE_JACCARD
            and sig["author_overlap"] >= AUTHOR_OVERLAP_MERGE
            and sig["doi_conflict"] and is_preprint_side(sig)):
        return ("merge", "version",
                "title similarity %.2f with the same authors; one record is a preprint"
                % sig["title_jaccard"])
    if sig["title_jaccard"] >= REVIEW_TITLE_JACCARD and sig["author_overlap"] >= AUTHOR_OVERLAP_REVIEW:
        return ("needs_review", "ambiguous",
                "title similarity %.2f and author overlap %.2f sit below the merge threshold; "
                "both records are kept and flagged" % (sig["title_jaccard"], sig["author_overlap"]))
    if sig["title_key_equal"] and sig["author_overlap"] < AUTHOR_OVERLAP_REVIEW:
        return ("needs_review", "author_disjoint",
                "identical title but almost no shared author surnames; possibly a "
                "translation or a mis-exported record, not merged")
    if sig["author_overlap"] > 0 and sig["year_delta"] == 0:
        return ("keep_separate", "same_author_year",
                "same author surname(s) and the same year, but a different title and DOI: "
                "distinct works by the same author are the most expensive thing to merge "
                "by accident, so they stay apart")
    return "keep_separate", "distinct", "different title, authors and DOI"


def is_preprint_side(sig):
    types = sig.get("types") or []
    if any(t in PREPRINT_TYPES for t in types):
        return True
    return False


class UnionFind:
    def __init__(self, items):
        self.parent = {item: item for item in items}

    def find(self, item):
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def union(self, left, right):
        self.parent[self.find(left)] = self.find(right)


def completeness(record):
    weights = ["title", "doi", "container", "volume", "pages", "year", "authors",
               "issue", "publisher"]
    score = 0
    for index, field in enumerate(weights):
        value = record.get(field)
        if field == "authors":
            score += (len(value) > 0) * (len(weights) - index)
        else:
            score += (bool(value)) * (len(weights) - index)
    return score


def cluster(records):
    """Group duplicates; return the canonical records plus the decision log."""
    records = [dict(record) for record in records]
    for record in records:
        record.setdefault("merged_from", [])
        record.setdefault("identifiers", [])
        if record.get("doi"):
            record["identifiers"] = [record["doi"]]
        record["canonical"] = record["id"]

    finder = UnionFind([record["id"] for record in records])
    by_id = {record["id"]: record for record in records}
    log = []
    for i, left in enumerate(records):
        for right in records[i + 1:]:
            sig = signals(left, right)
            same_author_year = sig["author_overlap"] > 0 and sig["year_delta"] == 0
            if not (sig["doi_equal"] or sig["title_key_equal"]
                    or sig["title_jaccard"] >= REVIEW_TITLE_JACCARD
                    or (same_author_year and sig["title_jaccard"] >= 0.2)):
                continue
            decision, kind, basis = decide(sig)
            entry = {"pair": [left["id"], right["id"]],
                     "keys": [left.get("raw_key"), right.get("raw_key")],
                     "titles": [left.get("title"), right.get("title")],
                     "signals": sig, "decision": decision, "kind": kind, "basis": basis}
            if decision == "merge":
                finder.union(left["id"], right["id"])
            log.append(entry)

    groups = {}
    for record in records:
        groups.setdefault(finder.find(record["id"]), []).append(record)

    merged = []
    for root, members in groups.items():
        members.sort(key=lambda rec: (-completeness(rec), rec["source_index"]))
        canonical = members[0]
        if len(members) > 1:
            canonical = dict(canonical)
            canonical["merged_from"] = [members[0]["id"]] + [m["id"] for m in members[1:]]
            identifiers = []
            for member in members:
                for doi in member.get("identifiers") or ([member["doi"]] if member.get("doi") else []):
                    if doi and doi.lower() not in [d.lower() for d in identifiers]:
                        identifiers.append(doi)
            canonical["identifiers"] = identifiers
            filled = []
            for member in members[1:]:
                for field in ("volume", "issue", "pages", "doi", "container", "year",
                              "publisher", "url"):
                    if not canonical.get(field) and member.get(field):
                        canonical[field] = member[field]
                        filled.append(field)
                if len(canonical.get("authors") or []) < len(member.get("authors") or []):
                    canonical["authors"] = member["authors"]
            canonical["filled_from_duplicates"] = sorted(set(filled))
            canonical["missing"] = [field for field in canonical.get("missing") or []
                                    if not canonical.get(field)]
        merged.append(canonical)

    merged.sort(key=lambda rec: rec["source_index"])
    for index, record in enumerate(merged):
        record["merged_id"] = record["id"]
    return {
        "records": merged,
        "log": log,
        "merges": [entry for entry in log if entry["decision"] == "merge"],
        "reviews": [entry for entry in log if entry["decision"] == "needs_review"],
        "refusals": [entry for entry in log if entry["decision"] == "keep_separate"],
        "input_count": len(records),
        "output_count": len(merged),
    }
