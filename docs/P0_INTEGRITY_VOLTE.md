# P0 — integrity of SHADOW and explicit trot start modes

Work based on PR #8 at `b05e42f98d7989f0058c18e848c269e336b09f41`. No existing forecasts, settlements or historical outcomes are rewritten.

## P0-1: proof and reconciliation

- The authenticated `/v1/shadow-forecasts` Worker endpoint stores the exact SHA-256 of the frozen forecast file, keyed by race date / meeting / race. D1 evaluates the 60-second guard at INSERT and sets the timestamp. First commitment wins; conflicting writes fail. The Python cycle requires an exact authenticated readback before writing its local receipt.
- Migration 0002 creates a separate append-only table; it does not backfill earlier predictions. Normal Writer/Reader authority applies. Existing credentials remain outside the repository. The D1 administrator and ingestion source remain the trust boundary.
- Calibration restores all four exact snapshots, verifies phase/identity, reconstructs the pre-race roster and official Quinté designation, compares frozen metadata, verifies independent server commitment against the final reported departure, reconstructs full arrival and incidents, and recomputes all scores using the frozen probabilities. A mismatch fails closed.
- The settlement event time must lie between the archive-derived lower bound and the local availability time. It is not treated as an independent server timestamp.
- Older local pairs without commitments cannot enter prospective calibration or count toward verified chronological holdouts. They remain available only as explicitly local/descriptive evidence. No retroactive timestamps.
- A crash between forecast file and confirmed receipt results in incomplete-receipt review, not fabricated evidence. Full automatic restart restoration and independent inventory remain next-stage work.

## P0-2: départ volté

- Explicit VOLTE / AUTOSTART evidence only. Conflicting, missing or unrecognized start evidence means INCONNU; absence of autostart does not establish volté.
- Position/geometry are not applicable to verified volté; no invented starting slot. The pooled research shoeing and incident model separates start modes. Volté comparisons use classified pairs without invented start lines.
- Explicit class labels are normalized case-insensitively. Unknown class, age, course, distance or start mode still blocks coverage. The pooled effects model still excludes unsupported eligibility bands, notably races with unreviewed recul conditions.
- Synthetic tests demonstrate the mechanism, not a real PMU field mapping for Salvanhac, actual sport predictive skill, or readiness to publish P5.

## Rollout gates (not authorized by this branch)

1. Review code and CI. Do not merge automatically.
2. Apply migration to a private D1 test environment, deploy Worker, verify auth and readback. Verify no artifacts or secrets leak.
3. Observe a real pre-start freeze and post-result cycle. Restore independently after restart, compare all 4 raw snapshots and the D1 commitment, and reconcile results. Do not backfill earlier forecasts using local timestamps.
4. Obtain explicit PMU start/class evidence on real volté races and document the mappings or abstain. Then continue autonomous collection and sporting validation. No public selection or E3+F2 before validated coverage and prospective results.
