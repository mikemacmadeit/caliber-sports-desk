# Release operations checks

Updated December 5, 2026. These commands prepare evidence; they do not configure a
host, deploy, send alerts, copy customer data, or prove current production health.
Run against the reviewed release commit. The current Alembic head is
`20261205_07`, including persisted checkout attempts and append-only ATS corrections.

## Readiness monitoring

Use `/health` for service routing and `/ready` for scheduled-job freshness.
The latter checks missing/failed/stalled/overdue jobs, near-kickoff prices, TD
coverage and required shared college inputs. A healthy process can still have an
unhealthy data pipeline. Render's checked-in health path is only `/health`.

```powershell
python scripts/check_release.py --api-url https://<api> --output artifacts/release-check.json
python scripts/check_release.py --api-url https://<api> --ready-only --max-response-ms 10000 --output artifacts/readiness-check.json
```

The full probe also verifies anonymous account access is private/no-store and
interactive API documentation is disabled. Both commands exit nonzero on timeout,
unexpected status, invalid JSON or an `ok` field other than `true` on health/readiness.
The response budget is configurable; the example is not an agreed production SLO.

Configure the chosen external uptime runner to poll `/ready`, or run the second
command on its schedule and alert on a nonzero exit. Record the URL, cadence,
failure/recovery thresholds, destination and responsible operator in the release
record. Demonstrate one controlled staging job failure and one recovery reaching
that destination. Do not treat in-app banners or process-local telemetry as proof
of external notification. No external monitor or recipient was configured or
contacted in this work; provider-side settings remain unverified.

## Retained backups and restore

`DATABASE_URL` must come from the configured environment, never command arguments.
Archives contain private data and belong outside Git with restricted access. Keep
the archive and its adjacent `.json` manifest together when using the chosen
off-host retention destination. No destination or retention policy is assumed.

```powershell
python scripts/db_recovery.py backup <protected-path>/release.backup --output artifacts/backup-report.json
# Verify the copy retrieved FROM retained storage, not only the original source file.
python scripts/db_recovery.py verify-backup <retrieved-path>/release.backup --max-age-hours 24 --output artifacts/retained-backup-check.json
# RESTORE_TEST_URL must name a NEW disposable local database.
python scripts/db_recovery.py restore-drill <retrieved-path>/release.backup --url-env RESTORE_TEST_URL --output artifacts/restore-report.json
```

Verification checks manifest format, checksum and timestamp/age without opening
the source database. Choose an age budget consistent with the adopted backup
cadence. A successful age check does not prove off-host retention or recoverability.
The restore drill additionally verifies table counts from the consistent snapshot;
automated tests verify account sessions and original published prices after restore.
SQLite connections are explicitly closed so drills can clean up on Windows.
PostgreSQL requires matching client/server versions and an empty localhost database
ending `_restore_test`; existing databases are never overwritten. Older archives
can still be deliberately selected for a restore drill.

Retain successful download/check/restore evidence from the actual hosted backup,
including when and where it was retained and the approved recovery objectives.
The repository has no evidence yet of those hosted settings or a hosted-copy drill.

## Concurrent runtime smoke and staging load

```powershell
python scripts/check_runtime_overlap.py --output artifacts/runtime-overlap.json
python scripts/benchmark_saved_board.py --output artifacts/saved-board-performance.json
```

The first command creates a temporary SQLite database and 64 synthetic published
picks, starts a real loopback HTTP API and four separate worker processes, and
issues 120 requests at concurrency eight. Workers use the production lane locks,
durable job runner, snapshot writes and ledger settlement. External socket
connections are denied; providers/model computation are not executed. It verifies
all four workers overlap requests, a persisted failure yields `/ready` HTTP 503,
recovery yields healthy HTTP 200, the saved selection is unchanged, and a backup
restores with matching counts. Processes and temporary data are cleaned up.

The December 5 local run passed with zero failed requests, all 120 overlapping
four worker processes, p95 366 ms, and 71 tables/290 rows restored. These are local
regression measurements, not production capacity evidence. The default 5-second
p95 ceiling is a configurable smoke-test guard. The second command separately
exercises 1,000 synthetic settled records in-process. CI retains the overlap JSON
and backend JUnit evidence for 14 days, including PostgreSQL recovery test results.

For an approved staging target, the existing bounded read-only load tool accepts
only explicitly allowed hosts and saved-data routes:

```powershell
$env:CALIBER_LOAD_TEST_HOSTS = '<staging-api-host>'
# CALIBER_LOAD_TEST_TOKEN may be set in the environment for authenticated reads.
python scripts/check_latency.py https://<staging-api-host> --path '/v1/published/history?limit=100' --requests 120 --concurrency 8 --p95-ms <agreed-budget>
```

Run alongside complete scheduled lanes using representative NFL/FBS data and
actual host/DB limits. Record each lane's completion, errors, p95, database memory
and connection peaks, plus failure recovery. Do not run against production merely
because it is reachable. The November 16 incident record reports a DB restart and
11 failed requests during worker overlap; OOM was suspected, not confirmed. The
later isolated pool retest and this SQLite smoke do not close that production
contention question. Full provider/model workload and hosted limits remain open.

## Candidate evidence

The December 5 UI baseline passed a production build and 20 desktop/mobile browser
cases (`docs/ui-cleanup-20261205.txt`, `artifacts/browser-validation-final.log`).
Those results predate the current follow-up fixes. Rerun backend, `test:web`,
production build and browser suites on the final candidate; CI now includes the
maintained `apps/web/tests` suites and the disposable overlap check. Archived
November handoffs are historical evidence, not current hosted-state assertions.
