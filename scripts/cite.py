"""Turn resolved matches into one citation plan, and derive the numbering.

The important property of this module is that **the number a citation carries is
never stored**. It is computed from the order in which records first appear in the
rendered document, every time the document is rendered. Insert a sentence at the
top, delete a paragraph, move a section: the numbers and the list both come out of
the same walk, so they cannot drift apart. A number is a view, not a field.

The plan is also where honesty lives. A slot is `resolved` only when every item in
it resolved to a record. Otherwise the slot keeps the text it had, is marked
`needs_review`, and its items carry the reason. Nothing is dropped silently, and
nothing is invented to fill a gap.
"""

import citelib
import manuscript as manuscript_mod
import match as match_mod


def build(model, records, index, proposals=None, style_system="numeric"):
    """Return the citation plan for one manuscript."""
    by_id = {record["id"]: record for record in records}
    slots = []
    for block in model["blocks"]:
        if block["kind"] in ("front", "table", "caption"):
            # Captions and tables can carry citations, but placing one there for a
            # body claim is exactly the failure this skill exists to avoid, so they
            # are read but never used as an insertion target.
            citations = manuscript_mod.find_citations(block["text"]) if block["kind"] == "caption" else []
        else:
            citations = manuscript_mod.find_citations(block["text"])
        for citation in citations:
            slot = build_slot(block, citation, index, by_id)
            slots.append(slot)

    inserted = []
    for proposal in proposals or []:
        if proposal["decision"] != "accept":
            continue
        block = next((b for b in model["blocks"] if b["block_id"] == proposal["block_id"]), None)
        sentence = next((s for s in block["sentences"] if s["sid"] == proposal["sid"]), None) if block else None
        if not block or not sentence:
            continue
        position = insertion_point(block["text"], sentence, block["offset"][0])
        slot = {
            "slot_id": "c%03d" % (len(slots) + 1),
            "kind": "inserted",
            "block_id": block["block_id"],
            "sid": sentence["sid"],
            "span": [position - block["offset"][0]] * 2,
            "absolute": [position, position],
            "items": [{"text": "", "status": "resolved", "record_id": proposal["best"],
                       "score": proposal["score"], "basis": proposal["basis"]}],
            "records": [proposal["best"]],
            "status": "resolved",
            "inserted": True,
            "cues": proposal["cues"],
        }
        slots.append(slot)
        inserted.append(slot)

    slots = merge_adjacent(slots)
    slots.sort(key=lambda slot: slot["absolute"][0])
    for index_, slot in enumerate(slots):
        slot["slot_id"] = "c%03d" % (index_ + 1)

    numbering = number(slots, by_id, style_system)
    unresolved = [item for slot in slots for item in slot["items"]
                  if item["status"] != "resolved"]
    for slot in slots:
        if any(item["status"] == "ambiguous" for item in slot["items"]):
            slot["status"] = "needs_review"
        elif any(item["status"] == "unresolved" for item in slot["items"]):
            slot["status"] = "needs_review"
    return {
        "slots": slots,
        "numbering": numbering,
        "inserted": inserted,
        "unresolved": unresolved,
        "stats": {
            "slots": len(slots),
            "inserted": len(inserted),
            "resolved_items": sum(1 for slot in slots for item in slot["items"]
                                  if item["status"] == "resolved"),
            "unresolved_items": len(unresolved),
            "slots_needing_review": sum(1 for slot in slots if slot["status"] == "needs_review"),
        },
    }


def merge_adjacent(slots, gap=2):
    """Two markers with nothing between them are one marker: "[4][7]" is "[4,7]"."""
    slots = sorted(slots, key=lambda slot: (slot["absolute"][0], slot["absolute"][1]))
    merged = []
    for slot in slots:
        if merged:
            previous = merged[-1]
            same_block = previous["block_id"] == slot["block_id"]
            touching = slot["absolute"][0] - previous["absolute"][1] <= gap
            if same_block and touching and "?" not in previous["records"]:
                previous["items"] = previous["items"] + slot["items"]
                previous["records"] = previous["records"] + [r for r in slot["records"]
                                                             if r not in previous["records"]]
                previous["absolute"] = [previous["absolute"][0],
                                        max(previous["absolute"][1], slot["absolute"][1])]
                previous["span"] = [previous["span"][0],
                                    max(previous["span"][1], slot["span"][1])]
                if slot["inserted"]:
                    previous["inserted"] = previous["inserted"]
                if any(item["status"] != "resolved" for item in previous["items"]):
                    previous["status"] = "needs_review"
                continue
        merged.append(dict(slot))
    return merged


