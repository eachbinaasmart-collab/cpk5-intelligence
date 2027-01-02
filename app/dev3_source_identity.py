"""Strict PMU calendar and independent public roster/display evidence."""
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import re
import unicodedata

MAX_PAIR_SKEW = timedelta(minutes=5)
MAX_VIEW_AGE = timedelta(minutes=15)


class IdentityError(ValueError):
    pass


def _require(ok, code):
    if not ok:
        raise IdentityError(code)


def epoch_ms(value):
    _require(type(value) is int and 946684800000 <= value <= 4102444800000,
             "INVALID_OFFICIAL_TIMESTAMP")
    return datetime.fromtimestamp(value/1000, timezone.utc)


def _offset(obj):
    v = obj.get("timezoneOffset")
    _require(type(v) is int and -14*3600000 <= v <= 14*3600000 and v % 60000 == 0,
             "INVALID_OFFICIAL_TIMEZONE")
    return timezone(timedelta(milliseconds=v))


def validate_calendar(race_date, meeting, race, programme, meeting_row, course):
    """Respect source offsets, including local midnight and explicit J+1."""
    root = programme.get("programme", programme)
    expected = date.fromisoformat(race_date)
    _require(epoch_ms(root.get("date")).astimezone(_offset(root)).date() == expected,
             "PROGRAMME_DATE_MISMATCH")
    _require(epoch_ms(meeting_row.get("dateReunion")).astimezone(_offset(meeting_row)).date() == expected,
             "MEETING_DATE_MISMATCH")
    _require(type(meeting_row.get("numOfficiel")) is int and meeting_row["numOfficiel"] == meeting
             and type(course.get("numOrdre")) is int and course["numOrdre"] == race
             and type(course.get("numReunion")) is int and course["numReunion"] == meeting,
             "COURSE_IDENTITY_MISMATCH")
    start = epoch_ms(course.get("heureDepart"))
    local = start.astimezone(_offset(course))
    # The programme date is the meeting day. A following-day departure must
    # be explicitly designated, not inferred from an unexpected timestamp.
    flag = course.get("isDepartAJPlusUn", False)
    _require(type(flag) is bool and local.date() == expected + timedelta(days=int(flag)),
             "COURSE_DATE_MISMATCH")
    return start


def canonical_name(name):
    if not isinstance(name, str):
        return ""
    return re.sub(r"[^\w]", "", unicodedata.normalize("NFKC", name).casefold())


def validate_embedded_roster(course, participants):
    """Check embedded programme roster when provided; PMU often returns []."""
    embedded = course.get("participants")
    if embedded is None or embedded == []:
        return "COUNT_AND_ENDPOINT_ONLY"
    _require(isinstance(embedded, list) and all(isinstance(x, dict) for x in embedded),
             "EMBEDDED_ROSTER_INVALID")
    expected = {x["numPmu"]: x for x in participants}
    seen = set()
    for row in embedded:
        n = row.get("numPmu")
        _require(type(n) is int and n not in seen and n in expected, "EMBEDDED_ROSTER_DIVERGENT")
        other = expected[n]
        for key in ("idCheval", "statut"):
            if key in row:
                _require(type(row[key]) is type(other.get(key)) and row[key] == other[key],
                         "EMBEDDED_ROSTER_DIVERGENT")
        if "nom" in row:
            _require(bool(canonical_name(row["nom"])) and
                     canonical_name(row["nom"]) == canonical_name(other["nom"]),
                     "EMBEDDED_ROSTER_DIVERGENT")
        seen.add(n)
    _require(seen == set(expected), "EMBEDDED_ROSTER_DIVERGENT")
    return "EMBEDDED_ROSTER_MATCHED"


