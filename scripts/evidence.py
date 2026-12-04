"""Evidence extraction for the intro/related-work writer.

The writer must never assert anything the material does not carry. Everything
it later says about a record comes from the record's own metadata (title,
authors, year, container) or, when present, its abstract; everything it says
about the field comes from the fact-base manuscript, sentence by sentence,
with a locator. This module collects those pieces:

- ``sentence_index``  -- flat sentence list over the parsed fact base.
- ``sent_support``    -- idf-weighted coverage of a drafted sentence against a
                         record's title/abstract (the paraphrase-fidelity test).
- ``fact_numbers``    -- numeric facts in the fact base, with locators, for
                         background sentences that carry a number.
- ``limitation_cues`` -- hedge+deficit patterns ("however", "remains", "only
                         evaluated", "limited to") with sentence locators; the
                         research gap must be built from these, not invented.
- ``tag_sentence``    -- the honesty tag for every drafted sentence:
                         ``sourced`` (carries a citation), ``judgment``
                         (author judgement, explicitly marked) or ``needs_review``.
"""

import re

import citelib

# ---------------------------------------------------------------------------
# Sentence index over the fact base
# ---------------------------------------------------------------------------


def sentence_index(model):
    """Flat [(block_id, sid, text, locator)] for every body sentence."""
    rows = []
    for block in model["blocks"]:
        if block.get("kind") in ("front", "fence"):
            continue
        for sentence in block["sentences"]:
            locator = citelib.make_locator(model["source_id"], block["block_id"],
                                           sentence["offset"])
            rows.append({
                "block_id": block["block_id"],
                "sid": sentence["sid"],
                "text": sentence["text"],
                "locator": locator,
                "offset": sentence["offset"],
            })
    return rows


# ---------------------------------------------------------------------------
# Coverage: does a drafted paraphrase stay inside the record's own words?
# ---------------------------------------------------------------------------


def _tokens(text):
    return citelib.content_tokens(text)


def _idf(rows):
    total = len(rows) or 1
    counts = {}
    for text in rows:
        for token in set(_tokens(text)):
            counts[token] = counts.get(token, 0) + 1
    return {token: 1.0 + total / (1 + hits) for token, hits in counts.items()}


def coverage(sentence, reference, weights):
    """idf-weighted overlap of the drafted sentence with one reference text."""
    sent = set(_tokens(sentence))
    ref = set(_tokens(reference))
    if not sent:
        return 0.0
    hit = sum(weights.get(token, 1.0) for token in sent & ref)
    whole = sum(weights.get(token, 1.0) for token in sent)
    return hit / whole if whole else 0.0


def record_text(record):
    parts = [record.get("title") or ""]
    if record.get("abstract"):
        parts.append(record["abstract"])
    return " ".join(parts)


class ParaphraseTester:
    """Scores drafted sentences about a record against that record's words."""

    def __init__(self, records):
        self.rows = [record_text(record) for record in records]
        self.weights = _idf(self.rows)

    def score(self, sentence, record):
        return coverage(sentence, record_text(record), self.weights)

    def best(self, sentence, records):
        scored = [(self.score(sentence, record), record) for record in records]
        scored.sort(key=lambda pair: -pair[0])
        return scored[0] if scored else (0.0, None)


# ---------------------------------------------------------------------------
# Numeric facts in the fact base
# ---------------------------------------------------------------------------

NUMBER = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(%|g|mg|mL|min|kJ|mol|\u00b0C)")


def fact_numbers(model):
    """[(value, unit, sentence_text, locator)] for quantitative claims."""
    facts = []
    for row in sentence_index(model):
        for value, unit in NUMBER.findall(row["text"]):
            facts.append({
                "value": value, "unit": unit,
                "text": row["text"], "locator": row["locator"],
            })
    return facts


# ---------------------------------------------------------------------------
# Limitation cues: the only honest raw material for a research gap
# ---------------------------------------------------------------------------

CUE_PATTERNS = [
    (r"\bhowever\b", "however"),
    (r"\bremains?\b", "remains"),
    (r"\blimited to\b", "limited to"),
    (r"\blimitation", "limitation"),
    (r"\bonly (?:evaluated|applied|tested|examined|demonstrated|focused)\b", "narrow scope"),
    (r"\bfew (?:studies|works|reports)\b", "few studies"),
    (r"\bno (?:study|work|report|consensus|standard)\b", "absence"),
    (r"\black(?:s|ed)?\b", "lack"),
    (r"\bchalleng(?:e|es|ing)\b", "challenge"),
    (r"\bdifficult(?:y|ies)?\b", "difficulty"),
    (r"\bhas not (?:been|yet)\b", "not yet done"),
    (r"\bunclear\b", "unclear"),
    (r"\bunresolved\b", "unresolved"),
    (r"\bdata (?:are|is|remain) (?:scarce|sparse|limited)\b", "scarce data"),
    (r"\bfurther (?:work|studies|research)\b", "further work"),
]

COMPILED = [(re.compile(pattern, re.IGNORECASE), label) for pattern, label in CUE_PATTERNS]


def limitation_cues(model):
    """[{cue, text, locator, sid, block_id}] for gap derivation."""
    out = []
    for row in sentence_index(model):
        found = []
        for pattern, label in COMPILED:
            if pattern.search(row["text"]):
                found.append(label)
        if found:
            out.append({
                "cues": sorted(set(found)),
                "text": row["text"],
                "locator": row["locator"],
                "block_id": row["block_id"],
                "sid": row["sid"],
            })
    return out


# ---------------------------------------------------------------------------
# Honesty tag for drafted sentences
# ---------------------------------------------------------------------------

HEDGES = re.compile(
    r"\b(?:may|might|could|appears?|seems?|suggests?|likely|possibly|"
    r"in the authors'? (?:view|judgement|judgment)|to our knowledge)\b", re.IGNORECASE)

ASSERTIVE = re.compile(
    r"\b(?:demonstrates?|shows?|proves?|establishes?|achieves?|improves?|"
    r"outperforms?|solves?|first|novel|significantly)\b", re.IGNORECASE)


def tag_sentence(text, has_citation):
    """'sourced' | 'judgment' | 'needs_review'.

    An assertive sentence without a citation and without a hedge can only be
    labelled a judgement if the writer marks it as one; otherwise it must go
    to review instead of entering the draft.
    """
    if has_citation:
        return "sourced"
    if HEDGES.search(text):
        return "judgment"
    if ASSERTIVE.search(text):
        return "needs_review"
    return "judgment"
