"""Licensed aggregate benchmark; never a race-level Q observation."""
import csv
import hashlib
import io
import json
import re
from decimal import Decimal
from datetime import date
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data" / "research"
SNAPSHOT = DATA / "turfin_dq_trot_2026-10-07.csv"
METADATA = DATA / "turfin_dq_trot_2026-10-07.meta.json"
NATIONAL = "Tous hippodromes français"


def load_trot_dq_benchmark(csv_path=SNAPSHOT, metadata_path=METADATA):
    meta = json.loads(Path(metadata_path).read_text(encoding="utf-8"))
    raw = Path(csv_path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != meta.get("local_sha256"):
        raise ValueError("Empreinte source agrégée incohérente.")
    if (meta.get("license"), meta.get("metric"), meta.get("scope"), meta.get("allowed_use")) != (
            "CC-BY-4.0", "DISQUALIFICATION_ONLY", "TROT_ATTELE_AND_MONTE_COMBINED",
            "DESCRIPTIVE_DIAGNOSTIC_ONLY"):
        raise ValueError("Licence ou périmètre de l'agrégat incompatible.")
    start, end, computed, retrieved = (
        date.fromisoformat(meta[k]) for k in ("period_start", "period_end", "computed_on", "retrieved_on")
    )
    if not start <= end <= computed <= retrieved or start.year != end.year:
        raise ValueError("Période agrégée incohérente.")
    lines = raw.decode("utf-8-sig").splitlines()
    footer = [line for line in lines if line.startswith("Source : ")]
    if len(footer) != 1 or footer[0] != lines[-1]:
        raise ValueError("Attribution source absente ou déplacée.")
    if not all(x in footer[0] for x in (f"N = {meta['national_starts']} partants",
            start.isoformat(), end.isoformat(), f"calculé le {computed.isoformat()}", "Turfin Data")):
        raise ValueError("Période ou taille de la source divergente.")
    rows = csv.reader(io.StringIO("\n".join(x for x in lines[:-1] if x)), delimiter=";")
    if next(rows, None) != ["Hippodrome", "Année", "Partants", "Disqualifiés", "Taux (%)"]:
        raise ValueError("Schéma de l'agrégat inconnu.")
    parsed = {}
    for row in rows:
        if (len(row)!=5 or not row[0].strip() or row[0] in parsed
                or row[1] != str(start.year) or any(not re.fullmatch(r"[0-9]+", n) for n in row[2:4])
                or not re.fullmatch(r"[0-9]+,[0-9]", row[4])):
            raise ValueError("Ligne agrégée incohérente ou dupliquée.")
        n, dq = map(int,row[2:4])
        if n < meta["min_track_starts"] or not 0 <= dq <= n:
            raise ValueError("Effectifs agrégés invalides.")
        # Compare published rounded decimal to counts (not the other way around).
        p = Decimal(100)*Decimal(dq)/Decimal(n)
        if abs(Decimal(row[4].replace(",","."))-p)>Decimal("0.05"):
            raise ValueError("Taux publié incompatible avec les effectifs.")
        parsed[row[0]] = {"starts": n, "disqualifications": dq, "rate": dq/n,
                          "published_percent": float(row[4].replace(",","."))}
    national = parsed.pop(NATIONAL, None)
    if not national or national["starts"] != meta["national_starts"]:
        raise ValueError("Total national absent ou incorrect.")
    # Only tracks above the publication threshold are listed; no equality imposed.
    if (sum(x["starts"] for x in parsed.values())>national["starts"]
            or sum(x["disqualifications"] for x in parsed.values())>national["disqualifications"]
            or sum(x["starts"]-x["disqualifications"] for x in parsed.values())>
                national["starts"]-national["disqualifications"]):
        raise ValueError("Sous-totaux supérieurs au total national.")
    return {"mode": "DESCRIPTIVE_DIAGNOSTIC_ONLY", "source": meta, "national": national,
            "tracks": parsed, "may_calibrate_nonclassified_q": False,
            "warning": "Disqualifications uniquement, trot attelé et monté mélangés. Aucun effet causal par piste, aucune extrapolation à l'obstacle, aucune observation de course individuelle."}
