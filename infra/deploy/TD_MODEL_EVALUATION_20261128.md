# TD model evaluation: November 28, 2026

**Decision: reject both nonlinear challengers for main-pick promotion.** The newly trained challenger improved probability scores across all candidates but selected four fewer scorers on the previously unopened, provenance-verified sample: **28/52 versus 32/52**. Better whole-pool calibration did not produce better headline picks. No model was promoted, no November 28 outcomes were used, and no parameters were changed after the new results were opened.

The machine-readable final report is tracked in [evidence/td-quality-20261128.json](evidence/td-quality-20261128.json). Git normalizes its line endings; the JSON content is identical to the local report, and both byte hashes are recorded below.

All dates below use America/Chicago. Each ranking selects the highest probability from the original candidate universe before outcomes, activity, or prices are considered. These are counterfactual evaluations on saved pregame inputs, not claims that the challenger originally issued the picks. Scorer occurrence and sportsbook settlement have separate denominators.

## Chronology and coverage

1. Reconstructed 45,903 prior-only player-game rows across 2,022 games from the local historical cache. The 2025 and early 2026 diagnostics had already been examined and are **not fresh holdouts**. Cached source revisions remain a limitation. Existing v8 reproduced 126/226 versus original 126/226 scorers in the examined 2025 period, and 209/379 versus 198/379 in examined 2026 data before November 14. Those favorable historical results were insufficient for promotion.
2. Locked a three-variant saved-snapshot study: original v3, v3 with training-center substitution for missing continuous rich features, and the existing frozen v8. A pre-outcome amendment added strict hypothetical units without changing models, dates, or selections. Export initially stopped at 26/83 games because the database entered recovery. The available slice contained 592 candidates: 12 development games on November 17-20, and 14 held-out games on November 21. It was not the complete intended November 21-27 window.
3. After that study failed, predeclared two compact training families and four blend weights per family. Fit on 24,986 rows before January 1, 2025; chose family/weight on 4,686 rows from January 1-October 14, 2025; calibrated once on 2,261 rows from October 15-31, 2025. No recent saved-game labels entered training, model choice, or calibration. All eight trials are retained in the manifest.
4. Froze the chosen model and predictions before downloading outcomes for the remaining 57 original snapshots, explicitly excluding the first 26 game IDs. Four snapshots already had empty candidate universes and were excluded before outcomes. This froze 53 games / 1,221 candidates, played November 21, 24, 26, and 27. A subsequent independent last-write audit found one snapshot written after kickoff; applying the existing pregame rule excluded that entire game and its 22 candidates. The final verified sample is **52 games / 1,199 candidates**. The original 53-game report and frozen predictions remain unchanged. Every evaluated game had complete result labels. No subsequent fitting or threshold changes were allowed.

The new model is a histogram gradient booster (160 iterations, learning rate 0.04, seven leaves, minimum leaf size 120, L2=20), blended 50% with original v3 in log-odds space, followed by positive-slope Platt calibration. The alternative was a strongly regularized logistic residual using 16 preset role, workload, and matchup features. The inference contract uses the **original `legacy_zero_v1` baseline**, exactly as fitted; it does not silently substitute the later missing-feature correction. Serialization and raw-feature/vector parity checks were exact. The saved original probability blend reproduced all 1,221 probabilities to a maximum absolute error of 5.56e-17.

## Both fresh tests retained

Lower Brier and log loss are better. Scorer counts use every eligible game, with no probability cutoff; legacy thresholded fields elsewhere in JSON reports are not the headline metric.

| First saved holdout: 14 games, 319 candidates | Scorers | All-candidate Brier | Log loss |
| --- | ---: | ---: | ---: |
| Original v3 | 9/14 | 0.150752 | 0.471095 |
| v3 with missing-feature centers | 8/14 | 0.150558 | 0.469876 |
| Existing frozen v8 | 7/14 | 0.147911 | 0.457832 |

Paired game-bootstrap 95% intervals for the change versus original:

