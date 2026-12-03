# Deployment entry point

Use [PRODUCTION_PIPELINE.md](PRODUCTION_PIPELINE.md) for the current services, shared PostgreSQL database, migrations, worker lanes, schedules, and health checks. Use [RELEASE_READINESS.md](RELEASE_READINESS.md) for verification, recovery, rollback preparation, and remaining launch evidence.

The web application runs on Netlify; the API and scheduled workers run on Render. For the existing installation, the pipeline document identifies existing resources and the adoption blueprint. Do not provision a second database or duplicate scheduled jobs from the generic new-installation template.

Production requires `APP_ENV=prod`, a shared PostgreSQL `DATABASE_URL`, HTTPS `WEB_ORIGIN` values, and matching `AUTH_PROXY_SECRET` values on web and API. The web host's `API_URL` must point to the API. Keep credentials in service settings. Run `python scripts/check_release_config.py` in the configured API environment; it reports missing setting names without printing their values.

Deploy a reviewed, committed revision consistently across web, API, and workers. Run `python -m spe.db.release` as the API pre-deploy command. Verify `/health`, `/ready`, completed worker runs, account access, and unchanged saved records after rollout. Production disables interactive API documentation; `/docs` is not a production health check.

The prototype schedules and hosting price estimates have been removed. Repository tests and local recovery drills do not themselves verify a live deployment or enable third-party services.
