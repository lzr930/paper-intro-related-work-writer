"""Attach claims to records, with the reason written down.

Two paths, because manuscripts contain two kinds of citation and they deserve
different levels of trust:

  resolve_author_year  the text names the work ("(Cheenpracha et al., 2006)").
                       That is an explicit statement by the author, so matching a
                       surname and a year is high confidence, and ambiguity is
                       reported rather than resolved by guessing.

  score_claim          the text says nothing about a source, but the sentence
                       carries a number, an attribution or a superlative. Here the
                       only evidence is lexical, so the score is a weighted
                       overlap of rare title terms with the claim, and the basis
                       lists exactly which terms matched. Nothing above the
                       threshold is inserted; the band below it becomes a question
                       for a human.

Rarity matters: idf is computed over the library, so "green" counts for little and
"chalcone" for a lot. Without that, every reference in a metrics corpus matches
every metrics sentence.
"""

import math
import re

import citelib
import manuscript

ACCEPT = 0.52
REVIEW = 0.34

# Sections that never need a citation: they are about the paper, not the field.
NON_CLAIM_SECTIONS = ("funding", "conflict", "author contribution", "acknowledg",
                      "supplementary", "publisher", "associated data", "data availability",
                      "ethics", "permission", "abbreviation")

CUE_NUMBER = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:%|percent|mg|g|kg|mL|L|mmol|mol|h|min|s|"
                        r"K|°C|C|bar|MPa|atm|ppm|m2/g|mAh|eV|nm|µm|um)\b|"
                        r"\b\d+(?:\.\d+)?\s*(?:%|fold)\b", re.I)
CUE_ATTRIBUTION = re.compile(
    r"\b(according to|reported by|reported that|has been (?:shown|reported|proposed|used)|"
    r"have been (?:shown|reported|proposed|used)|was (?:shown|reported|proposed|observed)|"
    r"were (?:shown|reported|proposed|observed)|studies (?:have|suggest)|evidence (?:suggests|shows)|"
    r"it (?:is|has been) (?:known|established)|consistent with|in line with|as described by)\b", re.I)
CUE_SUPERLATIVE = re.compile(
    r"\b(first|firstly|most (?:widely|commonly|frequently)|widely (?:used|employed|adopted)|"
    r"one of the most|gold standard|benchmark|state of the art|state-of-the-art|"
    r"to date|so far|hitherto)\b", re.I)
OWN_WORK = re.compile(
    r"\b(we|our|this (?:study|work|review|paper|mini review)|herein|in this (?:study|work|review)|"
    r"the present|discussed (?:here|below|above)|of this review)\b", re.I)
# Passive narration of the authors' own procedure: "the metrics were calculated for
# the benchmark reaction". Citing a review there would be a fabricated attribution.
OWN_PROCEDURE = re.compile(
    r"\b(?:was|were)\s+(?:selected|calculated|computed|performed|carried out|chosen|adopted|"
    r"considered|included|excluded|recalculated|compared|evaluated|retrieved|taken)\b", re.I)


def build_index(records):
    """surname index, (surname, year) index and idf over title terms."""
    by_surname, by_surname_year = {}, {}
    df = {}
    for record in records:
        for author in record.get("authors") or []:
            family = citelib.fold(author.get("family", ""))
            if not family:
                continue
            by_surname.setdefault(family, []).append(record["id"])
            if record.get("year"):
                by_surname_year.setdefault((family, record["year"]), []).append(record["id"])
        for term in set(citelib.content_tokens(record.get("title"))):
            df[term] = df.get(term, 0) + 1
    total = max(1, len(records))
    idf = {term: math.log(1.0 + total / float(count)) for term, count in df.items()}
    default = math.log(1.0 + total / 1.0)
    return {"by_surname": by_surname, "by_surname_year": by_surname_year,
            "idf": idf, "default_idf": default, "records": {r["id"]: r for r in records}}


# ---------------------------------------------------------------- author-year

YEAR_TAIL = re.compile(r"^(?P<names>.*?)[,\s]+(?P<year>1[5-9]\d{2}|20\d{2})(?P<suffix>[a-z])?$")