| Variant | Hit-rate change, percentage points | Brier change |
| --- | ---: | ---: |
| Missing-feature centers | -7.14 [-21.43, 0.00] | -0.000194 [-0.002496, 0.002033] |
| Existing v8 | -14.29 [-35.71, 0.00] | -0.002840 [-0.006173, 0.000068] |

All three variants selected 7/12 scorers on the available development games. Neither correction nor v8 demonstrated improved headline selection on the held-out games.

| Previously unopened, provenance-verified follow-up: 52 games, 1,199 candidates | Scorers | All-candidate Brier | Log loss |
| --- | ---: | ---: | ---: |
| Original v3 | 32/52 | 0.152321 | 0.477267 |
| Newly trained frozen challenger | 28/52 | 0.142692 | 0.448714 |

The challenger changed one non-scorer to a scorer and five scorers to non-scorers. Its hit-rate difference was **-7.69 percentage points**, with paired 95% interval **[-17.31, 0.00]**. Its Brier difference was **-0.009630**, interval **[-0.012718, -0.006550]**. Bootstrap resampling clusters by game: 5,000 draws for hit-rate differences and 2,000 for Brier. Whole-pool predicted frequency improved from 26.83% to 20.94%, against observed 19.93%; that improvement does not establish superior ranking of the single headline player. Original published picks also scored in 32/52 games.

The preserved 53-game diagnostic, before the independent last-write check, reported original 32/53 versus challenger 28/53, and Brier 0.151112 versus 0.141359. Its hit-rate interval was [-16.98, 0.00] percentage points; Brier difference interval was [-0.012866, -0.006633]. It is retained for auditability, not used as the final provenance-verified result.

## Prices, participation, and hypothetical units

Each quote must be the originally saved quote, valid and at most two hours old at the decision. Each chosen player must have recorded participation. Picks are fixed before these checks; both/all variants must qualify on the same game. Missing activity is not settled as a losing bet, and no replacement pick is chosen after seeing participation.

| Sample | Common eligible games | Original net units | Challenger net units |
| --- | ---: | ---: | ---: |
| First study development | 10/12 | -0.366 | Centers -0.366; v8 -1.025 |
| First study held-out | 0/14 | Not estimable | Not estimable |
| New challenger verified follow-up | 9/52 | -2.604 | -1.471 |

All 14 first-holdout selected quotes were stale; original top-pick quote ages were 3.92-5.18 hours. In the verified follow-up, 43/52 games were excluded from paired units: each variant had 28 stale selected quotes and 15 missing/invalid selected prices. Each also had two selected players without recorded activity, overlapping other exclusions. The challenger gained 1.133 hypothetical units relative to original across only nine bets, and both totals were negative. The predeclared minimum of 20 common games for a units interval was not met. This is insufficient evidence of profitability, and excludes execution limits, fees, slippage, and compounding.

## Provenance and separate source correction

Saved artifact identities, capture times, available feature information times, actual kickoff times, original player probabilities, and original team allocations were checked. A game is excluded as a whole if its candidate universe cannot be reproduced; candidates are not filtered by whether they later appear in the result box. The first 26 exports include last-write timestamps. The remaining 57 initially exported only payload capture timestamps. A separate scalar-only database audit found `espn:fbs:401858528` captured at 20:14:13 UTC on November 21, with kickoff at 20:30 and a last write at 23:15:38. The pre-existing last-write rule therefore excludes it, without changing its predictions or inspecting its outcome to decide eligibility. The other 56 snapshots have last-write timestamps equal to capture times and before kickoff (four have empty pools). The final evaluator applies the separate metadata audit before opening outcomes and writes a distinct verified report; missing metadata fails closed.

The collector repair restores source drive IDs, clock, and period fields so pace and red-zone opportunities can be measured. Previously missing pace was zero-filled far outside its training distribution. That source repair is an independently justified data-quality fix, **not a tested improvement in these historical selections**. No later-collected measurements were backfilled into the frozen snapshots. The fresh failures must remain visible when evaluating any future candidate using the repaired inputs.

## Frozen artifacts and reproduction

All local artifacts are under `C:\dev\Sports bet\data\research\td-quality-20261128` (called `$research` below). They are research outputs, not production model artifacts.

