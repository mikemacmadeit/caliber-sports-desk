# Local production-readiness work

Updated December 5, 2026. These changes are local and have not been deployed. Current operator commands are in [OPERATIONS_CHECKS.md](OPERATIONS_CHECKS.md).

## Implemented

- Account requests release their loading state after a timeout and show retryable
  failures. SMTP uses verified TLS and an eight-second operation budget. Billing
  creation, portal, and confirmation requests are rate limited.
- Origin checks accept the actual web authority, including local loopback, and
  reject foreign origins. Direct API cookie mutations receive the same boundary;
  arbitrary authorization headers cannot bypass it. Paid ATS AI generation
  requires an administrator and a rate-limit allowance before generation.
- Public yearly totals expire after 30 seconds and coalesce simultaneous fetches.
  Research forms prevent stale results and duplicate touchdown players. Scorer
  cards keep the API's selected identity; browser rules cannot replace its name
  and odds independently of the saved pick.
- Settlement revisits a bounded rotating slice of historical finals so late box
  revisions can append auditable corrections. Targeted rechecks are supported.
  Original picks and settlements remain intact.
- Browser tests cover signup, verification, password recovery, subscription
  activation/cancellation, logout, invalid sessions, outages, stalled requests,
  and desktop/mobile layouts. They use disposable databases. Email and payment
  provider boundaries are simulated; account and subscription logic is real.
- CI includes frontend contracts, production build, browsers, PostgreSQL migrations
  and regressions, and dump/restore with matched PostgreSQL clients. Browser failure
  traces are retained for seven days.
- TD selection now separates a qualified recommendation, a research candidate,
  and the true most likely scorer. Recorded scoring work, current availability,
  provider-timestamped odds, conservative return, and model approval govern the
  recommendation. Explanations preserve evidence, the actual comparison and risk.
- V6 decisions retain immutable pregame receipts. Only qualified recommendations
  contribute to their betting returns; the public record no longer merges bundled
  unverified archives. Details cannot reuse an older snapshot after a card refresh.
  See [TD selection and evaluation](TD_SELECTION.md) for the policy and audit.

## Verification