def parse_item(text):
    text = text.strip().strip(",").strip()
    match = YEAR_TAIL.match(text)
    if not match:
        return None
    names = re.sub(r"\s*et\s+al\.?\s*$", "", match.group("names").strip(), flags=re.I).strip()
    parts = [part.strip() for part in re.split(r"\s*(?:,|&|\band\b)\s*", names) if part.strip()]
    return {"raw": text, "names": parts, "year": int(match.group("year")),
            "suffix": match.group("suffix") or "",
            "et_al": bool(re.search(r"et\s+al", text, re.I))}


def resolve_author_year(item_text, index, context=""):
    """Return {status, records[], reason, basis}."""
    parsed = parse_item(item_text)
    if not parsed:
        return {"status": "unparsed", "records": [], "reason": "not an author-year string",
                "basis": []}
    surnames = [citelib.fold(name) for name in parsed["names"] if name]
    candidates = []
    for surname in surnames:
        candidates.extend(index["by_surname_year"].get((surname, parsed["year"]), []))
    candidates = sorted(set(candidates))
    reason = ""
    tolerance = None
    if not candidates:
        # Group author: "Organic Syntheses, 1922" is a title, not a person.
        loose = []
        for record in index["records"].values():
            if record.get("year") != parsed["year"]:
                continue
            haystack = citelib.fold(" ".join([record.get("container", ""), record.get("title", "")]))
            if all(citelib.squash(name) and citelib.squash(name) in citelib.squash(haystack)
                   for name in parsed["names"]):
                loose.append(record["id"])
        if len(loose) == 1:
            return {"status": "resolved", "records": loose, "basis":
                    [{"signal": "group_author", "matched": parsed["names"],
                      "detail": "the display name matches the container/title of the record"}],
                    "reason": "matched as a group or corporate author"}
        candidates = sorted(loose)
    if not candidates:
        # Online-first and issue years differ by one all the time; a strict match
        # turns that into a false "fabricated citation". Widen by one year, but
        # only if the surname alone is unambiguous.
        near = []
        for name in surnames:
            for (family, year), ids in index["by_surname_year"].items():
                if family == name and abs(year - parsed["year"]) <= 1:
                    near.extend(ids)
        near = sorted(set(near))
        if len(near) == 1:
            candidates = near
            tolerance = index["records"][near[0]].get("year")
            reason = ("resolved with a one-year tolerance: the record is dated %s, "
                      "the text says %d" % (tolerance, parsed["year"]))
        elif near:
            candidates = near
            reason = "several records sit within one year of the cited year"
    if not candidates:
        return {"status": "unresolved", "records": [], "reason":
                "no record in the library has this author surname and year",
                "basis": [{"signal": "surname_year", "matched": surnames + [parsed["year"]],
                           "detail": "looked up %s / %d" % (", ".join(parsed["names"]),
                                                            parsed["year"])}]}
    if len(candidates) > 1:
        scored = [(score_claim(context, index["records"][rid], index)[0], rid) for rid in candidates]
        scored.sort(reverse=True)
        if len(scored) > 1 and scored[0][0] - scored[1][0] < 0.05:
            return {"status": "ambiguous", "records": [rid for _, rid in scored],
                    "reason": "the library holds %d records with this author and year and the "
                              "context does not separate them" % len(scored),
                    "basis": [{"signal": "surname_year", "matched": surnames,
                               "detail": "candidates: %s" % ", ".join(rid for _, rid in scored)}]}
        candidates = [scored[0][1]]
        reason = "disambiguated by title overlap with the sentence"
    basis = [{"signal": "surname_year", "matched": parsed["names"] + [parsed["year"]],
              "detail": "author and year resolve to exactly one record"}]
    if tolerance:
        basis.append({"signal": "year_tolerance", "matched": [parsed["year"], tolerance],
                      "detail": "the display year and the record year differ by one"})
    return {"status": "resolved", "records": candidates,
            "reason": reason or "unique record for this author surname and year",
            "year_tolerance": tolerance, "cited_year": parsed["year"], "basis": basis}


# --------------------------------------------------------------- claim match

def claim_tokens(sentence):
    return [token for token in citelib.content_tokens(sentence) if len(token) >= 4]


