# Reliability fixes — December 5, 2026

This release repairs billing, saved-result identity, published game records, and touchdown-worker reliability. It does not change model weights or claim a measured improvement in betting accuracy.

## Behavior

- Persist checkout attempts before contacting Stripe. Concurrent requests and retries reuse the same customer, parameters and idempotency key; stale subscription events cannot replace a newer subscription. Account deletion checks and expires outstanding payable sessions.
- Freeze the displayed spread side, line and cover probability together. Capture the same board that users see, include saved pregame moneyline selections in the record, and append official ATS corrections without replacing original grades. Postgame observations are never backdated into pregame quotes.
- Grade saved selections from their exact player, market, side and line, independently of the current desk choice. Ambiguous legacy saves remain pending. Settlement refreshes official stats for a bounded set of saved selections, including alternatives.
- Refresh the visible schedule and expose independent touchdown access/error states. A spread cannot inherit the probability of another side or line.
- Run TD input hydration and each league/day in separate processes. Load only relevant player names, preserve started-game picks, retain completed checkpoints, and keep combined-card freshness honest when one league is incomplete.
- Omit the unused game-wide injury-report map formerly copied into every player's context. Individual availability and teammate/opponent alerts remain. A representative 330-row snapshot fell from 15.60 to 8.34 MB JSON (46.5%); a college-heavy slate saved only 5.9%, so this alone does not bound every large write.

## Verification before deployment

- Full local backend run: 1,091 passed, one optional test skipped. Its sole environment failure was a missing Windows `pg_dump`; the recovery test subsequently passed using PostgreSQL 18 tools in a disposable Docker container.
- Follow-up PostgreSQL recovery and TD isolation checks: nine passed. Separate TD isolation and started-pick preservation checks: twelve passed.
- Web contracts: 58 passed. Desktop/mobile browser tests: 44 passed. Production Next.js build passed.
- GitHub CI for the initial integrity release: all 1,097 backend tests passed with no skips, plus the web and browser jobs. The follow-up context-size fix passed 60 focused tests before its own CI run.
- Disposable runtime overlap/recovery check: 120 requests with four worker processes active, zero request failures, p95 293 ms, saved-pick preservation and restore verified. This is a local synthetic check, not production capacity certification.
- Real local FBS and NFL history/model loads succeeded in a Linux container capped at 512 MiB. Child peak RSS was 283 MiB (FBS) and 222 MiB (NFL). This does not substitute for verifying a complete production TD run.

## Release and rollback

The API pre-deploy migration advances schema `20261205_05` to `20261205_07`, adding `billing_checkouts` and `ats_corrections`. Existing picks and grades are not rewritten. Both migrations intentionally retain financial/record audit history on downgrade.

Deploy the API and all four workers from the same tested commit, then publish the verified frontend. Verify schema, readiness, the saved record, and actual scheduled-job completion. Older application builds require a schema-compatible rollback because startup checks pin the expected revision; a blind rollback to the previous artifact is not sufficient.
