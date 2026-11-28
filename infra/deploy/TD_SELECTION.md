# TD selection and prospective evaluation

The card separates a scoring forecast from a betting recommendation. The highest
estimated scorer can be the recommended pick. A different player can earn that
slot when measured scoring work, a supported football case, the actual offered
price, and the probability evidence together justify the choice. A larger payout
or a larger numerical edge alone is insufficient.

## Decision contract

`scoring_case_v8` preserves these distinct fields (v6/v7 receipts remain readable):

| Field | Purpose |
| --- | --- |
| `most_likely` | The highest estimated scoring chance in the eligible candidate universe. |
| `baseline_selected` | The original college v6 highest-chance forecast, or the prior NFL role-supported forecast, frozen for fair comparison. |
| `research_candidate` | The proposed role, matchup and price choice before model approval. |
| `recommended_bet` | A qualified recommendation, or null when the evidence/model gates do not permit a bet. |
| `selected` | The qualified recommendation or original eligible baseline forecast; unapproved research cannot replace the headline. |
| `runner_up` | A distinct alternative when supported; it is not a requirement to force a second bet. |

Football evidence uses recorded goal-line carries, scoring-area receiving work,
role continuity, opponent results against the relevant scoring path, and supported
quarterback/game context. Missing coverage-shell, individual-corner and upcoming
play-call information must remain missing. A matchup already included in the
forecast must not receive a second unexplained probability bonus.

Version 8 retains the original eligible forecast when no qualified recommendation
exists. Rejecting a favorite's price produces a no-bet assessment, not an automatic
switch to a lower-probability player. The separate `research_candidate`,
`research_runner_up`, and `research_comparison` retain the challenger and its
evidence. `headline_policy` records why research was not promoted. Known inactive
players are excluded from both the baseline and challenger pools.

This corrects v7's use of an unvalidated research ranking as the main card. Passing
implementation tests does not validate the editorial ranking or establish better
prediction performance. The frozen November 28 v7 replay remains unchanged.

The research rank and scenario low/high values are not probabilities learned from
new evidence or statistical confidence intervals. The existing NFL v11 candidate
in `deploy/runtime-data/parquet/models/nfl_desk_combined_v11_candidate.json`
records `promotion_gate_passed: false`. Selection changes do not override that
failure or establish profitability. The exact model, simulation and calibration
chain needs its own evidence.

## College selection in v7

College rows now use their actual saved box-score and play-by-play evidence;
missing NFL scoring-path calculations no longer erase a measured college case.
The collector saves canonical team identities and the latest two prior team games,
with source and observation times. Missing target coverage stays unknown, while
an observed zero remains zero. Team opportunity denominators retain plays whose
player identity is unknown. Box revisions observed after the prediction cutoff
cannot enter a pregame calculation.

Current role requires two measured team games and at least six carries, four
measured targets, or three receptions per game. Receptions never become targets.
A recent verified scoring-area case additionally requires qualifying scoring work
in both recent games. Historical measured work can support a provisional case
when at least two measured games average 0.5 carries inside the five or one
carry/target inside the 20. Historical aggregates never prove recent repetition.
Smaller observations remain visible as facts but do not qualify the case alone.

A documented opponent rushing/passing EPA benchmark can support a matchup case
when the opponent has at least two measured games, the league comparison contains
at least eight defenses, and the opponent is at or above the 75th percentile for
EPA allowed. That is a broad rushing/passing matchup, not evidence about coverage
shells, particular defenders, goal-line packages or position-specific TD rates.

The separate college research challenger requires a fresh, source-timestamped quote,
supported football evidence, and positive estimated return. Declared editorial
limits exclude prices longer than +500, unvalidated estimates below 35%, and
prices of -200 or shorter with less than three percentage points of model edge.
Among qualifying cases, stronger recent evidence and measured matchup support
come first. Within the same support level, the higher scoring chance remains
preferred when estimated return differs by less than 0.10 net units per unit
risked. A material price improvement or stronger football evidence can earn an
alternative the lead. Runner-up selection uses the same rule.

These thresholds are explicit product preferences, not fitted, validated or
optimal betting rules. They were chosen to prevent unsupported lottery-ticket
selection, not fitted against the replay's results. An alternative outside the
main-card rules may remain visible with its exclusion explained.

Without a validated college scenario range, the research price comparison uses
the unchanged point probability and says so. Conservative probability, return
and minimum-price fields stay null; explanations cannot resurrect an invalid
range from underlying path data. Unknown playing status remains provisional;
unresolved injuries and known absences block research selection. Newly reported
unresolved injuries also withhold a cached research pick pending refresh without
altering its original receipt.

Approved bets still require confirmed availability, repeated recent scoring-area
work, approved model/simulation gates and a validated FBS scenario with positive
conservative return. A research choice never contributes profit or ROI to the
approved betting record. Old prospective caches refresh to v8 before kickoff;
started games retain their original saved picks. Retrospective reruns write
separate research reports.

The card retains the highest-chance scorer separately and explains why the main
choice beat that player and its runner-up. A favorite may win the main choice;
a game may have no qualifying research choice. Neither outcome forces a pick.

## Frozen evidence