def score_claim(sentence, record, index):
    """(score, basis[]) — how well the record's title terms cover the sentence."""
    idf = index["idf"]
    default = index["default_idf"]
    claim = set(claim_tokens(sentence))
    title = set(citelib.content_tokens(record.get("title")))
    if not claim or not title:
        return 0.0, []
    matched = sorted(claim & title, key=lambda term: (-idf.get(term, default), term))
    matched_weight = sum(idf.get(term, default) for term in matched)
    title_weight = sum(idf.get(term, default) for term in title)
    claim_weight = sum(idf.get(term, default) for term in claim) or 1.0
    coverage_title = matched_weight / title_weight if title_weight else 0.0
    coverage_claim = matched_weight / claim_weight
    score = 0.6 * coverage_title + 0.4 * min(1.0, coverage_claim * 1.8)

    basis = [{"signal": "title_terms", "matched": matched[:8],
              "detail": "%d of %d title terms appear in the claim (weighted %.2f)"
                        % (len(matched), len(title), matched_weight)}]

    surnames = {citelib.fold(a.get("family", "")) for a in record.get("authors") or []}
    if surnames & set(citelib.token_list(sentence)):
        score += 0.15
        basis.append({"signal": "author_named", "matched": sorted(surnames & set(citelib.token_list(sentence))),
                      "detail": "the sentence names the author"})
    if record.get("year") and str(record["year"]) in sentence:
        score += 0.05
        basis.append({"signal": "year_named", "matched": [record["year"]],
                      "detail": "the sentence contains the record's year"})
    container_terms = set(citelib.content_tokens(record.get("container")))
    if container_terms & claim:
        score += 0.05
        basis.append({"signal": "container_terms", "matched": sorted(container_terms & claim),
                      "detail": "the claim names the venue or its field"})
    return round(min(score, 1.0), 3), basis


def needs_support(sentence, section=""):
    """Whether a sentence makes a checkable claim that ought to carry a citation."""
    section_lower = (section or "").lower()
    if any(hint in section_lower for hint in NON_CLAIM_SECTIONS):
        return False, []
    cues = []
    if CUE_NUMBER.search(sentence):
        cues.append("quantity")
    if CUE_ATTRIBUTION.search(sentence):
        cues.append("attribution")
    if CUE_SUPERLATIVE.search(sentence):
        cues.append("priority")
    if len(citelib.content_tokens(sentence)) >= 12 and re.search(r"\b(is|are|was|were)\b", sentence):
        cues.append("assertion")
    if OWN_WORK.search(sentence) and "attribution" not in cues and "priority" not in cues:
        return False, cues
    if OWN_PROCEDURE.search(sentence) and "attribution" not in cues:
        return False, cues
    if not cues:
        return False, []
    # A bare assertion in a methods/results section is usually this paper's work.
    if cues == ["assertion"] and re.search(r"\b(method|results?|experiment)\b", section_lower):
        return False, cues
    return True, cues


def propose(model, records, index, threshold=ACCEPT):
    """Every uncited claim sentence gets its best candidates, scored."""
    proposals = []
    for block in model["blocks"]:
        if block["kind"] not in ("paragraph", "list_item"):
            continue
        for sentence in block["sentences"]:
            cited = bool(manuscript.find_citations(sentence["text"]))
            if cited:
                continue
            wanted, cues = needs_support(sentence["text"], block["section"])
            if not wanted:
                continue
            ranked = []
            for record in records:
                value, basis = score_claim(sentence["text"], record, index)
                if value > 0.05:
                    ranked.append((value, record["id"], basis))
            ranked.sort(key=lambda row: (-row[0], row[1]))
            if not ranked:
                continue
            best = ranked[0]
            proposals.append({
                "sid": sentence["sid"],
                "block_id": block["block_id"],
                "sentence": sentence["text"],
                "cues": cues,
                "best": best[1],
                "score": best[0],
                "basis": best[2],
                "alternatives": [{"record_id": rid, "score": value} for value, rid, _ in ranked[1:4]],
                "decision": "accept" if best[0] >= threshold else (
                    "review" if best[0] >= REVIEW else "reject"),
            })
    return proposals
