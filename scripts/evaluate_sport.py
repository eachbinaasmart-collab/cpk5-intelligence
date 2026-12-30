"""Comparer les prévisions enregistrées et les arrivées PMU sans recalcul sportif."""
import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from app.capture import capture_status
from app.statistics_p5 import evaluate, require, summarize
from scripts.pmu_live_audit import audit_official_result
from scripts.replay_history import replay
from scripts.replay_sport import _programmes


def stamp(value):
    parsed = datetime.fromisoformat(value)
    require(parsed.tzinfo is not None, "NAIVE_TIME")
    return parsed.timestamp() * 1000


def identities(rows):
    starters = [r for r in rows if r["statut"] == "PARTANT"]
    result = {r["numPmu"]: str(r.get("idCheval") or "").strip() for r in starters}
    require(len(result) == len(starters) == len(set(result.values())) and all(result.values())
            and all(type(n) is int and n > 0 for n in result), "INVALID_IDENTITIES")
    return result


def frozen(check, programme, snapshot):
    forecast = check.get("forecast") or {}
    require(forecast.get("analysis"), "NO_SAVED_FORECAST")
    analysis = forecast["analysis"]
    require(analysis["status"] == forecast["status"] and analysis["version"], "BAD_FORECAST")
    course, program_time = programme
    observed = snapshot["provenance"]["fetched_at"]
    require(check["capture_status"] == "BEFORE_SCHEDULE" and
            capture_status(course, program_time, observed) == "BEFORE_SCHEDULE", "NOT_PRESTART")
    generated = stamp(forecast["generated_at"])
    require(max(stamp(observed), stamp(program_time)) <= generated < course["heureDepart"]
            == forecast["scheduled_ms"], "BAD_FORECAST_TIME")
    require(check["provenance"]["payload_sha256"] == snapshot["provenance"]["payload_sha256"],
            "FORECAST_SOURCE_MISMATCH")
    require(not any(data.get("arriveeDefinitive") or data.get("isArriveeDefinitive")
                    or data.get("ordreArrivee") for data in (course, snapshot["payload"])),
            "RESULT_ALREADY_PRESENT")
    rows = snapshot["payload"]["participants"]
    require(not any(r.get("ordreArrivee") is not None or r.get("incident") or r.get("commentaireApresCourse")
                    for r in rows if r["statut"] == "PARTANT"), "RESULT_ALREADY_PRESENT")
    require(all(r["statut"] in ("PARTANT", "NON_PARTANT") for r in rows), "UNKNOWN_STATUS")
    ids = identities(rows)
    require(set(ids) == {r["number"] for r in analysis["rows"] if r["status"] != "NON_PARTANT"},
            "FORECAST_FIELD_MISMATCH")
    odds = {}
    for row in rows:
        quote = row.get("dernierRapportDirect")
        if row["statut"] != "PARTANT" or not isinstance(quote, dict):
            continue
        when = quote.get("dateRapport")
        if (quote.get("typePari") == "E_SIMPLE_GAGNANT" and quote.get("typeRapport") == "DIRECT"
                and quote.get("numPmu1", row["numPmu"]) == row["numPmu"]
                and type(when) is int and 0 < when <= stamp(observed)):
            odds[row["numPmu"]] = quote.get("rapport")
    return generated, analysis, ids, odds


def official(pair, generated):
    participants, result = pair
    payload, outcome = participants["payload"], result["payload"]
    require(min(stamp(s["provenance"]["fetched_at"]) for s in pair)
            >= outcome["heureDepart"], "EARLY_RESULT")
    require(generated < outcome["heureDepart"], "START_REVISED")
    require(not any(outcome.get(k) is False for k in ("arriveeDefinitive", "isArriveeDefinitive"))
            and audit_official_result(payload, outcome)["status"] == "PASS", "NOT_FINAL_OR_INCOMPLETE")
    first = outcome["ordreArrivee"][:5]
    require(len(first) == 5 and all(isinstance(g, list) and len(g) == 1
                                  and type(g[0]) is int for g in first), "TIE_OR_INCOMPLETE")
    return identities(payload["participants"]), [g[0] for g in first]


