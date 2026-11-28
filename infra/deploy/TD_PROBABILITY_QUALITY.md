# TD probability inference correction

The selection engine cannot establish value from a probability that is distorted
by missing inputs. This change corrects two observed data-handling errors and
identifies the changed inference separately from the fitted model. It does not
promote a model or establish improved prediction or betting performance.

## Observed defects

The saved November 28, 2026 college candidate export contained 1,172 candidates.
Every candidate had missing `offense_pace` and `defense_pace`. The shipped FBS v3
artifact reported approximately complete historical coverage for those features,
with training means near 29 seconds per play.

The previous feature vector converted missing measurements to zero. A missing
pace therefore became approximately minus six training standard deviations. The
two fitted negative coefficients together added about 0.421 to the player-model
logit. This was a false input signal, independent of the target games' outcomes.
The team-scoring model also consumed those missing measurements as zero.

Separately, the evidence exporter used `COUNT(DISTINCT drive_id)` for red-zone
trips. With every drive identifier absent, SQL returned zero. That did not
establish that the team had made zero red-zone trips. The exporter now requires
adequate field-position and drive-identifier coverage before publishing the trip
count or TD conversion rate. A complete observed game with no trips retains zero.

Historical saved zeroes are not retrospectively reinterpreted as missing. Older
records may lack the provenance needed to distinguish the two cases. Original
saved predictions and the November 28 replay remain unchanged.

## Recovering actual source measurements

The SportsDataverse college source already contains `drive.id`, `period`,
`clock.minutes`, and `clock.seconds`. The previous loader omitted those columns.
The collector now retains them and computes regulation pace from 1–60 second
intervals within the same drive and quarter, excluding nullified plays, kneels,
spikes and conversions. It never invents drive boundaries. Partial drive or clock
coverage leaves pace unknown; measured games with no red-zone trips retain zero.

The source supplement joins exact canonical game, team, opponent and kickoff
identities. It fills missing pace and replaces untrusted red-zone count/rate pairs
with measurements from one feed, preserving already measured pace. Source fields,
coverage and observation times remain attached. The effective observation time is
the later of the two feeds, so newly recovered facts cannot enter an earlier live
prediction. The semantic version `sportsdataverse_drive_clock_v1` forces a worker
refresh even when an older evidence file's modification time still looks fresh.

A read-only check of the cached 2026 source found 123,888 plays and 706 matched
completed games (1,412 team-games). Pace was measurable for 1,404 team-games;
eight lacked a qualifying interval. Red-zone trips were measurable for all 1,412,
including 60 observed zero-trip games. These are source-coverage results, not
prediction improvements. The cached file was observed on November 14 at
22:22:22 UTC; this check did not refresh production inputs or rewrite saved picks.

## Inference contract

`training_center_missing_rich_v1` replaces absent or nonfinite continuous rich
features with the corresponding fitted player-model training center. A linear
player feature then contributes its neutral centered value. Finite measurements,
including observed zero, remain unchanged. Coverage and other binary indicators
retain their existing semantics. Raw measured feature dictionaries are preserved.

The team allocation uses the same fitted centers for its shared rich features.
Existing artifacts do not contain separate team-feature centers. Diagnostics
therefore identify the approximation as `player_model_training_centers`; it is
not described as a calibrated team-model imputation. Allocated plus unassigned
touchdowns continue to equal the team forecast.

`legacy_zero_v1` remains available through the `missing_policy` argument to
`predict`, `combined_prediction`, and `AllocationHistory.allocate`. Historical
comparisons must pass the original policy to both allocation and player
prediction when reproducing old behavior.

Every current forecast carries:

- `inference_policy_version`
- `inference_policy_sha256`
- `probability_inference`, including the exact replaced fields and values,
  `changed_inference`, and `validation_status`

The policy hash includes its version, eligible feature names, and fitted centers.
It is separate from `model_artifact_sha256`. Combined diagnostics retain distinct
player and team records under `desk_analysis.combination.inference_diagnostics`.
New evidence also saves `matchup_evidence_coverage`, including measured-game
counts and source-game field, drive, and clock coverage. Unknown coverage stays
unknown.

## Approval, simulation, and saved picks

When replacement occurs, the validation status is
`unvalidated_missing_feature_inference`. Forecast model/play approval is disabled.
The selector rejects an inherited conservative range or approval from the older
inference chain. Research remains an unvalidated point estimate.

The NFL simulator's existing calibrator is bound to model weights, not this
changed inference policy. When inputs were replaced, the simulation stage
retains the corrected baseline and records an unavailable simulation rather
than overwriting it through the older calibration. An independently validated
calibration for the complete changed chain is required before promotion.

Pregame cache reuse requires matching inference-policy version and hash as well
as the existing model, input, and selection checks. The local scoring signature
includes the inference contract. A direct saved-card read withholds upcoming
rows with an outdated or unavailable contract, reports `Forecast update queued`,
and exposes `coverage.inference_refresh_pending`. Reading the card does not fetch
provider data or run the model. The scheduled worker performs the refresh.

Started-game selections are preserved before loading the current model or its
inference contract. Original snapshots and receipts are not rewritten by these
response checks.

## Verification

Regression tests cover missing versus observed zero, nonfinite measurements,
full-input parity with the original model, distinct policy hashes, team TD mass,
approval blocking, source coverage, simulator fallback, pregame cache invalidation,
read-only saved-card handling, and started-game preservation.

The complete backend suite passed after these changes: **1,065 passed and 17
skipped**. Skipped checks require services not available in that local run.
Software tests establish the data-handling behavior, not improved prediction
accuracy. See [the chronological model evaluation](TD_MODEL_EVALUATION_20261128.md)
for the separate empirical results, including rejected alternatives. The repaired
source pipeline still needs future observations and outcomes before its predictive
effect can be established.
