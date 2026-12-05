"""Resolve billed door numbers to water service points across renumbering.

Residents often read a door number off an old bill.  A door number is not
stable: the utility may renumber or reassign it.  What is stable is the water
service point (water meter).  This module keeps an effective-dated history of
which service point stood at which address, so a reported door number can be
resolved to the point that owned it on the bill date and from there to where
that point stands today.

Renumber records are corrections of history and may arrive after the date
they take effect ("late" records).  Resolution always uses the corrected
history for the requested instant, never the history as it looked when the
record was entered.
"""

import json
import re

from ..errors import ServiceError
from .notices import identifier, integer

# Meter numbers are printed identifiers: keep the case the utility uses.
METER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")


def configure(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS service_point(
            point TEXT PRIMARY KEY,
            meter TEXT NOT NULL UNIQUE
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS point_address(
            point TEXT NOT NULL,
            district TEXT NOT NULL,
            street TEXT NOT NULL,
            number INTEGER NOT NULL CHECK(number BETWEEN 0 AND 99999),
            start INTEGER NOT NULL,
            stop INTEGER,
            recorded INTEGER NOT NULL,
            PRIMARY KEY(point,start),
            CHECK(stop IS NULL OR stop > start),
            FOREIGN KEY(point) REFERENCES service_point(point)
        )
    """)
    db.execute("CREATE INDEX IF NOT EXISTS point_address_lookup "
               "ON point_address(district,street,number,start,stop)")
    # A point has one current address and a door number has one current owner.
    # Corrections close the previous period before opening the replacement.
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS point_open_address "
               "ON point_address(point) WHERE stop IS NULL")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS address_open_owner "
               "ON point_address(district,street,number) WHERE stop IS NULL")


def meter_id(value):
    if not isinstance(value, str) or not METER.fullmatch(value):
        raise ValueError("Use a water meter number of at most 64 identifier characters")
    return value


def parse_address(value):
    """Accept an address line plus district, or split street number fields.

    A nested address object (``{"address": {...}, "district": ...}``) is
    unwrapped so the same parser serves actions and query payloads.
    """
    if not isinstance(value, dict):
        raise ValueError("An address must be a JSON object")
    from . import geographic_search

    if isinstance(value.get("address"), dict):
        return parse_address(value["address"])
    if "address" in value:
        number, street = geographic_search.location(value["address"])
    elif "number" in value and "street" in value:
        number = integer(value["number"], "number", 0, 99999)
        street = geographic_search.zone(value["street"])
    else:
        raise ValueError("Supply an address line or a street number and street name")
    district = value.get("district")
    if district is None and isinstance(value.get("address"), dict):
        district = value["address"].get("district")
    if district is None:
        raise ValueError("A district is required")
    district = geographic_search.zone(district)
    if not district or not street:
        raise ValueError("A district and street are required")
    return {"district": district, "street": street, "number": number}


def _point(db, point):
    return db.execute("SELECT * FROM service_point WHERE point=?", (point,)).fetchone()


def _by_meter(db, meter):
    return db.execute("SELECT * FROM service_point WHERE meter=?", (meter,)).fetchone()


def owner_at(db, address, when):
    """The point that owned this door number at `when`, if any."""
    return db.execute("""
        SELECT * FROM point_address
        WHERE district=? AND street=? AND number=? AND start<=?
          AND (stop IS NULL OR stop>?)
        ORDER BY start DESC LIMIT 1
    """, (address["district"], address["street"], address["number"], when, when)).fetchone()


def address_at(db, point, when):
    """Where this service point stood at `when`, if anywhere."""
    return db.execute("""
        SELECT * FROM point_address WHERE point=? AND start<=?
          AND (stop IS NULL OR stop>?)
        ORDER BY start DESC LIMIT 1
    """, (point, when, when)).fetchone()


def points_ever(db, address, until):
    """Service points that have owned this door number by `until`."""
    rows = db.execute("""
        SELECT point FROM point_address
        WHERE district=? AND street=? AND number=? AND start<=?
        ORDER BY point
    """, (address["district"], address["street"], address["number"], until))
    return [row["point"] for row in rows]


def _covering_other(db, address, when, point):
    return db.execute("""
        SELECT point FROM point_address
        WHERE district=? AND street=? AND number=? AND start<=?
          AND (stop IS NULL OR stop>?) AND point<>?
        LIMIT 1
    """, (address["district"], address["street"], address["number"], when, when, point)).fetchone()


def _minimum(*values):
    known = [value for value in values if value is not None]
    return min(known) if known else None


def _open(db, point, address, effective, recorded):
    """Give this point this address from `effective`, splicing history.

    A correction may be entered after later periods already exist, so a new
    period must end where the next known period of either the door number or
    the service point begins, not swallow it.  Periods that already cover
    `effective` are closed there; a period that begins exactly at `effective`
    is replaced by the corrected record.
    """
    next_address, = db.execute("""
        SELECT MIN(start) FROM point_address
        WHERE district=? AND street=? AND number=? AND start>?
    """, (address["district"], address["street"], address["number"], effective)).fetchone()
    next_point, = db.execute("""
        SELECT MIN(start) FROM point_address WHERE point=? AND start>?
    """, (point, effective)).fetchone()
    stop = _minimum(next_address, next_point)
    db.execute("DELETE FROM point_address WHERE point=? AND start=?",
               (point, effective))
    db.execute("""
        DELETE FROM point_address
        WHERE district=? AND street=? AND number=? AND start=? AND point<>?
    """, (address["district"], address["street"], address["number"], effective, point))
    db.execute("""
        UPDATE point_address SET stop=?
        WHERE district=? AND street=? AND number=? AND start<?
          AND (stop IS NULL OR stop>?)
    """, (effective, address["district"], address["street"], address["number"],
          effective, effective))
    db.execute("""
        UPDATE point_address SET stop=? WHERE point=? AND start<?
          AND (stop IS NULL OR stop>?)
    """, (effective, point, effective, effective))
    db.execute("""
        INSERT INTO point_address(point,district,street,number,start,stop,recorded)
        VALUES (?,?,?,?,?,?,?)
    """, (point, address["district"], address["street"], address["number"],
          effective, stop, recorded))


def _view(db, point, when):
    row = _point(db, point)
    if row is None:
        raise ServiceError(404, "service_point_missing", "No such service point")
    current = address_at(db, point, when)
    return {
        "point": point,
        "meter": row["meter"],
        "address": None if current is None else {
            "district": current["district"], "street": current["street"],
            "number": current["number"], "since": current["start"],
        },
        "at": when,
    }


def register(db, data):
    point = identifier(data["point"])
    meter = meter_id(data["meter"])
    address = parse_address(data)
    start = integer(data.get("start", 0), "start")
    recorded = integer(data.get("at", start), "at")
    if _point(db, point) is not None:
        raise ServiceError(409, "point_exists", "Service point is already registered")
    if _by_meter(db, meter) is not None:
        raise ServiceError(409, "meter_conflict", "Water meter already belongs to another point")
    if _covering_other(db, address, start, point) is not None:
        raise ServiceError(409, "address_conflict", "Another point owns this address then")
    db.execute("INSERT INTO service_point VALUES(?,?)", (point, meter))
    _open(db, point, address, start, recorded)
    return _view(db, point, start)


def move(db, data):
    point = identifier(data["point"])
    address = parse_address(data)
    effective = integer(data["effective"], "effective")
    recorded = integer(data.get("at", effective), "at")
    if _point(db, point) is None:
        raise ServiceError(404, "service_point_missing", "Register the service point first")
    if _covering_other(db, address, effective, point) is not None:
        raise ServiceError(409, "address_conflict", "Another point owns this address then")
    _open(db, point, address, effective, recorded)
    return _view(db, point, effective)


def renumber(db, data):
    """Record that a door number now belongs to another service point.

    `former` may record where the previous owner went.  The record is
    effective-dated: `at` is when it was recorded and may be later than
    `effective`, in which case it corrects the past for all readers.
    """
    old = parse_address(data)
    point = identifier(data["point"])
    effective = integer(data["effective"], "effective")
    recorded = integer(data.get("at", effective), "at")
    former = None
    if data.get("former") is not None:
        former = parse_address(data["former"])
    owner = owner_at(db, old, effective)
    previous = owner["point"] if owner is not None else None
    if _point(db, point) is None:
        meter = meter_id(data["meter"])
        if _by_meter(db, meter) is not None:
            raise ServiceError(409, "meter_conflict", "Water meter already belongs to another point")
        db.execute("INSERT INTO service_point VALUES(?,?)", (point, meter))
    if previous != point:
        _open(db, point, old, effective, recorded)
        if former is not None and previous is not None:
            if _covering_other(db, former, effective, previous) is not None:
                raise ServiceError(409, "address_conflict",
                                   "Another point owns the former address then")
            _open(db, previous, former, effective, recorded)
    elif former is not None:
        _open(db, point, former, effective, recorded)
    result = _view(db, point, effective)
    return {"point": point, "address": result["address"],
            "effective": effective, "previous": previous}


def candidates_for(db, query, at):
    """Possible current locations for a reported door number.

    A verified meter number pins the original service point.  A bill date
    selects the point that owned the door number then.  Without either,
    every point that has owned the door number so far is possible.
    """
    address = {"district": query["district"], "street": query["street"],
               "number": query["number"]}
    meter = query.get("meter")
    if meter is not None:
        row = _by_meter(db, meter)
        if row is None:
            raise ValueError("Unknown water meter")
        current = address_at(db, row["point"], at)
        return [] if current is None else [_candidate(row["point"], current)]
    bill = query.get("bill_date")
    if bill is not None:
        owner = owner_at(db, address, bill)
        if owner is None:
            return []
        current = address_at(db, owner["point"], at)
        return [] if current is None else [_candidate(owner["point"], current)]
    owners = points_ever(db, address, at)
    if not owners:
        # No registered history: the reported door number is itself the only
        # possible location, which keeps unregistered addresses working.
        return [{"point": None, **address}]
    result = []
    for point in owners:
        current = address_at(db, point, at)
        if current is None:
            # A point that once owned this number has no known location today,
            # so the notices there cannot be verified at all.
            return []
        result.append(_candidate(point, current))
    # Distinct points may now share one address only if history is malformed;
    # collapse duplicates so agreement is judged on locations, not point ids.
    distinct = {json.dumps(item, sort_keys=True) for item in result}
    return [json.loads(item) for item in sorted(distinct)]


def _candidate(point, row):
    return {"point": point, "district": row["district"], "street": row["street"],
            "number": row["number"]}


def resolve(db, data):
    at = integer(data["at"], "at")
    address = parse_address(data)
    bill = data.get("bill_date")
    if bill is not None:
        bill = integer(bill, "bill_date")
    meter = data.get("meter")
    if meter is not None:
        meter = meter_id(meter)
    query = {**address, "bill_date": bill, "meter": meter}
    candidates = candidates_for(db, query, at)
    return {"address": address, "bill_date": bill, "meter": meter, "at": at,
            "candidates": candidates, "agreement": len(candidates) == 1}


def history(db, data):
    point = identifier(data["point"])
    at = integer(data.get("at", 0), "at")
    if _point(db, point) is None:
        raise ServiceError(404, "service_point_missing", "No such service point")
    rows = db.execute("""
        SELECT district,street,number,start,stop,recorded FROM point_address
        WHERE point=? ORDER BY start
    """, (point,))
    return {"point": point, "meter": _point(db, point)["meter"], "at": at,
            "addresses": [dict(row) for row in rows]}
