# Reliability fixes — December 5, 2026

This release repairs billing, saved-result identity, published game records, and touchdown-worker reliability. It does not change model weights or claim a measured improvement in betting accuracy.

## Behavior

- Persist checkout attempts before contacting Stripe. Concurrent requests and retries reuse the same customer, parameters and idempotency key; stale subscription events cannot replace a newer subscription. Account deletion checks and expires outstanding payable sessions.
- Freeze the displayed spread side, line and cover probability together. Capture the same board that users see, include saved pregame moneyline selections in the record, and append official ATS corrections without replacing original grades. Postgame observations are never backdated into pregame quotes.
- Grade saved selections from their exact player, market, side and line, independently of the current desk choice. Ambiguous legacy saves remain pending. Settlement refreshes official stats for a bounded set of saved selections, including alternatives.
- Refresh the visible schedule and expose independent touchdown access/error states. A spread cannot inherit the probability of another side or line.
- Run TD input hydration and each league/day in separate processes. Load only relevant player names, preserve started-game picks, retain completed checkpoints, and keep combined-card freshness honest when one league is incomplete.
- Omit the unused game-wide injury-report map formerly copied into every player's context. Individual availability and teammate/opponent alerts remain. A representative 330-row snapshot fell from 15.60 to 8.34 MB JSON (46.5%); a college-heavy slate saved only 5.9%, so this alone does not bound every large write.
- During a long production forecast warm, refresh odds, spreads and ATS between committed batches when the existing polling interval has elapsed. Reuse the same provider budgets and deduplication, and avoid rebuilding forecasts inside the price poll. Failed polls retain their failure records and fail the lane after completed publication work is preserved. This bounds the delay by batch completion rather than the entire warm; it does not guarantee a precise five-minute refresh if an individual batch or provider call takes longer.
- Remove the unsupported rule that reversed the raw model's spread side for disagreements of seven points or more, including its team-record exception. New large-gap selections follow the raw model's cover side and carry `ats_basis=model` into their frozen record. Existing close-gap eligibility bands and other selection overrides remain; model weights, calibration and training are unchanged. This is a consistency correction, with no measured accuracy or profitable-edge claim.
- Keep original started and published spread selections, probabilities, prices and grades. Restore published selections before the first shared board write. Saved selections opposing the model remain visible behind supported candidates, with negative support or an unknown value when provenance is missing. Signed support and explanations use the original frozen inputs, never a later forecast; original prediction snapshots and settlement records are not rewritten.

## Verification before deployment

- Full local backend run: 1,091 passed, one optional test skipped. Its sole environment failure was a missing Windows `pg_dump`; the recovery test subsequently passed using PostgreSQL 18 tools in a disposable Docker container.
- Follow-up PostgreSQL recovery and TD isolation checks: nine passed. Separate TD isolation and started-pick preservation checks: twelve passed.
- Web contracts: 58 passed. Desktop/mobile browser tests: 44 passed. Production Next.js build passed.
- GitHub CI for the initial integrity release: all 1,097 backend tests passed with no skips, plus the web and browser jobs. The follow-up context-size fix passed 60 focused tests before its own CI run.
- Commit `88b2652` passed all 1,098 backend tests with no skips and the web/browser jobs. The subsequent price-refresh change adds focused cadence, transaction visibility, failure propagation and production-injection coverage.
- The spread-policy correction passed 234 affected backend tests, 60 web contract tests and frontend typechecking. Coverage includes the Toledo/Buffalo inputs in both home/away orientations, unchanged eligibility thresholds, signed support, retained selection metadata and the first shared board write. These are software checks, not an accuracy backtest.
- Disposable runtime overlap/recovery check: 120 requests with four worker processes active, zero request failures, p95 293 ms, saved-pick preservation and restore verified. This is a local synthetic check, not production capacity certification.
- Real local FBS and NFL history/model loads succeeded in a Linux container capped at 512 MiB. Child peak RSS was 283 MiB (FBS) and 222 MiB (NFL). This does not substitute for verifying a complete production TD run.

## Observed production behavior

- The TD run started at 16:36 UTC on December 5 completed successfully in 549 seconds: four FBS picks for December 5 and twelve NFL picks for December 6, with no unavailable games or simulations. It began on `e6b5829`, before the subsequent context-size reduction. Maximum observed cgroup usage was 420.46 MiB within the 512 MiB worker limit.
- A second full TD run on `4d9a30d`, from 17:04 to 17:14 UTC, also completed all four FBS and twelve NFL games with no unavailable games or simulations. It took 601 seconds and peaked at 432.38 MiB cgroup usage. This remains close enough to the runtime and memory limits to warrant monitoring under larger slates.
- All 177 archived picks for games starting before 16:30 UTC retained the same player/probability checksum after deployment.
- Six public/account routes returned HTTP 200 without browser JavaScript errors or horizontal overflow on desktop/mobile. Some cold requests still took several seconds; these checks do not establish capacity for heavy public traffic.
- Production PostgreSQL is on schema `20261205_07`. Point-in-time recovery is available; a hosted restore drill and larger traffic-capacity verification remain separate operational work.

## Release and rollback

The API pre-deploy migration advances schema `20261205_05` to `20261205_07`, adding `billing_checkouts` and `ats_corrections`. Existing picks and grades are not rewritten. Both migrations intentionally retain financial/record audit history on downgrade.

Deploy the API and all four workers from the same tested commit, then publish the verified frontend. Verify schema, readiness, the saved record, and actual scheduled-job completion. Older application builds require a schema-compatible rollback because startup checks pin the expected revision; a blind rollback to the previous artifact is not sufficient.