def evaluate_reports(reports):
    candidates, results = defaultdict(list), defaultdict(list)
    for report in reports:
        replay(report)
        programmes = _programmes(report)
        pairs = defaultdict(dict)
        for s in report["snapshots"]:
            key = (s["race_date"], s["meeting"], s["race"])
            kind = s["snapshot_type"]
            require(kind not in pairs[key], "DUPLICATE_SNAPSHOT")
            pairs[key][kind] = s
        for key, parts in pairs.items():
            if "result" in parts and "participants" in parts:
                results[key].append((parts["participants"], parts["result"]))
        for check in report["checks"]:
            key = (report["race_date"], check["meeting"], check["race"])
            candidates[key].append((check, programmes.get(key), pairs[key].get("participants")))

    races, excluded = [], []
    for key, items in sorted(candidates.items()):
        try:
            saved = [frozen(*item) for item in items if (item[0].get("forecast") or {}).get("analysis")]
            require(saved, "NO_SAVED_FORECAST")
            earliest = min(s[0] for s in saved)
            first = [s for s in saved if s[0] == earliest]
            require(all(s == first[0] for s in first), "CONFLICTING_FORECASTS")
            generated, analysis, ids, odds = first[0]
            require(results[key], "AWAITING_RESULT")
            outcomes = [official(pair, generated) for pair in results[key]]
            final_ids, arrival = outcomes[0]
            require(all(item == outcomes[0] for item in outcomes), "CONFLICTING_RESULTS")
            require(ids == final_ids, "STARTERS_CHANGED")
            metrics = evaluate(analysis, arrival, odds)
            races.append(dict(key=key, version=analysis["version"], discipline=analysis["discipline"],
                              generated_ms=generated, **metrics))
        except (KeyError, TypeError, IndexError, ValueError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) and str(exc).isupper() else "INVALID_RECORD"
            excluded.append(dict(key=key, reason=reason))

    groups = defaultdict(list)
    for race in races:
        groups[race["version"], race["discipline"]].append(race)
    return {"schema": "cpk5-evaluation-0.4", "candidate_races": len(candidates),
            "summary": summarize(races),
            "by_version_discipline": [dict(version=v, discipline=d, **summarize(rows))
                                      for (v, d), rows in sorted(groups.items())],
            "exclusions": dict(Counter(r["reason"] for r in excluded)), "excluded": excluded,
            "races": races}


def markdown(data):
    """Bilan lisible dans GitHub Actions, sans valeurs inventées quand n=0."""
    summary = data["summary"]
    paired = summary["paired_market"]

    def value(number):
        return "indisponible" if number is None else str(number)

    lines = ["## CPK5 • Contrôle des prévisions", "",
             f'Courses rapprochées / courses distinctes | {summary["races"]} / {data["candidate_races"]}',
             f'Tickets | {summary["tickets"]} · Abstentions | {summary["abstentions"]}', ""]
    if not summary["races"]:
        lines.append("Aucune prévision évaluable. Aucune conclusion sur la précision.")
    else:
        lines += ["| Indicateur | Valeur |", "|---|---:|",
                  f'| Chevaux trouvés en moyenne sur cinq | {value(summary["mean_hits"])} |',
                  f'| Brier sur {summary["p5_runners"]} partants | {value(summary["brier"])} |']
        for block, stats in summary["blocks"].items():
            total = stats["picks"]
            fraction = f'{stats["hits"]}/{total}' if total else "indisponible"
            lines.append(f"| Bloc {block} dans le Top 5 | {fraction} |")
        lines += ["", f'Courses comparables avec le marché | {paired["races"]}.',
                  (f'CPK5 {paired["model"]} sur cinq, favoris {paired["favorites"]} sur cinq.'
                   if paired["races"] else "Comparaison au marché indisponible.")]
    if data["exclusions"]:
        lines += ["", "### Courses en attente ou exclues", ""]
        lines += [f"- {reason} ({count})" for reason, count in data["exclusions"].items()]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--summary", type=Path)
    args = parser.parse_args()
    data = evaluate_reports(json.loads(path.read_text(encoding="utf-8")) for path in args.reports)
    encoded = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False)
    if args.summary:
        args.summary.write_text(markdown(data), encoding="utf-8")
    if args.output:
        args.output.write_text(encoded, encoding="utf-8")
        print(json.dumps({"summary": data["summary"], "exclusions": data["exclusions"]}))
    else:
        print(encoded)