Run from the repository root with project dependencies installed:

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider
npm.cmd run test:web
npm.cmd run web:build
npm.cmd run test:browser:build
npm.cmd run test:browser
```

The November 28 baseline backend run passed **850 tests**, with **17 skipped** for absent
integration environments or optional resources. Frontend contracts passed **18
tests**. Both normal and isolated production builds passed. The desktop/mobile
browser suite passed **10 tests**. PostgreSQL execution must pass hosted CI
before release; the local PostgreSQL service was unavailable during this work.

December 5 UI baseline: the isolated production build and all **20 desktop/mobile
Playwright cases** passed, including account flows with simulated providers,
mobile-menu keyboard behavior, preserved filters, Props tabs and Results calendar.
See `docs/ui-cleanup-20261205.txt` and `artifacts/browser-validation-final.log`.
These results precede the current follow-up fixes; final candidate CI must rerun.

The dormant browser TD fallback selector and its unused calls view have now been
retired. The maintained `apps/web/tests` suites are part of `npm run test:web`;
live server-selected card contracts remain in place. CI also runs the disposable
API/worker overlap and readiness-failure/recovery/restore smoke, retaining its JSON
report and the backend JUnit results for 14 days.

Browser builds use `apps/web/.next-test`; the development server uses `.next-dev`,
and production uses `.next`. This prevents a running development server from
overwriting production manifests. Install
Chromium once with `npx playwright install chromium` if absent; CI installs its
Linux dependencies. The test API binds only to loopback and is not a production
entry point. Browser email/payment tests do not prove real provider delivery.

## Performance and model evidence

```powershell
.\.venv\Scripts\python.exe scripts/benchmark_saved_board.py --output data/release_readiness/performance.json
.\.venv\Scripts\python.exe scripts/release_model_audit.py data/caliber.db --output data/release_readiness/model-audit.json
```

The local performance run made 120 requests at concurrency eight against the real
ASGI application and disposable SQLite with 1,000 synthetic settled picks. No
requests failed. Measured p95 was approximately 319 ms for history, 789 ms for
yearly totals, and 46 ms for day lists. These measure local application behavior,
not production capacity or network/provider latency.

The read-only model audit deduplicated 10,431 pregame player/game/model observations
into 18 model/league groups. No group passed every evidence gate: sufficient
settled games and paired-market observations, plus a game-clustered confidence
interval showing Brier-score improvement. Calibration bins are also reported.
Missing evidence does not prove a model is bad; this audit cannot establish a
reliable betting advantage. It does not train/promote models or alter picks.
Stored timestamps do not independently prove that every feature was available
historically, or that a local model version matches production.

Bundled historical ledger additions are excluded from authoritative UI totals.
The new v6 decision audit found zero accepted receipts and excluded 162 legacy
snapshots; no prospective profit or calibration improvement is established yet.
It preserves exact model/simulation/configuration identity and compares selectors
on the same games at their original prices. It can fit an offline chronological
calibration candidate when adequate evidence exists, but never promotes a model.

## Backup and restore drill

`scripts/db_recovery.py` reads connection URLs from environment variables rather
than command-line arguments. Backups contain private account data; store them
outside Git in access-controlled storage and retain an off-host copy.

```powershell
# DATABASE_URL comes from the configured environment.
.\.venv\Scripts\python.exe scripts/db_recovery.py backup data/release_readiness/release.backup
# RESTORE_TEST_URL identifies a NEW disposable local database.
.\.venv\Scripts\python.exe scripts/db_recovery.py restore-drill data/release_readiness/release.backup --url-env RESTORE_TEST_URL
```

SQLite restore targets must be nonexistent files ending `_restore_test.db`.
PostgreSQL targets must be empty localhost databases ending `_restore_test`;
PostgreSQL clients must match the server version. The archive checksum and table
counts from a consistent backup snapshot are verified. Automated recovery tests
also verify account sessions and original published picks after restoration.
SQLite recovery ran locally, including clean connection closure on Windows; the PostgreSQL counterpart is configured in CI. Retained copies can now be checked with `verify-backup` for checksum and age before a restore drill; see OPERATIONS_CHECKS.md.
Never use an existing production database as the drill target.

## Release and rollback preparation

```powershell
.\.venv\Scripts\python.exe scripts/check_release_config.py
.\.venv\Scripts\python.exe scripts/release_manifest.py --output data/release_readiness/release-manifest.json
```

Preflight validates the configured API environment without printing secrets. It
cannot inspect matching web-host settings. The manifest records the commit,
required schema revision, dependency/model fingerprints, and rollback checks.
A dirty checkout is marked nondeployable: commit reviewed changes and regenerate
before deployment. Preserve the previous verified release manifest as a rollback
target.

If rollout fails, redeploy that previously verified compatible commit across web,
API, and all four worker lanes. Preserve the database and immutable records; do
not automatically downgrade migrations or reset data. Verify schema compatibility,
backup recoverability, `/health`, `/ready`, subscriber access, and unchanged records.
A real hosting rollback was not performed during this local work.

## Evidence still required for launch

The historical November 28 v7 college integration passed 954 backend tests (17 environment-
dependent skips), 19 web contract tests, TypeScript, an optimized browser build,
and 12 desktop/mobile browser tests in the working checkout. This includes the
actual generator-to-receipt-to-public-card path and response-only injury checks.
See [TD_SELECTION.md](TD_SELECTION.md) for the college rules and limitations.

The frozen November 28 research replay covered 49 of 53 exported games: 35
research selections, 14 forecast fallbacks, and 27 changed names among the 45
originally published picks. Eight research choices also remained the highest-
chance scorer. Four games lacked usable frozen universes. As of 21:58 UTC, 14
paired final games returned -4.74 hypothetical research units versus -3.10 for
the snapshot baseline. This does not demonstrate improvement; inputs and
original picks remained unchanged, and the rerun issued no approved bets.
Legacy snapshots carried an envelope model hash but lacked candidate-level hash
verification, so this replay is not prospective validation evidence.

- Passing hosted CI, including the actual PostgreSQL recovery drill.
- Actual staging email delivery, provider checkout, webhook replay, cancellation,
  and account entitlement checks.
- Completed scheduled lanes with production-sized data and host memory limits;
  an external uptime/alert destination and off-host backup retention.
- Matching deployed revisions, environment preflight, and rollout smoke checks.
- Prospective model evidence; this work does not establish validated profitability.

These external checks remain distinct from the completed local verification.
