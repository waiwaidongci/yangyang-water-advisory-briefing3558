"""Search effective, audience-scoped evidence and explain the business decision."""

import re
import unicodedata

from . import jurisdictions, notices, service_points
from .notices import identifier, integer, label


def normalized(value):
    return "".join(character for character in unicodedata.normalize("NFKD", value).casefold()
                   if not unicodedata.combining(character))


def terms(value):
    return set(re.findall(r"[^\W_]+", normalized(value), re.UNICODE))


def enum(value, options, field):
    if not isinstance(value, str) or value not in options:
        raise ValueError(f"Unknown {field}")
    return value


def identifiers(value, field, limit=32):
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError(f"{field} must be an array of at most {limit} identifiers")
    items = [identifier(item) for item in value]
    if len(set(items)) != len(items):
        raise ValueError(f"{field} contains duplicates")
    return items


def request(data):
    desk = identifier(data["desk"])
    at = integer(data["at"], "at")
    raw_query = data["query"]
    if not isinstance(raw_query, dict):
        raise ValueError("query must be a JSON object")
    return desk, at, parse_query(raw_query)


def retrieval(db, desk, at, query):
    policy = jurisdictions.effective(db, desk, at)
    entries = notices.eligible(db, policy["audiences"], at)
    matches, report = evaluate_located(db, entries, query, at)
    return {
        "desk": desk,
        "policy_revision": policy["revision"],
        "source_generation": notices.current_generation(db),
        "report": report,
        "citations": [notices.citation(item) for item in matches],
    }


def evaluate_located(db, entries, query, at):
    """Evaluate the request at each possible current location of the premise.

    A door number read off an old bill may now belong to a different service
    point.  A bill date pins the point that owned the number then; a verified
    meter number pins the point itself; without either, every point that has
    owned the number is possible.  Evidence from a single alternative is only
    used when every alternative yields the same decision and the same
    citations.
    """
    if not query["topics"]:
        return [], {"status": "clarify", "topics": [], "briefing": []}
    plan = service_points.candidates_for(db, query, at)
    if not plan:
        return [], {"status": "unknown", "briefing": [],
                    "unconfirmed": sorted(query["topics"])}
    outcomes = []
    for candidate in plan:
        local = {**query, "district": candidate["district"],
                 "street": candidate["street"], "number": candidate["number"]}
        outcomes.append(evaluate(entries, local))
    matches, report = outcomes[0]
    citations = [notices.citation(item) for item in matches]
    for other_matches, other_report in outcomes[1:]:
        if other_report != report or [notices.citation(item) for item in other_matches] != citations:
            return [], {"status": "conflict", "briefing": [],
                        "unconfirmed": sorted(query["topics"])}
    return matches, report


def search(db, data):
    desk, at, query = request(data)
    result = retrieval(db, desk, at, query)
    result["query"] = query
    return result


def search_explain(db, data):
    result = search(db, data)
    return {
        "desk": result["desk"],
        "policy_revision": result["policy_revision"],
        "sources_used": [item["id"] for item in result["citations"]],
        "decision": result["report"].get("status"),
    }

from math import isfinite

LANGUAGES = {"en", "es", "fr"}
TOPICS = {
    "boil": ("boil", "hervir", "bouillir", "cooking", "coccion"),
    "pressure": ("pressure", "presion", "pression", "flow"),
    "tested": ("test", "analysis", "potable", "controle"),
}
SEVERITY = ("notice", "watch", "restriction")
STREET = re.compile(r"[0-9]{1,5}[a-z]?\s+[a-z0-9 .'-]{2,90}\Z")


def zone(value):
    value = normalized(label(value, 96))
    return re.sub(r"[^a-z0-9]+", "-", value).strip("-")


def location(value):
    value = normalized(label(value, 110))
    if not STREET.fullmatch(value):
        raise ValueError("Use a street number followed by a street name")
    number, name = value.split(" ", 1)
    return int(number.rstrip("abcdefghijklmnopqrstuvwxyz")), zone(name)


def parse_record(value):
    target = enum(value["topic"], TOPICS, "advisory topic")
    translations = value["translations"]
    if not isinstance(translations, dict) or not translations:
        raise ValueError("Advisories must include an approved translation")
    translated = {enum(key, LANGUAGES, "language"): label(text, 500)
                  for key, text in translations.items()}
    region = zone(value["district"])
    street = zone(value["street"])
    if not region or not street:
        raise ValueError("A district and street are required")
    start = integer(value.get("start", 0), "start", 0, 99999)
    stop = integer(value.get("stop", 99999), "stop", start, 99999)
    severity = enum(value["severity"], SEVERITY, "severity")
    confidence = value.get("confidence", 1.0)
    if type(confidence) not in {int, float} or not isfinite(confidence) or not 0 <= confidence <= 1:
        raise ValueError("Confidence must be a finite probability")
    return {"district": region, "street": street, "start": start, "stop": stop,
            "severity": severity, "translations": translated, "topic": target,
            "confidence": confidence}


def requested_topics(text):
    supplied = terms(text)
    return sorted(topic for topic, aliases in TOPICS.items() if supplied & set(aliases))


def parse_query(value):
    # Persist both exact geometry and resolved intent for replay.
    if {"number", "street", "topics"} <= value.keys():
        raise ValueError("Supply an address and natural language request")
    number, street = location(value["address"])
    desired = requested_topics(label(value["question"], 250))
    district = zone(value["district"])
    if not district:
        raise ValueError("District must include letters or numbers")
    bill_date = value.get("bill_date")
    if bill_date is not None:
        bill_date = integer(bill_date, "bill_date")
    meter = value.get("meter")
    if meter is not None:
        meter = service_points.meter_id(meter)
    return {"number": number, "street": street, "district": district, "topics": desired,
            "language": enum(value.get("language", "en"), LANGUAGES, "language"),
            "bill_date": bill_date, "meter": meter}


def encompasses(detail, query):
    return (detail["district"] == query["district"] and detail["street"] == query["street"]
            and detail["start"] <= query["number"] <= detail["stop"])


def rank(choices, language):
    return sorted(choices, key=lambda item: (
        -SEVERITY.index(item["details"]["severity"]),
        item["details"]["stop"] - item["details"]["start"],
        -item["details"]["confidence"],
        language not in item["details"]["translations"],
        -item["version"],
        item["source"],
    ))


def select_language(available, preferred):
    if preferred in available:
        return preferred
    if "en" in available:
        return "en"
    return min(available)


def evaluate(entries, query):
    if not query["topics"]:
        return [], {"status": "clarify", "topics": [], "briefing": []}
    picked = []
    cards = []
    for topic in query["topics"]:
        choices = [row for row in entries if encompasses(row["details"], query)
                   and row["details"]["topic"] == topic]
        if not choices:
            continue
        winner, *_ = rank(choices, query["language"])
        data = winner["details"]
        lang = select_language(data["translations"], query["language"])
        picked.append(winner)
        cards.append({"topic": topic, "severity": data["severity"], "language": lang,
                      "translated": lang == query["language"], "text": data["translations"][lang],
                      "source": winner["source"]})
    missing = sorted(set(query["topics"]) - {card["topic"] for card in cards})
    status = "complete" if not missing else "partial" if cards else "unknown"
    return picked, {"status": status, "briefing": cards, "unconfirmed": missing}