def verify_gain_display(display, *, race_id, participants, captured_at, as_of=None):
    """Scoped public PMU display cross-check (not general API documentation).

    The trusted private caller supplies a freshly extracted complete official
    public display (number, name, displayed integer EUR); no automatic general
    conversion from a raw field. This verifies the supplied evidence's shape,
    not its transport/authenticity. Any mismatch fails closed.
    """
    if display is None:
        return None
    day, meeting, race = race_id.split("/")
    url = f"https://www.pmu.fr/turf/{date.fromisoformat(day).strftime('%d%m%Y')}/{meeting.lower()}/{race.lower()}/"
    _require(isinstance(display, dict) and set(display) == {"race_id", "source_url", "captured_at", "rows"}
             and display["race_id"] == race_id and display["source_url"] == url,
             "GAIN_DISPLAY_IDENTITY_MISMATCH")
    try:
        at = datetime.fromisoformat(display["captured_at"])
        _require(at.utcoffset() is not None and abs(at-captured_at) <= MAX_VIEW_AGE,
                 "GAIN_DISPLAY_STALE")
        if as_of is not None:
            _require(at <= as_of, "POST_CUTOFF")
    except (TypeError, ValueError) as exc:
        if isinstance(exc, IdentityError):
            raise
        raise IdentityError("GAIN_DISPLAY_TIMESTAMP_INVALID") from None
    rows = display["rows"]
    _require(isinstance(rows, list) and len(rows) == len(participants), "GAIN_DISPLAY_ROSTER_DIVERGENT")
    expected = {x["numPmu"]: x for x in participants}
    matched, positive = {}, False
    for row in rows:
        _require(isinstance(row, dict) and set(row) == {"number", "name", "euro"},
                 "GAIN_DISPLAY_INVALID")
        n, name, eur = row["number"], row["name"], row["euro"]
        _require(type(n) is int and n in expected and n not in matched
                 and canonical_name(name) and canonical_name(name) == canonical_name(expected[n]["nom"]),
                 "GAIN_DISPLAY_ROSTER_DIVERGENT")
        gains = expected[n].get("gainsParticipant")
        raw = gains.get("gainsCarriere") if isinstance(gains, dict) else None
        _require(type(eur) is int and eur >= 0 and type(raw) is int and raw >= 0 and raw == eur*100,
                 "GAIN_DISPLAY_UNIT_UNVERIFIED")
        positive |= eur > 0
        matched[n] = eur
    _require(positive and set(matched)==set(expected), "GAIN_DISPLAY_UNIT_UNVERIFIED")
    digest = hashlib.sha256(json.dumps(display, ensure_ascii=False, sort_keys=True,
                                      separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    return {"values": matched, "source": {"provider":"PMU_PUBLIC_DISPLAY",
             "provider_version":1,"reference":url,"payload_sha256":digest,
             "captured_at":at.isoformat(),"available_at":at.isoformat(),
             "kind":"OFFICIAL_PUBLIC_DISPLAY_CROSSCHECK","field":"Gains (EUR)",
             "scope_race_id":race_id,"unit":"EUR","raw_unit":"EUR_CENT",
             "quality":"EXACT_ROSTER_DISPLAY_MATCH"}}


def official_surface_ground(course, *, available_at):
    """Interpret explicit source labels, retaining contradictions as unknown."""
    def normalize(v):
        return " ".join(unicodedata.normalize("NFKD",v).encode("ascii","ignore").decode().upper().replace("_"," ").split()) if isinstance(v,str) else ""
    pen=course.get("penetrometre")
    pen=pen if isinstance(pen,dict) else {}
    code_map={"HERBE":"GAZON","GAZON":"GAZON","PSF":"PSF","SABLE FIBRE":"PSF",
              "PISTE EN SABLE FIBRE":"PSF","CENDREE":"CENDREE"}
    raw={key:course.get(key) for key in ("surface","typePiste") if isinstance(course.get(key),str)}
    label=pen.get("intitule")
    if normalize(label) in code_map:
        raw["penetrometre.intitule"]=label
    layout=normalize(course.get("parcours"))
    # Exact explicit surface phrases, not the identity of a track/hippodrome.
    if re.search(r"\b(?:PSF|PISTE EN SABLE FIBRE)\b",layout):raw["parcours"]="PSF"
    if re.search(r"\bGAZON\b",layout):raw["parcours.gazon"]="GAZON"
    if re.search(r"\bCENDREE\b",layout):raw["parcours.cendree"]="CENDREE"
    surface_values={code_map[normalize(v)] for v in raw.values() if normalize(v) in code_map}
    surface=next(iter(surface_values)) if len(surface_values)==1 else None
    surface_reason=None if surface else "CONFLICTING_SOURCE" if len(surface_values)>1 else "NOT_PROVIDED"
    labels=[v.strip() for v in (course.get("etatTerrain"),course.get("terrain"),label)
            if isinstance(v,str) and v.strip() and normalize(v) not in code_map]
    ground=labels[0] if labels and len({normalize(v) for v in labels})==1 else None
    ground_reason=None if ground else "CONFLICTING_SOURCE" if labels else "NOT_PROVIDED"
    measured_at=None
    if isinstance(pen.get("heureMesure"),str):
        try:
            t=datetime.fromisoformat(pen["heureMesure"])
            if t.utcoffset() is None:t=t.replace(tzinfo=_offset(course))
            measured_at=t.astimezone(timezone.utc).isoformat()
            if t>available_at:
                ground=None;ground_reason="MEASUREMENT_AFTER_CAPTURE"
        except (ValueError,IdentityError):
            ground=None;ground_reason="MEASUREMENT_TIME_INVALID"
    return {"surface":surface,"surface_reason":surface_reason,"surface_sources":raw,
            "ground":ground,"ground_reason":ground_reason,"ground_measured_at":measured_at}