| Artifact | SHA-256 |
| --- | --- |
| Original v3, normalized LF bytes | `c85ca19aded4d26ca4a24f7e71ad8da87610992dfcebcc48b3593e9835596ad5` |
| Existing v8 artifact | `c35757c1f45b7321d23d1963631e461e1771cf64fa828f03c6193017f5bb5a1a` |
| First-study frozen predictions | `7e65dd42b7ee95bbed65c4e609016cb83a56698a7824684c3d8a01330406ab3e` |
| New frozen challenger | `e13156ad72263ff5214e4dbe4bb9c6f85c174b7a781c78c1be2961596696ff4d` |
| New frozen predictions, before new outcome fetch | `23cd814fa482fed5889914cbe3a655800521b4ec6eb294a506cbc69987e16bd8` |
| Remaining source used by evaluator | `8683634f2576e91a49fb3f599da07e3eff3d4c89d4b471e8d50e8f7ed94a595e` |
| All 83 outcomes, fetched after prediction freeze | `3d4a8efbb4d009c91603836db99e0af6812d8280572cba662f0a088f15d2c3c8` |
| Independent last-write metadata audit | `d6e4bfe0b6dcf91d790c02beb33158e5b7a6a35e45003a29155e03fe896e01d5` |
| Preserved original 53-game report | `806752fc87fdf52de6b704a49a12efd0651486f67af0c31d10ffea514b51407a` |
| Final 52-game local report, Windows line endings | `18b123d11d79c6f4bfae6144a693ff9dd861381b463a38485f3722c02be07d64` |
| Tracked 52-game report, Git-normalized LF bytes | `beff571303eae758249de7608fc79aa74d86668adf6596a826ff34edcee1be4e` |

The full reports and plans are `probability-report.json`, `saved-hypotheses-plan-v2.json`, `fresh-saved-available26/saved-hypotheses-report.json`, `two-family-challenger/frozen-manifest.json`, and `two-family-challenger/examined-diagnostics.json`. The final result is **`two-family-challenger/unopened57-evaluation/report-provenance-verified.json`**; the original 53-game diagnostic remains `report.json` in that directory. The metadata evidence is `saved-remaining57-last-write-audit.json`. The original first-26 outcome file remains `historical-outcomes.json`; later results are in `all83-outcomes.json`. Complete per-player predictions are retained beside each report. The source file for the final evaluator is specifically `saved-source-unopened57.json`.

Recompute the report from fixed weights and snapshots without fitting:

```powershell
$workspaceRoot = 'C:\dev\Sports bet'
$releaseRoot = Join-Path $workspaceRoot 'tmp_td_v7_release'
$env:PYTHONPATH = "$releaseRoot\packages\core;$releaseRoot\scripts"
$python = Join-Path $workspaceRoot '.venv\Scripts\python.exe'
$research = Join-Path $workspaceRoot 'data\research\td-quality-20261128'
& $python "$releaseRoot\scripts\evaluate_frozen_td_challenger.py" `
  --root $workspaceRoot `
  --source "$research\saved-source-unopened57.json" `
  --exclude-source "$research\saved-source-available26.json" `
  --model "$research\two-family-challenger\frozen-challenger.joblib" `
  --output "$research\two-family-challenger\unopened57-evaluation" `
  --outcomes "$research\all83-outcomes.json" `
  --saved-write-metadata "$research\saved-remaining57-last-write-audit.json"
& $python -m pytest "$releaseRoot\tests\test_saved_td_hypotheses.py" `
  "$releaseRoot\tests\test_frozen_td_challenger.py" -q `
  --basetemp "$workspaceRoot\tmp_td_quality_review_tests"
```

The evaluator refuses changed artifact hashes, feature ordering, plans, or already frozen predictions; it writes predictions before opening outcomes. Training refuses to overwrite a frozen artifact. Fourteen focused tests passed, covering these contracts, future information, actual kickoff/last-write boundaries, metadata identity and timing, missing metadata, preservation of the earlier report, whole-game exclusion, date handling, exact baseline reproduction, and participation-aware paired units. These checks establish evaluation integrity, not an improvement in prediction quality.