The writer saves the complete pregame candidate universe and full decision in
immutable `BoardSnapshot` keys beginning `td-decision-receipt-v1:`. The mutable
`td-pregame-candidates-v1:` record remains a latest-snapshot convenience. Receipts
carry `schema_version: td_decision_receipt_v1`, explicit prospective markers,
game/league, capture time, information cutoff, scheduled kickoff, base-model hash,
simulation configuration and calibration hashes, policy version, and original
candidate forecasts/quotes. Saving a receipt does not authorize a bet.

The probability chain also records `inference_policy_version` and
`inference_policy_sha256`. Every candidate and its nested inference diagnostics
must agree. Legacy receipts without this metadata stay separate from corrected
inference even when their fitted model weights match. The missing-input repair,
source coverage and cache rules are documented in [TD_PROBABILITY_QUALITY.md](TD_PROBABILITY_QUALITY.md).

Only receipts with `data_cutoff <= captured_at < kickoff_utc` are evaluated.
Candidate model hashes and cutoff times must agree with the envelope. Simulation
completion must precede capture when that time is supplied. The decision must
reference the same frozen candidates and probabilities. A capture made after the
actual stored kickoff, a replay, a mismatched model, or an unverified legacy
snapshot cannot supply prospective strategy evidence.

These checks preserve provenance; they do not independently authenticate every
upstream data source. Never relabel a historical reconstruction as prospective.
Legacy snapshots without the v6 decision cannot be used to invent what v6 would
have selected before kickoff.

## Running the audit locally

From the repository root in PowerShell:

```powershell
& '.\.venv\Scripts\python.exe' -B scripts/audit_td_decisions.py data/caliber.db --fit-calibration --output data/release_readiness/td-decision-audit.json
& '.\.venv\Scripts\python.exe' -B -m pytest -q -p no:cacheprovider --basetemp tmp_td_decision_eval tests/test_td_decision_evaluation.py
```

The CLI opens SQLite using `mode=ro`, enables `query_only`, and reads receipts and
stored results inside one read transaction. It makes no provider calls, executes
no migrations, writes no database rows, changes no forecasts, and promotes no
artifact. Only the requested JSON report is written. An optional
`--expected-model-sha256` restricts evidence to an exact base-model artifact.

The first local audit found 162 legacy candidate snapshots and zero acceptable v6
decision receipts. All 162 were excluded as unverified legacy evidence. No
calibration was fitted, no model was promoted, and no new profitability claim is
supported. This is expected for a newly introduced policy; future pregame captures
must accumulate real outcomes. Re-run the command for current counts.

## How to read the report

1. Evidence is grouped by league and the exact model, simulation configuration,
   simulation calibration, and policy chain. Different chains are never pooled.
   The latest valid pregame capture for each game/chain is selected before looking
   at outcomes; an older successful choice cannot replace a newer pending one.
2. Full-candidate calibration reports Brier score, log loss and reliability bins
   across the entire frozen candidate universe. Selected-pick calibration appears
   separately. Selecting easier players cannot be presented as an improvement in
   the model's accuracy across all players.
3. Each decision lane reports coverage/passes, position and price groups, original
   fresh-price coverage, pending results, voids, net units, ROI and drawdown. A
   fresh quote must have a recorded book, valid American odds and original quote
   timestamps no more than two hours before the forecast cutoff. Missing prices
   are excluded; prices are never reconstructed from probabilities or later odds.
   Coverage is conditional on games with a valid frozen candidate universe and a
   named baseline/most-likely selection. Games with no eligible baseline do not
   enter this denominator. This report does not measure total scheduled-game
   coverage; `coverage_scope` makes that limitation explicit.
4. The paired comparison uses the same games and model universe where both
   baseline and research selections have fresh prices and resolved outcomes.
   Missing prices, a pass, or unresolved participation cannot silently become a
   loss or disappear from the coverage counts. Comparisons of each lane's entire
   return history involve different exposure and should not be mistaken for the
   paired test.
5. Units assume one unit risked per selection. A win returns the original price's
   profit, a loss costs one unit, and a void returns the stake. ROI uses resolved
   non-void risk. Drawdown aggregates simultaneous kickoff blocks; this is not an
   intragame bankroll or real-execution simulation.
6. Only final/post outcomes enter calibration. Confirmed inactivity and cancelled
   games are void; unconfirmed participation remains unresolved. Missing boxes
   never create a loss. Passing touchdowns do not count as an anytime touchdown.
7. The report supplies 1,000-resample game-clustered intervals only with at least
   20 games. Several players in one game are correlated. Twenty games is an
   interval-reporting floor, not a profitability or production-approval threshold.

## Optional calibration candidate

`--fit-calibration` is a research report option, not a serving change. It uses
full-candidate forecasts from one exact chain, splits chronologically by kickoff
with all players from a game and simultaneous kickoff block kept together, and
fits the existing numerically stable Platt calibrator on the earlier partition.
The later partition is untouched until evaluation.

The fitter requires at least 60 settled games, at least 400 training and 200
held-out player-games, 20 held-out games, and at least 20 wins and losses in each
partition. It rejects a negative slope. It reports original and recalibrated
held-out Brier/log loss and a paired game-clustered Brier interval. It never
overwrites an artifact or sets a promotion gate true, even if those metrics improve.

This is an offline candidate fit using stored final evidence. It does not claim
that the fitted coefficients existed at the historical held-out kickoffs. The
candidate still needs independent future validation and explicit review before
use. If these sample gates fail, the report says `insufficient_evidence` and fits
nothing. Lower retrospective error alone is not proven betting advantage.
