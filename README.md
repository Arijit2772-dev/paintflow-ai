# PaintFlow.ai

[![CI](https://github.com/Arijit2772-dev/paintflow-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/Arijit2772-dev/paintflow-ai/actions/workflows/ci.yml)
**Live demo: https://paintflow.online**

PaintFlow.ai is a full-stack, role-based paint supply-chain platform with three portals:
- Admin (manufacturer control tower)
- Dealer (procurement + fulfillment workspace)
- Customer (shade discovery + order request flow)

It includes authentication, dashboards, forecasting, simulations, notifications, ingestion APIs, and CRUD surfaces for operational data.

## Access URLs

### Live demo
- **https://paintflow.online** (Azure VM, Docker Compose behind Caddy with automatic HTTPS)
- Click "Try the live demo", then pick Admin, Dealer or Customer: one click signs you in with sample data. The accounts are also listed below. The demo data is reset when the server is rebuilt.

### Local (Docker)
- Frontend: `http://localhost:5173`
- Backend API: `http://localhost:8000`
- Swagger: `http://localhost:8000/docs`

### Temporary Public URL (quick tunnel)
Run only if you specifically need a temporary tunnel from your laptop:

```bash
./scripts/start_public_url.sh
./scripts/public_url_status.sh
```

The live URL is written to `.runtime/public_url.txt` (Cloudflare quick tunnel, temporary URL). Prefer the VPS URL above for demos.

## Demo Credentials (Seeded)

These are the seeded accounts from `backend/seed/generate_data.py`:

| Role | Email | Password |
|---|---|---|
| Admin | `admin@paintflow.ai` | `admin123` |
| Dealer | `dealer1@paintflow.ai` | `dealer123` |
| Customer | `rahul@example.com` | `customer123` |

Notes:
- Login is role-safe. A user only enters their own dashboard.
- Route `/app` auto-redirects to role home (`/admin`, `/dealer`, `/customer`).

## Architecture

```mermaid
flowchart LR
  UI["React + Vite Frontend"] --> API["FastAPI Backend"]
  API --> DB["PostgreSQL / SQLite"]
  API --> ML["Forecast + Simulation Services"]
  API --> ING["Ingestion Layer"]
  API --> OBS["Ops: Health, Metrics, Audit"]
  UI --> NTFY["Notification UX"]
  API --> NTFY
```

### High-level modules
- `backend/app/routers/*`: auth, admin, dealer, customer, notifications, ingestion, ops
- `backend/app/services/*`: business logic (analytics, inventory, orders, auth, ingestion, notifications)
- `backend/app/models/*`: SQLAlchemy models
- `backend/alembic/*`: migrations
- `frontend/src/pages/*`: portal pages
- `frontend/src/layouts/*`: role layouts
- `frontend/src/contexts/*`: auth/simulation/cart/toast contexts
- `scripts/*`: deploy, pre-deploy checks, tunnel scripts

## Feature Coverage (Current)

### Admin
- Dashboard KPIs + map/chart panels
- Demand forecast
- Dead stock insights
- Transfers (approve/auto-balance/complete/reject)
- Dealer performance
- Product/Warehouse CRUD
- Audit logs
- Operations copilot (chat on the dashboard, see below)

### Operations copilot

Ask "Why is Bridal Red low in Pune?" and the copilot answers from the live database:

- **Claude tool use** (`backend/app/services/copilot/agent.py`): a manual agent loop on the Anthropic
  Messages API with nine read-only tools (`tools.py`): network overview, stockout/overstock search, stock of a
  shade per warehouse, demand trend from sales history, transfer sources, transfer validation, open transfers,
  dealer performance, and name lookup. The system prompt forbids numbers a tool did not return.
- **Validated transfers**: `propose_transfer` checks the source can spare the units above its reorder point and
  projects days of cover on both sides, counting stock already inbound in open transfers. It writes nothing;
  the admin creates the transfer from the card (`POST /api/admin/transfers`, status PENDING).
- **Traceable**: each answer lists the tool calls it made, with their inputs.
- **Free-tier provider** (`agent_groq.py`): with no Anthropic key, the same prompt and tools run on an open
  model on Groq's free tier (`openai/gpt-oss-120b`, OpenAI-style tool calls). Tool results are sent as compact
  JSON and capped, to stay inside the free plan's token limit; when the quota runs out the answer falls back
  to offline mode and says so.
- **Offline mode**: with no AI key, a keyword router runs the same tools and writes the answer
  from their results. If the AI call fails (auth, rate limit, outage), the request falls back to offline mode
  and says why.
- **Guardrails**: admin-only endpoints, 1,000-character messages, 30 AI questions per admin per hour,
  6 tool-use steps per answer, Pydantic validation of every tool input.
- Tests: `backend/tests/test_copilot.py` (tools on a hand-checkable dataset, offline answers, the agent loop
  with fake Claude and Groq clients, provider order, auth, validation, fallback and rate limiting).

Configure with `ANTHROPIC_API_KEY` (optionally `COPILOT_MODEL`, default `claude-opus-5-5`) or, for the free
tier, `GROQ_API_KEY` (optionally `GROQ_MODEL`). Claude is used when both are set.

### Dealer
- Dashboard with pipeline/activity/trends
- Smart orders
- Order history + detail + status progression
- Place order
- Customer requests handling
- Dealer profile

### Customer
- Shade catalog and shade detail
- Near-me dealers
- Snap & Find
- Cart + Wishlist
- Checkout (request model)
- My orders

### Platform
- JWT auth (access + refresh)
- Role-protected routes
- Notification APIs + bell UI
- Data ingestion endpoints (JSON/CSV + run tracking)
- Health/readiness/metrics endpoints

## Run Locally (Recommended: Docker)

### 1) Create `.env`
Use `.env.production.example` as a base and set real values for your machine.

```bash
cp .env.production.example .env
```

Minimum required for docker compose:
- `POSTGRES_DB`
- `POSTGRES_USER`
- `POSTGRES_PASSWORD`
- `JWT_SECRET`
- `JWT_REFRESH_SECRET`
- `CORS_ALLOWED_ORIGINS`

### 2) Build and start

```bash
docker compose up --build -d
```

### 3) Seed demo data

```bash
docker exec -i paintflow-backend python /app/seed/generate_data.py
```

### 4) Verify

```bash
curl -s http://localhost:8000/api/health/live
curl -s http://localhost:8000/api/meta
```

## Run Without Docker (Dev)

### Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
python seed/generate_data.py
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

## Public Deployment

### A) Free temporary public URL (best for demos)

```bash
./scripts/start_public_url.sh
./scripts/public_url_status.sh
```

Stop:

```bash
./scripts/stop_public_url.sh
```

### B) Current VPS deployment

Current production deployment:

```text
URL: https://paintflow.online  (www redirects here; plain-HTTP fallback http://172.198.69.244)
Provider: Azure VM (Standard_B1ms, Ubuntu 24.04, India South Central)
Stack: Docker Compose + PostgreSQL + FastAPI + React/Nginx + Caddy HTTPS
TLS: Let's Encrypt certificate obtained automatically by Caddy
```

### C) Real domain deployment (`https://your-domain`)

1. Configure DNS for your domain (for example `paintflow.example.com`) to your server IP.
2. Fill `.env` with production values, including:
   - `DOMAIN`
   - `ACME_EMAIL`
   - `CORS_ALLOWED_ORIGINS` including `https://<DOMAIN>`
3. Run predeploy gate:

```bash
./scripts/predeploy_gate.sh ./.env
```

4. Deploy:

```bash
./scripts/deploy_public.sh ./.env
```

Production stack uses `docker-compose.prod.yml` + Caddy TLS (`deploy/Caddyfile`).

### D) One-command VPS deploy (recommended for 24/7 uptime)

Use this script from your local machine to bootstrap server + deploy + print admin creds:

```bash
./scripts/deploy_24x7_vps.sh \
  --host <SERVER_IP> \
  --user <SSH_USER> \
  --domain paintflow.example.com \
  --acme-email admin@paintflow.ai \
  --ssh-key ~/.ssh/id_ed25519
```

What it does:
- installs Docker and compose plugin on Ubuntu/Debian VPS
- clones/updates repo on server
- generates strong production secrets
- writes server `.env`
- runs production compose stack (`backend`, `frontend`, `db`, `caddy`)
- checks `https://<domain>/api/health/live`

Requirements:
- domain A record already points to VPS IP
- SSH user has `sudo`
- ports `80/443` open on VPS firewall/security group

## Data Ingestion Layer

Admin-authenticated ingestion APIs are available under `/api/ingest`:
- Templates: `GET /api/ingest/templates`
- Trigger run: `POST /api/ingest/run-now`
- Upload JSON/CSV for:
  - `sales_history`
  - `inventory_levels`
  - `dealer_orders`
- Run logs:
  - `GET /api/ingest/runs`
  - `GET /api/ingest/runs/{run_id}`

Scheduler reads inbox files from:
- `backend/app/ingestion/inbox`
- archives to `backend/app/ingestion/archive`
- errors to `backend/app/ingestion/error`

## Health / Observability

- Liveness: `GET /api/health/live`
- Readiness: `GET /api/health/ready`
- Metrics JSON: `GET /api/metrics`
- Metrics Prometheus: `GET /api/metrics?format=prometheus`

Responses include request tracing headers:
- `x-request-id`
- `x-response-time-ms`

## CI

GitHub Actions workflow: `.github/workflows/ci.yml`
- Backend tests (`pytest`)
- Frontend production build (`npm run build`)

## Pre-Deploy Checklist

```bash
./scripts/predeploy_gate.sh ./.env
cd backend && python -m pytest -q
cd frontend && npm run build
```

Also confirm:
- Admin login works
- Dealer login works
- Customer login works
- Admin dashboard is non-zero (seeded)

## Troubleshooting

### Login fails
1. Ensure backend is healthy: `curl http://localhost:8000/api/health/live`
2. Re-seed users/data:

```bash
docker exec -i paintflow-backend python /app/seed/generate_data.py
```

3. Retry seeded credentials from this README.

### Dashboards show zeros
Most likely database is empty. Re-run seed command above.

### Public link not opening
Use the live demo first: [https://paintflow.online](https://paintflow.online).

If your network blocks the domain, use the direct IP: [http://172.198.69.244](http://172.198.69.244).

If using quick tunnel, URL may have changed. Run:

```bash
./scripts/public_url_status.sh
```

## Security Notes

- Do not commit real production `.env` secrets.
- Change demo credentials before production launch.
- Use long random JWT secrets (32+ chars).
- Restrict CORS to exact production domains.
