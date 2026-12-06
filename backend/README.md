# IntelliVest Backend Application Gateway

FastAPI service orchestrating the closed-loop advisory and risk ecosystem:

- `/users`: Profile management & risk tolerance classification.
- `/cashflow`: Income/expense tracking & investable surplus calculation.
- `/recommendations`: Affordability-constrained stock sizing engine.
- `/portfolios`: Portfolio holdings & PostgreSQL analytics bridge.
- `/rebalance`: SERIALIZABLE rebalance execution & closed-loop feedback engine.
- `/alerts`: Rebalance alerts and risk breach resolution.

## Running Locally
```bash
cp .env.example .env  # replace the local PostgreSQL password placeholder
docker compose up -d
.venv/bin/python -m backend
```
API Documentation: `http://127.0.0.1:8000/docs`

The API uses database-backed opaque sessions, Argon2id passwords, CSRF validation,
and per-user ownership checks. The development server binds to loopback and
rejects non-local clients. The local Vite `/api`
proxy forwards to `APP_HOST:APP_PORT` from the root `.env`; `.venv/bin/python -m backend` uses those same settings (defaults `127.0.0.1:8000`). Open the frontend
at `http://127.0.0.1:5173` and allow that origin in `ALLOWED_ORIGINS`.

`/auth/me` returns a stable per-session CSRF proof with `Cache-Control: no-store`.
It lazily upgrades existing random-proof sessions without changing their expiry,
identity, or database schema. All state-changing authenticated endpoints retain
CSRF and origin checks; cookie HttpOnly, SameSite and production Secure behavior
are unchanged. Reload browser tabs running an older frontend bundle after updating.

PostgreSQL data remains in the named Compose volumes;
`docker compose down -v` deletes that data and should not be used for routine
shutdown.


## Render production setup

Create a Python web service using the repository root. The FastAPI entry point
is `backend.main:app`. The existing root requirements file includes the API's
analytics and market-data dependencies. The deployment uses neither the
`research/` tree nor an automatic migration step.

| Render setting | Value |
| --- | --- |
| Build command | `pip install -r requirements.txt` |
| Start command (Render Free) | `uvicorn backend.main:app --host 0.0.0.0 --port "$PORT" --no-proxy-headers` |
| Health check path | `/health` |

Set the following in Render. Keep database URLs in the service's secret
environment configuration.

| Environment variable | Value |
| --- | --- |
| `PYTHON_VERSION` | `3.14.3`, the Python version used for verification |
| `APP_ENV` | `production` |
| `PORT` | Provided by Render |
| `ADVISORY_DB_URL` | Hosted advisory PostgreSQL URL |
| `RISK_DB_URL` | Hosted risk PostgreSQL URL |
| `ALLOWED_ORIGINS` | Comma-separated exact HTTPS frontend origins, without trailing slashes |
| `RENDER_FREE_EDGE` | `true` on a Free web service using its public Render hostname |

Leave `TRUSTED_PROXY_IPS` unset for Render Free. Render Free web services cannot
receive private-network traffic. Render terminates HTTPS and Cloudflare
overwrites `CF-Connecting-IP` on public ingress. Free mode uses that address
only for the login IP bucket and rejects login requests with invalid ingress
metadata. Use canonical route paths because Free mode disables automatic
trailing-slash redirects. Use the Free mode only while the service stays on
the Free plan and uses its public `onrender.com` hostname.

For other deployments, leave Free mode off. Supply verified ingress IPs or
CIDRs in `TRUSTED_PROXY_IPS` and launch Uvicorn with
`--forwarded-allow-ips "$TRUSTED_PROXY_IPS"` in place of `--no-proxy-headers`.

The 12-hour cookie is host-only, Secure, HttpOnly and SameSite=Lax in production.
Use HTTPS frontend and API custom domains under the same registrable domain,
or a same-origin proxy that preserves `Origin`, `Set-Cookie`, `Cookie` and
`X-CSRF-Token`. A direct browser request from the default Vercel domain to the
default Render domain is cross-site and will lose the session cookie on fetch.
For separate same-site domains, set Vercel's `VITE_API_BASE_URL` to the HTTPS API
origin. Verify login, refresh, an authenticated write and logout in a browser
after wiring the domains. Opaque session tokens come from the system RNG and
are stored as hashes in PostgreSQL, so there is no application signing secret.

### Hosted PostgreSQL prerequisites

- Provision two PostgreSQL databases and use the provider's appropriate private
  endpoints and TLS settings. Verify each connection from Render and use
  PostgreSQL 16 to match local development.
- On a fresh advisory database, review and apply forward migrations in order:
  `001_initial_advisory_schema.sql`, `002_phase4_gateway.sql`,
  `003_cashflow_reserve.sql`, `004_auth_sessions.sql`,
  `004_remove_pan_hash.sql`, `005_remove_pan_hash.sql`,
  `006_onboarding_progress.sql`, `007_recommendation_freshness.sql`, and
  `008_market_trend_evidence.sql`. The two PAN removal scripts are idempotent.
- On a fresh risk database, review and apply `001_initial_risk_schema.sql`,
  `002_portfolio_risk_analytics.sql`, `003_phase4_gateway.sql`, and
  `004_cvar_analytics.sql`. Both databases require `pgcrypto`. Keep
  `*_rollback.sql` out of the forward migration list. The existing
  `db/migrate.py` glob includes rollback files and has no migration ledger.
  Use an explicit, reviewed list, especially against a database with data.
- Use a migration role with schema DDL and extension privileges. Grant the
  runtime roles database CONNECT, schema USAGE, the required table
  SELECT/INSERT/UPDATE/DELETE privileges, sequence USAGE where needed, and
  EXECUTE for the risk functions the API calls. The risk runtime role also
  needs permission to refresh `mv_daily_sector_concentration` (ownership or
  membership in its owning role on PostgreSQL 16). Provision market/security
  data and run any ETL separately with its own credentials.
- The app opens one lazy psycopg2 pool per database per process, with a minimum
  of one and maximum of 12 connections each. Start with one worker and budget
  for extra connections from health checks, migrations, ETL, and any additional
  workers or replicas. `/health` uses a short connection timeout and checks
  `SELECT 1` in both databases. Independently verify the schema, runtime
  privileges and authentication flows after provisioning.
