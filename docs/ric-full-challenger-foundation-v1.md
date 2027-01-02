# #39 — RIC_FULL foundation v1 (research only)

Owner: Developer 4. Parent: exact #43 / PR #44 commit
`f19fb8aae7129150255976c917207c37fa630d74` (main parent
`9380012360c2fdaeaa50344e57db924007fab5ad`).
Observation interface reviewed against #32/#35 / PR #48 commit
`bb5bc27d59bab63a6f563b7d5a42b37b9428b4af`.
Stacked review only; no changes to #44/#48 or pinned engine.

## Safety boundary and deterministic inputs

* `evaluate(FactorMatrixV1, registry=..., binding=...)` uses the actual #43
  contract; validates it again through versioned JSON parsing. Roster × factor
  identity, completeness, explicit missing reasons, value types, and availability
  and capture before cutoff are enforced. Unknown or duplicate cells are
  rejected. No zero imputation. An unauthenticated source label is not proof.
* `evaluate_public_observation(observation)` accepts the #48 v1 public
  observation contract for consultation: excludes declared non-starters,
  rejects contradictory identities and returns all active rows with missing
  reason codes, no scores/ranks and no freeze. A current public capture is not
  recast as D1 evidence or a historical pre-course matrix.
* V1 deliberately has **no executable learned artifact loader**. Actual races,
  even those labelled D1_VERIFIED_PRE_RACE, abstain; real authorization is not
  available in this branch. Only a reserved fictitious 1900-01-01 race, explicitly
  synthetic provenance, exact identity/cutoff/roster/digest binding and an
  explicitly supplied synthetic registry can exercise simulation. Nothing is
  promoted or certified. No parameters default to learned or production values.
* Private callers retain the exact input matrix with source, timestamps and
  missing reasons; the report ties back to it through a deterministic SHA-256.
  The hash is local/content-only, NOT a timestamped D1 engagement.
  No file, API, workflow, wager or network operation is introduced.
  Public repo must never contain real runner-level outputs.

## Mathematical mechanism (synthetic verification only)

Each explicit scenario s has its own weight, score and separately specified
incident logit. For runner i:
- score mean: sum of main effects beta_j x_ij and two-way interactions
  beta_jk x_ij x_ik.
- draw performance from a normal distribution with scenario-specific,
  explicitly specified positive scale.
- incident probability: logistic(intercept_s + sum incident terms).
  Draw incidents separately conditional on scenario; incident runners never
  receive artificial finish positions. Shared scenarios induce dependence;
  conditional independent residuals/incidents are a test assumption,
  not a validated model of racing.
- Draw one scenario jointly for the entire roster on each replication.
  P5 and Q are empirical fractions; P5 + Q <= 1 and total P5 <= 5.
  If fewer than 5 finishers, no artificial fill. Full rank follows P5,
  deterministic number tie-break; conditional mean finish is distinct and
  undefined for runners never finishing.
- Structured contributions distinguish score from incident logit, main
  effects from interactions, scenario and factor/version. All values are
  traceable to the input commitment. No claim of relative real merit.
- Wilson 95% intervals describe **Monte Carlo sampling error only**;
  per-scenario P5 indicates scenario sensitivity (null if never sampled).
  Neither is epistemic uncertainty or an interval for calibrated true P5.

The numeric factor registry is a reviewed whitelist with versioned keys.
Categorical encoders, broader approved sporting factors, fitted parameter
uncertainty, group-arrival dependence and learned scenarios must be added
through documented #43-compatible versions; no generic passthrough of
market or raw fields. All coefficients in the test file are arbitrary
synthetic fixtures only. Real parameters must come from #36/#37, not
from these fixture settings.

## Validation

Run `python -m unittest discover -s tests -p 'test_ric_full_challenger.py' -v`.
See the tests for a complete synthetic run. A forecast is deterministic for
the same canonical input, registry, seed and code/runtime; input row order
is immaterial. Ledger/receipt binding of engine, runtime, registry and report
is still required.

The paired synthetic comparator requires the same race, cutoff, roster and
matrix digest for supplied MUSIC and RIC_REDUCED baselines, and a fixture
complete arrival. Reports Top5 hits and Brier independently from
finish-order inversions. Uniform has expected hits and Brier, no invented
finish order. No real race is scored here; incident/tie/late-scratch outcome
handling and real metrics belong to the #40 authenticated ledger.

## Integration gates

1. Developer 1 / #43: approved receipt verifier binds the source identities,
   D1 timestamps, roster (horse identity, not just number), matrix digest and
   model/registry version. The frozen model may not be changed by this PR.
2. Developer 3 / #32/#35: private exact verified source matrix and declared
   coverage/quality. Current/retrospective #48 observations are consultation
   only. Need a private real-course regression with aggregate status only.
3. Developer 1 / #36/#37: immutable learned artifact registry with training
   cutoff, calibration provenance, support by population/discipline/factor,
   transformations, uncertainty, scenario weights and incident estimates;
   check strictly prior availability, artifact authentication and digest.
   Insufficient support => abstain. No real branch of simulation until
   independent audit accepts these gates.
4. #40: paired prospective comparisons and independent validation (2/30/60
   protocol), then Dot decides promotion separately. A green CI is only
   technical correctness, not sporting validation.

No deployment, production routing, modification of historical freezes or
ticket preparation/submission. The foundation only.
