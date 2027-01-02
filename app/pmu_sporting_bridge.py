"""Jointure PMU stricte : archive pré-course, évaluation, et arrivée officielle.

Le modèle musical réduit est une référence autonome, jamais un remplacement
silencieux du modèle complet ni une imputation des champs manquants.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.pmu_archive_reader import ArchiveSnapshot
from app.sporting_engine import (
    Assessment, Evidence, SportingRace, SportingRunner, music_features, music_diagnostic,
    TEMPERATURE,
)
from app.sporting_math import Runner, pl_distribution

BASELINE_VERSION = "cpk5-music-baseline-v1"
FINAL_STATUS = "ARRIVEE_DEFINITIVE_COMPLETE"
# Valeurs observées/documentées; ne jamais convertir un incident inconnu en défaite.
# Values seen in the PMU schema review. Unknown discipline/speciality
# combinations abstain rather than enter the wrong risk model.
RIC31_DISCIPLINES = {
    "ATTELE": ("ATTELE", "TROT_ATTELE"),
    "MONTE": ("MONTE", "TROT_MONTE"),
    "HAIE": ("HAIES", "OBSTACLE"),
    "STEEPLECHASE": ("STEEPLE", "OBSTACLE"),
}
LOSS_INCIDENTS = {"DISQUALIFIE_POUR_ALLURE_IRREGULIERE", "DISQUALIFIE", "ARRETE", "TOMBE"}


class RunnerReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    class_assessment: Assessment | None = None
    course_fit: Assessment | None = None
    shoeing_assessment: Assessment | None = None
    prior_significant: Evidence | None = None
    recovery: Evidence | None = None
    availability: Literal["confirmed_ready", "long_layoff_no_prep", "unknown"] = "unknown"
    availability_evidence: Evidence | None = None


class SportingReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Décodage explicite par revue PMU; ne jamais deviner la signification.
    handicap_encoding: Literal["RELATIVE_M", "ABSOLUTE_DISTANCE_M"]
    handicap_evidence: Evidence
    runners: dict[int, RunnerReview]


@dataclass(frozen=True)
class PreparedRace:
    race_id: str
    race_date: str
    meeting: int
    race: int
    scheduled_start: datetime
    captured_at: datetime
    archived_at: datetime
    programme_id: str
    participants_id: str
    source_hashes: tuple[str, str]
    roster: tuple[tuple[int, str, str], ...]  # numéro, idCheval, statut
    raw_starters: tuple[dict, ...]
    distance_m: int | None
    pmu_discipline: str = "ATTELE"
    discipline: str = "ATTELE"
    track: str | None = None
    course_label: str | None = None

    @property
    def starter_numbers(self):
        return {n for n, _, status in self.roster if status == "PARTANT"}


def _race_id(ref):
    return f"{ref.race_date}/R{ref.meeting}/C{ref.race}"


def _ms_datetime(value):
    if type(value) is not int or not 1_000_000_000_000 <= value <= 4_102_444_800_000:
        raise ValueError("heureDepart PMU absente ou invalide (millisecondes attendues).")
    return datetime.fromtimestamp(value / 1000, timezone.utc)


def _course(programme, meeting, race):
    root = programme.get("programme", programme)
    reunions = root.get("reunions") if isinstance(root, dict) else None
    if not isinstance(reunions, list):
        raise ValueError("Programme PMU invalide.")
    found = [c for r in reunions if isinstance(r, dict) and r.get("numOfficiel") == meeting
             and isinstance(r.get("courses"), list) for c in r["courses"]
             if isinstance(c, dict) and c.get("numOrdre") == race]
    if len(found) != 1:
        raise ValueError("Course absente ou ambiguë dans le programme.")
    return found[0]


def _roster(payload):
    participants = payload.get("participants")
    if not isinstance(participants, list) or not participants:
        raise ValueError("Liste des participants manquante.")
    raw, ids = {}, set()
    for p in participants:
        if not isinstance(p, dict):
            raise ValueError("Fiche participant invalide.")
        n, horse, status = p.get("numPmu"), p.get("idCheval"), p.get("statut")
        if (type(n) is not int or n <= 0 or n in raw or type(horse) not in (str, int)
                or not str(horse).strip() or str(horse) in ids or status not in ("PARTANT", "NON_PARTANT")):
            raise ValueError("Identité, doublon ou statut participant incompatible.")
        if not isinstance(p.get("nom"), str) or not p["nom"].strip():
            raise ValueError("Nom de cheval manquant.")
        raw[n] = p
        ids.add(str(horse))
    roster = tuple((n, str(raw[n]["idCheval"]), raw[n]["statut"]) for n in sorted(raw))
    return roster, raw


def prepare_pre_race(programme: ArchiveSnapshot, participants: ArchiveSnapshot, *, ric31=False, shadow_uniform=False) -> PreparedRace:
    if (programme.ref.snapshot_type != "programme" or participants.ref.snapshot_type != "participants"
            or programme.ref.race_date != participants.ref.race_date):
        raise ValueError("Programme et participants incompatibles.")
    ref = participants.ref
    course = _course(programme.payload, ref.meeting, ref.race)
    pmu_discipline=course.get("discipline")
    track=None
    label=None
    if ric31:
        descriptor=RIC31_DISCIPLINES.get(pmu_discipline)
        # PLAT is a verified PMU code pair for the uniform-only shadow reference.
        # The public RIC31 journal remains unchanged.
        if shadow_uniform and pmu_discipline=="PLAT":
            descriptor=("PLAT","PLAT")
        if descriptor is None or course.get("specialite")!=descriptor[1]:
            raise ValueError("Discipline/spécialité PMU non validée pour le journal RIC 3.1.")
        discipline=descriptor[0]
        root=programme.payload.get("programme",programme.payload)
        meetings=[r for r in root["reunions"] if isinstance(r,dict) and r.get("numOfficiel")==ref.meeting]
        if len(meetings)!=1 or not isinstance(meetings[0].get("hippodrome"),dict):
            raise ValueError("Hippodrome PMU absent ou ambigu.")
        track=meetings[0]["hippodrome"].get("code")
        label=course.get("libelle")
        if not isinstance(track,str) or not track.strip() or not isinstance(label,str) or not label.strip():
            raise ValueError("Code hippodrome ou nom de course PMU absent.")
    else:
        if pmu_discipline!="ATTELE" or course.get("specialite") not in (None,"TROT_ATTELE"):
            raise ValueError("Seul le trot attelé est couvert.")
        discipline="ATTELE"
    start = _ms_datetime(course.get("heureDepart"))
    captured = max(programme.fetched_at, participants.fetched_at)
    archived = max(programme.created_at, participants.created_at)
    if captured >= start or archived >= start:
        raise ValueError("Snapshot collecté ou écrit dans D1 après le départ annoncé.")
    status = str(course.get("statut", "")).upper()
    if (course.get("arriveeDefinitive") is True or course.get("isArriveeDefinitive") is True
            or course.get("ordreArrivee") or course.get("incidents")
            or any(x in status for x in ("ARRIVEE", "TERMINE", "ANNULE", "EN_COURS"))
            or status in {"PARTIE", "COURSE_PARTIE", "DEPART_DONNE"}):
        raise ValueError("Programme contenant un état post-départ ou annulé.")
    roster, raw = _roster(participants.payload)
    # Évite une fiche actualisée avec classement, même si un instant est déclaré ancien.
    if any(p.get("ordreArrivee") not in (None, 0, [])
           or p.get("place") not in (None, 0, [])
           or any(p.get(k) not in (None, "", 0, [], {}) for k in
                  ("tempsObtenu", "reductionKilometrique", "commentaireApresCourse"))
           or (p["statut"] == "PARTANT" and p.get("incident") not in (None, "", [], {}))
           for p in raw.values()):
        raise ValueError("Fiche participant avec résultat potentiellement post-course.")
    declared = course.get("nombreDeclaresPartants")
    if type(declared) is not int or declared != len(roster):
        raise ValueError("Effectif déclaré PMU non réconcilié.")
    starters = tuple(raw[n] for n, _, status in roster if status == "PARTANT")
    if not 5 <= len(starters) <= (24 if ric31 else 22):
        raise ValueError("Effectif hors domaine du moteur.")
    distance = course.get("distance")
    return PreparedRace(_race_id(ref), ref.race_date, ref.meeting, ref.race, start, captured, archived,
                        programme.ref.snapshot_id, ref.snapshot_id,
                        (programme.ref.payload_sha256, ref.payload_sha256),
                        roster, starters, distance if type(distance) is int and distance > 0 else None,
                        pmu_discipline,discipline,track,label)


def _bound_evidence(evidence, programme, participants):
    if evidence is None:
        return
    sources = {f"d1:{x.ref.snapshot_id}": x.fetched_at for x in (programme, participants)}
    if sources.get(evidence.reference) != evidence.observed_at:
        raise ValueError("La preuve doit pointer sur un snapshot PMU pré-course réellement relu.")


def build_sporting_race(programme, participants, review: SportingReview) -> SportingRace:
    prepared = prepare_pre_race(programme, participants)
    _bound_evidence(review.handicap_evidence, programme, participants)
    if set(review.runners) != prepared.starter_numbers:
        raise ValueError("Revue incomplète ou cheval supplémentaire.")
    runners = []
    for p in prepared.raw_starters:
        n = p["numPmu"]
        notes = review.runners[n]
        for value in (notes.class_assessment, notes.course_fit, notes.shoeing_assessment,
                      notes.prior_significant, notes.recovery, notes.availability_evidence):
            _bound_evidence(value, programme, participants)
        raw = p.get("handicapDistance")
        handicap = None
        if type(raw) is int:
            if review.handicap_encoding == "RELATIVE_M":
                handicap = raw
            elif prepared.distance_m is not None:
                handicap = raw - prepared.distance_m
        if handicap not in (0, 25, 50):
            handicap = None
        runners.append(SportingRunner(number=n, name=p["nom"], music=p.get("musique"),
                                      handicap_m=handicap, **notes.model_dump()))
    return SportingRace(race_id=prepared.race_id, discipline="ATTELE", source="PMU",
                        snapshot_kind="PRE_RACE_DECLARED",
                        snapshot_reference=f"d1:{prepared.programme_id}+{prepared.participants_id}",
                        captured_at=prepared.captured_at, scheduled_start=prepared.scheduled_start,
                        runners=runners)


def music_baseline(prepared: PreparedRace) -> dict:
    """Référence sportive automatique : musique seulement, ni recul ni cote.

    Ne prétend pas fournir E/F ni une analyse complète. Comparer sur les
    mêmes courses que le moteur riche; aucune imputation en cas de manque.
    """
    rows, weights = [], []
    for p in prepared.raw_starters:
        music = p.get("musique")
        m = music_features(music) if isinstance(music, str) else None
        score = .60*m["form"] + 25*m["top5_rate"] + 15*m["reliability"] if m else None
        rows.append({"number": p["numPmu"], "name": p["nom"], "features": m, "score": score, "music_diagnostic": music_diagnostic(music)})
        if score is not None:
            weights.append(Runner(p["numPmu"], score, 0, False, False))
    out = {"model_version": BASELINE_VERSION, "race_id": prepared.race_id,
           "market_policy": "EXCLUDED", "handicap_policy": "NOT_MODELLED",
           "runners": rows, "selection_ef": {"status": "ABSTENTION", "reason": "Modèle musical réduit."}}
    if len(weights) != len(rows):
        return dict(out, status="ABSTENTION", reason="Musique incomplète.", p5=None, free_top5=None)
    p5 = pl_distribution(weights, 0, temperature=TEMPERATURE)["p5"]
    return dict(out, status="EXPERIMENTAL", p5=p5,
                free_top5=sorted(p5, key=lambda n: (-p5[n], n))[:5])


def reconcile_official(prepared: PreparedRace, after: ArchiveSnapshot, result: ArchiveSnapshot,
                       *, forecast_at: datetime | None = None, require_unique_top5: bool = True, allow_late_nonstarters: bool = False):
    """Valide roster et incidents. Le graphe historique peut accepter un Top5 non unique/incomplet.

    Le journal prospectif conserve la valeur stricte par défaut. En mode
    historique, aucune arrivée Top5 n’est fabriquée quand elle est indéfinie.
    """
    if (after.ref.snapshot_type != "participants" or result.ref.snapshot_type != "result"
            or _race_id(after.ref) != prepared.race_id or _race_id(result.ref) != prepared.race_id):
        raise ValueError("Arrivée et roster final d'une autre course.")
    if min(after.fetched_at, result.fetched_at, after.created_at, result.created_at) <= prepared.scheduled_start:
        raise ValueError("Résultat ou roster final non post-course.")
    post_roster, _ = _roster(after.payload)
    late_nonstarters = set()
    if post_roster != prepared.roster:
        before={n:(name,status) for n,name,status in prepared.roster}
        after_by_no={n:(name,status) for n,name,status in post_roster}
        if not allow_late_nonstarters or before.keys()!=after_by_no.keys():
            raise ValueError("Roster modifié après prévision.")
        for n,(name,status) in before.items():
            other_name,other_status=after_by_no[n]
            if name!=other_name or (status!=other_status and (status,other_status)!=("PARTANT","NON_PARTANT")):
                raise ValueError("Identité ou transition de roster non autorisée.")
            if status!=other_status:
                late_nonstarters.add(n)
    official = result.payload
    flags = [official[k] for k in ("arriveeDefinitive", "isArriveeDefinitive") if k in official]
    if not flags or not all(x is True for x in flags) or official.get("statut") != FINAL_STATUS:
        raise ValueError("Arrivée PMU non définitive ou incomplète.")
    if official.get("discipline") not in (None, prepared.pmu_discipline) or official.get("numOrdre") not in (None, prepared.race):
        raise ValueError("Identité du résultat incohérente.")
    final_start = _ms_datetime(official["heureDepart"]) if "heureDepart" in official else None
    cutoff = min(prepared.scheduled_start, final_start) if final_start else prepared.scheduled_start
    if (max(prepared.archived_at, prepared.captured_at) >= cutoff
            or forecast_at is not None and forecast_at >= cutoff):
        raise ValueError("Prévision/snapshot postérieur à l'heure de départ connue.")
    groups = official.get("ordreArrivee")
    incidents = official.get("incidents")
    if not isinstance(groups, list) or not isinstance(incidents, list):
        raise ValueError("Ordre d'arrivée ou incidents absents.")
    def numbers(group):
        if not isinstance(group, list) or not group or any(type(n) is not int or n <= 0 for n in group):
            raise ValueError("Groupe de rang/incidents invalide.")
        return group
    arrivals = [n for group in groups for n in numbers(group)]
    not_started = {n for n, _, s in post_roster if s == "NON_PARTANT"}
    losses, nonstarts = [], []
    for incident in incidents:
        if not isinstance(incident, dict):
            raise ValueError("Incident invalide.")
        ns = numbers(incident.get("numeroParticipants"))
        if incident.get("type") == "NON_PARTANT":
            nonstarts.extend(ns)
        elif incident.get("type") in LOSS_INCIDENTS:
            losses.extend(ns)
        else:
            raise ValueError("Type d'incident PMU non vérifié.")
    coverage = arrivals + losses
    if (len(set(coverage)) != len(coverage) or set(coverage) != prepared.starter_numbers - late_nonstarters
            or len(set(nonstarts)) != len(nonstarts) or not set(nonstarts) <= not_started):
        raise ValueError("Couverture officielle incohérente ou doublonnée.")
    unique_top5 = len(arrivals) >= 5
    if not unique_top5 and require_unique_top5:
        raise ValueError("Moins de cinq chevaux classés.")
    count = 0
    for group in groups:
        count += len(group)
        if count == 5:
            break
        if count > 5:
            unique_top5 = False
            if require_unique_top5:
                raise ValueError("Ex æquo à cheval sur la frontière du cinquième rang.")
            break
    return {**({"late_nonstarters":sorted(late_nonstarters)} if late_nonstarters else {}),
            "actual_top5": arrivals[:5] if unique_top5 else None,
            "classified_count": len(arrivals), "incident_count": len(losses),
            "unique_top5": unique_top5, "result_reference": f"d1:{result.ref.snapshot_id}",
            "result_sha256": result.ref.payload_sha256,
            "result_at": max(after.fetched_at, result.fetched_at, after.created_at, result.created_at),
            "actual_start_verified": False,
            "final_reported_start": final_start.isoformat() if final_start else None}
