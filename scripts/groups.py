"""Grouping related work into comparable routes.

"分得清" demands that related work be organised by problem, method route or
evaluation setting -- and compared along the *same* dimension -- rather than
listed paper by paper. Two modes:

- ``explicit``: the case config supplies route definitions (label + keyword
  regexes over title/abstract). Deterministic and reviewable.
- ``derived``: no config. Records are clustered on their strongest shared
  idf tokens; each cluster label is those tokens. Every cluster still carries
  the same comparison table, so the grouping is honest even when derived.
"""

import re

import citelib


def _haystack(record):
    parts = [record.get("title") or "", record.get("container") or ""]
    if record.get("abstract"):
        parts.append(record["abstract"][:800])
    return citelib.fold(" ".join(parts))


def explicit_groups(records, route_specs):
    """route_specs: [{id, label, dimension, any_of: [regex, ...]}].

    Each record is assigned to the FIRST route whose pattern matches its
    title/abstract -- routes never overlap, so group sizes sum to the record
    count and the comparison table partitions the literature.
    """
    patterns = [(spec, [re.compile(p, re.IGNORECASE)
                        for p in spec.get("any_of", [])])
                for spec in route_specs]
    buckets = {spec["id"]: [] for spec, _ in patterns}
    for record in records:
        haystack = _haystack(record)
        for spec, pats in patterns:
            if any(p.search(haystack) for p in pats):
                buckets[spec["id"]].append(record["id"])
                break
    groups = []
    for spec, _ in patterns:
        if buckets[spec["id"]]:
            groups.append({
                "id": spec["id"],
                "label": spec.get("label", spec["id"]),
                "dimension": spec.get("dimension", "method route"),
                "members": buckets[spec["id"]],
            })
    return groups


def derived_groups(records, min_shared=2, min_members=2):
    """Cluster on shared idf-heavy title tokens; largest pair first."""
    tokens = {r["id"]: set(citelib.content_tokens(r.get("title") or ""))
              for r in records}
    weights = {}
    for toks in tokens.values():
        for token in toks:
            weights[token] = weights.get(token, 0) + 1
    idf = {t: 1.0 + len(records) / (1 + c - 1) for t, c in weights.items()}

    pairs = []
    ids = [r["id"] for r in records]
    for i, left in enumerate(ids):
        for right in ids[i + 1:]:
            shared = tokens[left] & tokens[right]
            strength = sum(idf.get(t, 1.0) for t in shared)
            if len(shared) >= min_shared and strength > 0:
                pairs.append((strength, left, right, shared))
    pairs.sort(key=lambda p: -p[0])

    assigned = {}
    groups = []
    used = set()
    for strength, left, right, shared in pairs:
        if left in used or right in used:
            continue
        key = tuple(sorted(shared))[:4]
        label = " ".join(key)
        members = [left, right]
        # absorb further records sharing >= half of the label tokens
        for rid in ids:
            if rid in (left, right) or rid in used:
                continue
            overlap = tokens[rid] & set(key)
            if len(overlap) >= max(1, len(key) // 2):
                members.append(rid)
        group = {"id": "grp-%d" % (len(groups) + 1), "label": label,
                 "dimension": "shared technical terms", "members": members}
        groups.append(group)
        used.update(members)
        if len(groups) >= 6:
            break
    return groups


def group_records(records, route_specs=None):
    if route_specs:
        groups = explicit_groups(records, route_specs)
    else:
        groups = derived_groups(records)
    covered = {rid for g in groups for rid in g["members"]}
    leftover = [r["id"] for r in records if r["id"] not in covered]
    return {"groups": groups, "ungrouped": leftover}


# ---------------------------------------------------------------------------
# Comparison table: every group described along the same dimensions
# ---------------------------------------------------------------------------

METHOD_VERBS = re.compile(
    r"\b(?:synthesis|synthes[ise|iz]|preparation|evaluation|assay|screening|"
    r"analysis|review|metric|catalys[ie|z]|solvent|microwave|mechanochem|"
    r"extraction|coupling|condensation|calculation|model)\b", re.IGNORECASE)


def compare(records, by_id, tester):
    """One row per group: members, method terms, scope words, limitation cues.

    The limitation column only quotes cue phrases found in the members' own
    abstracts/titles -- it never invents a weakness.
    """
    import evidence
    rows = []
    for group in records["groups"]:
        members = [by_id[rid] for rid in group["members"] if rid in by_id]
        method_terms = sorted({t for m in members
                               for t in set(citelib.content_tokens(m.get("title") or ""))
                               if METHOD_VERBS.search(t)})[:6]
        limitations = []
        for member in members:
            text = evidence.record_text(member)
            for pattern, label in evidence.COMPILED:
                if pattern.search(text):
                    limitations.append({"member": member["id"], "cue": label})
                    break
        rows.append({
            "group": group["id"],
            "label": group["label"],
            "dimension": group["dimension"],
            "members": group["members"],
            "method_terms": method_terms,
            "n": len(members),
            "limitation_cues": limitations,
        })
    return rows