def build_slot(block, citation, index, by_id):
    base = block["offset"][0]
    slot = {
        "slot_id": "",
        "kind": citation["kind"],
        "block_id": block["block_id"],
        "sid": sentence_id(block, base + citation["start"]),
        "span": [citation["start"], citation["end"]],
        "absolute": [base + citation["start"], base + citation["end"]],
        "items": [],
        "records": [],
        "status": "resolved",
        "inserted": False,
    }
    if citation["kind"] == "author_year":
        for item in citation["items"]:
            result = match_mod.resolve_author_year(item, index, block["text"])
            slot["items"].append({
                "text": item, "status": result["status"],
                "record_id": (result["records"] or [None])[0],
                "candidates": result["records"] if result["status"] == "ambiguous" else [],
                "basis": result.get("basis", []),
                "reason": result.get("reason", ""),
                "year_tolerance": result.get("year_tolerance"),
                "cited_year": result.get("cited_year"),
            })
    elif citation["kind"] == "keyed":
        for key in citation["keys"]:
            hit = [record for record in index["records"].values()
                   if citelib.fold(record.get("raw_key")) == citelib.fold(key)]
            slot["items"].append({
                "text": key, "status": "resolved" if len(hit) == 1 else "unresolved",
                "record_id": hit[0]["id"] if len(hit) == 1 else None,
                "basis": [{"signal": "citation_key", "matched": [key],
                           "detail": "BibTeX key lookup"}],
                "reason": "" if len(hit) == 1 else "no single record carries this key",
            })
    else:  # numeric
        mapping = number_mapping(by_id, index)
        for number in citation["numbers"]:
            record_id = mapping.get(number)
            slot["items"].append({
                "text": "[%d]" % number,
                "status": "resolved" if record_id else "unresolved",
                "record_id": record_id,
                "basis": [{"signal": "existing_number", "matched": [number],
                           "detail": "number %d maps through the manuscript's own list" % number}],
                "reason": "" if record_id else
                          "the manuscript has no reference list to map number %d" % number,
            })
    for item in slot["items"]:
        if item.get("record_id") and item["record_id"] not in slot["records"]:
            slot["records"].append(item["record_id"])
    if any(item["status"] != "resolved" for item in slot["items"]):
        slot["status"] = "needs_review"
    return slot


def sentence_id(block, position):
    for sentence in block["sentences"]:
        if sentence["offset"][0] <= position <= sentence["offset"][1]:
            return sentence["sid"]
    return block["sentences"][-1]["sid"] if block["sentences"] else ""


def insertion_point(block_text, sentence, block_start):
    """Just before the sentence's terminal punctuation, after any closing quote."""
    text = block_text
    end = sentence["offset"][1] - block_start
    start = sentence["offset"][0] - block_start
    pos = max(end, start)
    pos = min(pos, len(text))
    while pos > start and text[pos - 1] in "\"')]\u2019\u201d":
        pos -= 1
    while pos > start and text[pos - 1] in ".!?;:":
        pos -= 1
    if pos > start and text[pos - 1] == " ":
        pos -= 1
    return block_start + pos


def number_mapping(by_id, index):
    """Existing [n] markers -> records, via the manuscript's own list order.

    The list order is recoverable from the model only when a bibliography was
    supplied; otherwise the numbers stay unresolved rather than being guessed.
    """
    mapping = {}
    for position, entry in enumerate(index.get("existing_entries") or []):
        record_id = entry.get("record_id")
        if record_id:
            mapping[entry.get("number") or (position + 1)] = record_id
    return mapping


def number(slots, by_id, system):
    """Order records by first appearance (numeric) or by author (author-date)."""
    order = []
    for slot in slots:
        for record_id in slot["records"]:
            if record_id not in order:
                order.append(record_id)
    if system != "numeric":
        order.sort(key=lambda rid: sort_key(by_id.get(rid, {})))
    numbers = {record_id: index + 1 for index, record_id in enumerate(order)}
    return {"system": system, "order": order, "numbers": numbers}


def sort_key(record):
    authors = record.get("authors") or []
    first = citelib.fold(authors[0]["family"]) if authors else "zzz"
    return (first, record.get("year") or 9999, citelib.norm_title(record.get("title")))


def unsupported_claims(model, records, index, threshold=0.35):
    """Uncited sentences the library could plausibly support, reported not inserted."""
    out = []
    for block in model["blocks"]:
        if block["kind"] not in ("paragraph", "list_item"):
            continue
        for sentence in block["sentences"]:
            if manuscript_mod.find_citations(sentence["text"]):
                continue
            best = (0.0, None, [])
            for record in records:
                value, basis = match_mod.score_claim(sentence["text"], record, index)
                if value > best[0]:
                    best = (value, record["id"], basis)
            if best[0] >= threshold:
                out.append({"sid": sentence["sid"], "block_id": block["block_id"],
                            "sentence": sentence["text"], "best": best[1],
                            "score": best[0], "basis": best[2],
                            "status": "candidate_not_inserted"})
    return out
