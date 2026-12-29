"""Import historique de résultats PMU déjà acquis, sans données prédictives.

Une capture après départ ne peut jamais remplacer le snapshot pré-course
dans freeze/settle. Elle peut en revanche documenter les confrontations et
incidents connus avant une future course, si le résultat et le roster final
sont cohérents. Aucun appel réseau ou écriture dans le journal.
"""
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
import hashlib
import json

from app.drive_archive import MAX_CAPTURE, validate_capture
from app.pmu_archive_reader import utc_time
from app.pmu_sporting_bridge import RIC31_DISCIPLINES, LOSS_INCIDENTS, FINAL_STATUS, _roster, _ms_datetime
from app.ric_history import HistoricalRace, fit_confrontations


def _identity(entry):
    return entry["race_date"], entry["meeting"], entry["race"]


def _numbers(values):
    if not isinstance(values, list) or not values or any(type(n) is not int or n <= 0 for n in values):
        raise ValueError("Groupe d'arrivée ou d'incident invalide.")
    return values


def _reconcile(participants, result, capture_sha):
    """Deux snapshots déjà vérifiés structurellement (capture locale)."""
    key = _identity(result)
    if (participants["snapshot_type"] != "participants" or result["snapshot_type"] != "result"
            or _identity(participants) != key):
        raise ValueError("Références course différentes.")
    official = result["payload"]
    flags = [official[k] for k in ("arriveeDefinitive", "isArriveeDefinitive") if k in official]
    if not flags or not all(x is True for x in flags) or official.get("statut") != FINAL_STATUS:
        raise ValueError("Arrivée non définitive ou incomplète.")
    if (official.get("numReunion"), official.get("numOrdre")) != key[1:]:
        raise ValueError("Identité officielle R/C divergente.")
    start = _ms_datetime(official.get("heureDepart"))
    # The PMU offset is in milliseconds; verify its actual meeting date.
    offset = official.get("timezoneOffset")
    if type(offset) is not int or offset % 60_000 or abs(offset) >= 86_400_000:
        raise ValueError("Fuseau de la course non documenté.")
    if start.astimezone(timezone(timedelta(milliseconds=offset))).date().isoformat() != key[0]:
        raise ValueError("Date officielle divergente.")
    times = [utc_time(s["provenance"]["fetched_at"]) for s in (participants, result)]
    if min(times) <= start:
        raise ValueError("Capture annoncée comme finale mais non post-départ.")
    discipline = RIC31_DISCIPLINES.get(official.get("discipline"))
    if discipline is None or official.get("specialite") != discipline[1]:
        raise ValueError("Discipline/spécialité non validée.")
    distance = official.get("distance")
    if type(distance) is not int or not 0 < distance <= 15000 or official.get("distanceUnit") != "METRE":
        raise ValueError("Distance PMU non documentée en mètres.")
    track = official.get("hippodrome")
    track = track.get("codeHippodrome") if isinstance(track, dict) else None
    label = official.get("libelle")
    if not isinstance(track, str) or not track.strip() or not isinstance(label, str) or not label.strip():
        raise ValueError("Hippodrome ou nom officiels absents.")

    roster, rows = _roster(participants["payload"])
    declared = official.get("nombreDeclaresPartants")
    if type(declared) is not int or declared != len(roster):
        raise ValueError("Effectif déclaré non réconcilié.")
    ids = {n: h for n, h, status in roster if status == "PARTANT"}
    nonstarts = {n for n, _, status in roster if status == "NON_PARTANT"}
    if not 5 <= len(ids) <= 60:
        raise ValueError("Effectif de départ hors domaine historique.")
    groups = official.get("ordreArrivee")
    incidents = official.get("incidents")
    if not isinstance(groups, list) or not isinstance(incidents, list):
        raise ValueError("Classement ou incidents absents.")
    ranks = {}
    rank = 1
    for group in groups:
        for n in _numbers(group):
            if n in ranks:
                raise ValueError("Numéro classé plusieurs fois.")
            ranks[n] = rank
        rank += len(group)
    reasons = {}
    for incident in incidents:
        if not isinstance(incident, dict) or incident.get("type") not in LOSS_INCIDENTS | {"NON_PARTANT"}:
            raise ValueError("Motif d'incident non validé.")
        for n in _numbers(incident.get("numeroParticipants")):
            if n in reasons or n in ranks:
                raise ValueError("Motifs dupliqués ou concurrent classé et incidenté.")
            reasons[n] = incident["type"]
    actual_np = {n for n, reason in reasons.items() if reason == "NON_PARTANT"}
    losses = set(reasons) - actual_np
    if actual_np != nonstarts or set(ranks) | losses != set(ids):
        raise ValueError("Le résultat ne couvre pas exactement les partants et non-partants.")
    # Independent consistency check against the *post-race* participant cards.
    for n, row in rows.items():
        actual_rank = row.get("ordreArrivee")
        actual_incident = row.get("incident")
        if n in ranks:
            if type(actual_rank) is not int or actual_rank != ranks[n] or actual_incident not in (None, ""):
                raise ValueError("Rang/incident divergent dans la fiche finale.")
        elif actual_rank not in (None, 0) or actual_incident != reasons[n]:
            raise ValueError("Motif ou classement divergent dans la fiche finale.")

    refs = tuple(
        f"capture:{capture_sha}:{s['snapshot_type']}:{s['provenance']['payload_sha256']}"
        for s in (participants, result)
    )
    race = HistoricalRace(
        f"{key[0]}/R{key[1]}/C{key[2]}", start, max(times), distance,
        tuple(tuple(ids[n] for n in group) for group in groups),
        tuple(sorted(ids[n] for n in losses)), refs,
    )
    return race, {
        "race_id": race.race_id, "discipline": discipline[0], "track": track,
        "race_label": label, "distance_m": distance, "declared": declared,
        "starts": len(ids), "non_starters": len(nonstarts),
        "classified": len(ranks), "nonclassified": len(losses),
        "event_at": race.event_at.isoformat(),
        "result_available_at": race.available_at.isoformat(),
        "source_refs": list(refs),
    }


