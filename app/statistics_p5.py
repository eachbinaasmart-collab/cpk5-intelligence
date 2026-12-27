"""Contrôle descriptif de prévisions figées. Aucune modification des poids."""
from collections import Counter, defaultdict
from math import isfinite
from statistics import fmean


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def evaluate(analysis, arrival, odds):
    """Les P5 entrantes sont des pourcentages. Les taux retournés vont de 0 à 1."""
    rows = [r for r in analysis["rows"] if r["status"] != "NON_PARTANT"]
    numbers = {r["number"] for r in rows}
    require(len(numbers) == len(rows) and len(numbers) > 5, "INVALID_FIELD_SIZE")
    require(len(arrival) == 5 and len(set(arrival)) == 5 and set(arrival) <= numbers, "BAD_ARRIVAL")
    winners = set(arrival)
    ticket = analysis["ticket"]
    blocks = {b: sorted(r["number"] for r in rows if r["block"] == b) for b in ("E", "F")}
    if ticket:
        require(analysis["status"] == "EXPERIMENTAL_SELECTION" and len(ticket) == 5
                and len(set(ticket)) == 5 and len(blocks["E"]) == 3 and len(blocks["F"]) == 2
                and set(ticket) == set(blocks["E"] + blocks["F"]), "BAD_BLOCKS")
    else:
        require(analysis["status"] == "ABSTAIN" and not any(blocks.values()), "BAD_ABSTENTION")
    values = {r["number"]: r["p5_model_pct"] for r in rows}
    probabilities = {}
    if ticket or any(v is not None for v in values.values()):
        require(all(type(v) in (int, float) and isfinite(v) and 0 <= v <= 100
                    for v in values.values()), "INVALID_P5")
        require(abs(sum(values.values()) - 500) <= len(rows) * 0.00051, "INVALID_P5_MASS")
        probabilities = {n: v / 100 for n, v in values.items()}

    def hits(picks):
        return len(winners.intersection(picks)) if picks else None

    favorites = []
    market_status = "MISSING_ODDS"
    if set(odds) == numbers and all(type(v) in (int, float) and isfinite(v) and v > 1
                                      for v in odds.values()):
        order = sorted(numbers, key=odds.get)
        if odds[order[4]] == odds[order[5]]:
            market_status = "TIED_CUTOFF"
        else:
            market_status = "AVAILABLE"
            favorites = order[:5]
    free = sorted(probabilities, key=lambda n: (-probabilities[n], n))[:5]
    errors = {}
    if ticket:
        errors["missed_top5"] = sorted(winners - set(ticket))
        errors["selected_outside_top5"] = sorted(set(ticket) - winners)
        errors["lost_vs_free"] = sorted(winners.intersection(free) - set(ticket))
        errors["gained_vs_free"] = sorted(winners.intersection(ticket) - set(free))
        if favorites:
            errors["missed_favorites"] = sorted(winners.intersection(favorites) - set(ticket))
            errors["missed_nonfavorites"] = sorted(winners - set(favorites) - set(ticket))
    observations = [(p, int(n in winners)) for n, p in probabilities.items()]
    return dict(arrival=arrival, ticket=ticket, hits=hits(ticket), blocks=blocks,
                block_hits={b: hits(picks) for b, picks in blocks.items()},
                free=free, free_hits=hits(free), favorites=favorites, market_status=market_status,
                favorite_hits=hits(favorites), errors=errors, observations=observations,
                brier=fmean((p-y)**2 for p, y in observations) if observations else None)


def _mean(values):
    values = list(values)
    return round(fmean(values), 6) if values else None


def summarize(races):
    played = [r for r in races if r["ticket"]]
    paired = [r for r in played if r["favorites"]]
    bins = defaultdict(list)
    errors = Counter()
    affected = Counter()
    for r in races:
        for p, y in r["observations"]:
            bins[min(9, int(10*p))].append((p, y))
        errors.update({key: len(nums) for key, nums in r["errors"].items()})
        affected.update(key for key, nums in r["errors"].items() if nums)
    calibration = [dict(lower=k/10, upper=(k+1)/10, n=len(obs),
                        predicted=_mean(p for p, _ in obs), observed=_mean(y for _, y in obs))
                   for k, obs in sorted(bins.items())]
    obs = [pair for r in races for pair in r["observations"]]
    paired_delta = [r["hits"] - r["favorite_hits"] for r in paired]
    frequencies = {}
    for key in errors:
        denominator = len(paired) if key in ("missed_favorites", "missed_nonfavorites") else len(played)
        frequencies[key] = dict(affected_races=affected[key], comparable_races=denominator,
                                frequency=round(affected[key] / denominator, 6) if denominator else None)
    return dict(races=len(races), tickets=len(played), abstentions=len(races)-len(played),
                mean_hits=_mean(r["hits"] for r in played),
                hits_distribution=dict(Counter(r["hits"] for r in played)),
                blocks={b: dict(picks=k*len(played), hits=sum(r["block_hits"][b] for r in played),
                                hit_rate=_mean(r["block_hits"][b]/k for r in played))
                        for b, k in (("E", 3), ("F", 2))},
                free_mean_on_tickets=_mean(r["free_hits"] for r in played),
                paired_market=dict(races=len(paired), model=_mean(r["hits"] for r in paired),
                                   favorites=_mean(r["favorite_hits"] for r in paired),
                                   mean_difference=_mean(paired_delta),
                                   wins=sum(x > 0 for x in paired_delta),
                                   ties=paired_delta.count(0), losses=sum(x < 0 for x in paired_delta)),
                p5_races=sum(bool(r["observations"]) for r in races), p5_runners=len(obs),
                brier=_mean((p-y)**2 for p, y in obs), calibration=calibration,
                error_counts=dict(errors), error_frequency=frequencies,
                repeated_errors=sorted(k for k in affected if affected[k] >= 2))
