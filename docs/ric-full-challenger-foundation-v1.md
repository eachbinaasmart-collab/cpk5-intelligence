# #39 — RIC_FULL foundation (v2 report semantics; research only)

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
* This foundation deliberately has **no executable learned artifact loader**. Actual races,
  even those labelled D1_VERIFIED_PRE_RACE, abstain; real authorization is not
  available in this branch. Only a reserved fictitious 1900-01-01 UTC race and **every** timestamp
  (cutoff, scheduled start, capture/availability), reserved FIXTURE provider,
  explicitly synthetic provenance, exact identity/cutoff/roster/digest binding and an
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
  If fewer than 5 finishers, no artificial fill. Positive P5 defines rank; equal P5 shares rank, zero P5 has no rank.
  Number only orders display within ties. Conditional mean finish is distinct
  and undefined for runners never finishing.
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
complete arrival. Reports Brier independently of Top5 hits and finish-order inversions.
Top5 is NOT_EVALUABLE if fewer than five positive P5 or a tie crosses the
5th/6th boundary. Full order is NOT_EVALUABLE if a conditional finish is
undefined or tied. Coverage and reasons are explicit. Uniform has expected
hits and Brier, no invented finish order. Report version v2 prevents silent
reuse of the earlier metric policy. No real race is scored here; incident/tie/late-scratch outcome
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


## Second increment: Dot review #49 and #50 contract proposal

The exact review at #49 (comment 8297608362 on base 044be1e) reproduced:
(a) reserved race ID with 2027 timestamps yielded SYNTHETIC_TEST_ONLY;
(b) all incidents yielded hits=5 and zero inversions solely via number sort.
Both are regression-tested: the first abstains, the second retains Brier
but returns null hits/inversions and coverage zero. Four positive finishers,
partial conditional order, tied Top5 boundary and non-reserved source/time
also have independent negative tests. No historical real freeze is touched.

### Proposed contract wire formats

`app/ric_full_learned_contracts.py` adds pure, immutable, strict structures
and explicit JSON dispatch (`parse_learned_wire`):
- `cpk5.ric-full.learned-registry.v1`: exact ContextScope, versioned
  approved sporting factor/units, transformations and supported domains
  (numeric range or explicit category levels; identity, standardization,
  reviewed log1p standardization of raw PMU gains, category indicators).
  Each parameter declares estimate, uncertainty method/level/interval and
  support (races by population, starts, distinct horses, exact cohort
  manifest). Support minima are supplied by a preregistered policy, not
  invented by the challenger. Learned scenario definitions require separate
  official measured-event proof manifests, weights, residual scale,
  score terms, and incident-logit intercept/terms. Products of 1–3 distinct
  factors enable weather × surface × going; duplicate or reversed products
  are rejected. Pairwise-logit ranking associations cannot simply be
  relabelled Gaussian latent performance. Parameter intervals alone are not
  joint predictive uncertainty; covariance/posterior and calibrated
  propagation remain future work.
- `cpk5.ric-full.target-binding.v1`: private source facts per context field (value digest, unit and quality/explicit
  non-applicability), official population designation, unique horse-ID/number roster, per-cell
  source/value/unit/quality, source availability and capture before server
  commitment and cutoff, exact matrix digest and declared receipt,
  registry/artifact/base-engine/training-receipt/calibration-artifact
  commitments. Sources must be bound to the manifest. Hashes and caller
  labels **do not** authenticate a receipt. Missing evidence => no valid
  target binding (preflight abstains); contradictory input is rejected.
- `cpk5.ric-full.learned-preflight.v1`: always ABSTAIN, reasons,
  all roster numbers and missing/unsupported factors. It performs
  structural/chronological checks only, not inference. Even a completely
  schema-valid fixture returns AUTHENTICATION_NOT_CONNECTED and
  LEARNED_EXECUTION_DISABLED. No public route, activation, probability,
  selection, persistence, or submission is added.

Five families are routed exactly: PLAT, HAIES, STEEPLE_CHASE, ATTELE_VOLTE,
ATTELE_AUTOSTART. Scope includes start, track/layout, class and eligibility,
surface (GAZON/PSF/CENDREE/identified OTHER), exact reference distance (m),
handicap type (weight kg vs distance m vs NONE), official going code and
scale or explicit NOT_APPLICABLE. Missing scope is not silently assigned.
Runner distance, weight, slot/line or recul, equipment and obstacle profile
are required where applicable; weather variables remain separate sourced
factors, not a proxy for terrain. ESSENTIAL fields are conservative
acceptance requirements, not estimated effects. No transfer across
contexts, including distance or surface, until evidence and reviewed
versioned transfer policy are available. No fitted effect is inferred
from the name of a factor. The unit labels for derived indices require a
documented upstream definition, not an automatic PMU normalization.

### Actual upstream review and limitations

- #44 `f19fb8aae7129150255976c917207c37fa630d74` provides actual
  FactorMatrixV1 validation (number × versioned factor, source, cutoff and
  explicit absence). It has no authenticated identity/unit/quality/receipt
  layer; the companion TargetBinding is a **proposal** for Dev.1/3.
- #48 `bb5bc27d59bab63a6f563b7d5a42b37b9428b4af` still yields
  consultation-only public observations. Current/retrospective evidence
  cannot be upgraded to D1. Exact synthetic interop re-run; public unknown
  and ordinary populations are explicitly not targets.
- #26 `7067f6246a716ebaad3606e468ce9b63c58bf6d3`:
  `pmu_archive_reader.verify_archive_row`, `sporting_factor_evidence.factor_evidence`
  and `sporting_effects.fit_effects` reviewed. Factor evidence supplies
  race/event/availability refs and exact/proximate descriptive evidence;
  fit_effects is conservative attelé-only, verified ordinary auxiliaries,
  log1p raw gain/age transformation, conditional ranking vs incidents and
  supported associations. It does **not** export an independently verified
  learned registry with parameter intervals, learned scenario distributions,
  exact five-family context or target calibration. No conversion of these
  coefficients into latent-score effects is implemented.
- #45 `050773cb876ad9b1b29a75e5cf51d6f77429f443` cohort code checks
  calibration_artifact_sha256 in the #40 receipt; this contract binds the
  same distinct calibration artifact digest along with training/registry
  commitments. It is not a substitute for the independent ledger,
  cohort disjointness verification or the 2/30/60 protocol.
- #50 note comment 8298062608: up to ten actual distinct prior analogues
  per runner; preregistered rule digest before results consultation,
  explicit event/availability and horse identity, exact scope, retained
  counterexample flags and exclusions. Zero analogues or another context
  cannot supply course_fit. No qualitative document automatically becomes
  measured pace. `descriptive_gap_profile` keeps the entire consecutive
  gap vector and distinguishes the note's two synthetic cases with equal
  mean and 5th/6th gap. It is not a learned IAG classifier or threshold;
  #37 owns measured dynamics/validation.

**Coordination required:** Dev.3 supplies verified matrix and evidence
manifest, including exact discipline/units/context and roster identities;
Dev.1 supplies authenticated read-only verification and truly fitted
artifact plus support, uncertainty, scenarios and target calibration.
No actual learned artifacts or private D1 case are available here.
Dot must review contract semantics, binding, source authentication and
private real-course ABSTAIN recipe before any future real execution.
The examples in tests are fictional schema exercises, including all
hashes, labels, support counts, intervals and coefficients, never
inferred from race results. No paid source, odds, real predictions,
historical freeze rewrite or production engine changes.