def audit_postrace_capture(path):
    """No synthetic D1 receipt, no result inferred from an absent rank."""
    path = Path(path)
    if path.stat().st_size > MAX_CAPTURE:
        raise ValueError("Capture trop volumineuse.")
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    meta = validate_capture(path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("Capture modifiée pendant la vérification.")
    data = json.loads(raw)
    candidates = defaultdict(lambda: defaultdict(list))
    for s in data["snapshots"]:
        if s["snapshot_type"] in {"participants", "result"}:
            candidates[_identity(s)][s["snapshot_type"]].append(s)
    accepted, report_rows, rejected = [], [], []
    for key, pair in sorted(candidates.items()):
        try:
            # Do not select a conflicting/latest snapshot by guesswork.
            if len(pair["participants"]) != 1 or len(pair["result"]) != 1:
                raise ValueError("Paire participants/résultat absente ou ambiguë.")
            history, row = _reconcile(pair["participants"][0], pair["result"][0], digest)
            accepted.append((history, row))
            report_rows.append(row)
        except (ValueError, TypeError, KeyError) as exc:
            rejected.append({"race_id": f"{key[0]}/R{key[1]}/C{key[2]}", "reason": str(exc)})
    summary = {}
    for row in report_rows:
        total = summary.setdefault(row["discipline"], dict(races=0, starts=0, non_starters=0,
                                                            classified=0, nonclassified=0))
        total["races"] += 1
        for key in ("starts", "non_starters", "classified", "nonclassified"):
            total[key] += row[key]
    report = {"mode": "POST_RACE_HISTORY_ONLY", "capture_sha256": digest, "capture": meta,
              "accepted_races": len(accepted), "rejected_races": len(rejected),
              "by_discipline": summary, "races": report_rows, "rejections": rejected,
              "prospective_forecasts": 0, "market_policy": "EXCLUDED",
              "trust_boundary": "LOCAL_CAPTURE_CONTENT_VERIFIED_NOT_LIVE_AUTHENTICATED",
              "warnings": ["Aucune donnée pré-course ni évaluation P5 rétrospective.",
                           "Le gel prospectif et les règles de réconciliation existants restent inchangés.",
                           "La date de disponibilité du résultat est celle de la capture, pas celle annoncée du départ.",
                           "Les deux endpoints PMU ne sont pas deux producteurs indépendants."]}
    return accepted, report


def fit_postrace_capture(path, *, discipline, as_of: datetime, distance, target_race_id=None):
    if discipline not in {v[0] for v in RIC31_DISCIPLINES.values()}:
        raise ValueError("Discipline historique non validée.")
    accepted, report = audit_postrace_capture(path)
    # Separate disciplines; graph fitter rejects observations at/after cutoff.
    chosen = [history for history, row in accepted if row["discipline"] == discipline]
    fit = fit_confrontations(chosen, as_of=as_of, target_distance_m=distance,
                            target_race_id=target_race_id)
    return {"mode": "POST_RACE_HISTORY_ONLY", "discipline": discipline,
            "audit": report, "fit": fit}
