<div align="center">

<img src="docs/assets/banner.svg" alt="listing-manage-system" width="100%" />

# Listing Manage System

**Multi-tenant SaaS product management for cross-border e-commerce — 12 business modules · 4 marketplaces · plugin-based tenant customization**

[![CI](https://github.com/JianFeiGan/listing-manage-system/actions/workflows/ci.yml/badge.svg)](https://github.com/JianFeiGan/listing-manage-system/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Vue 3](https://img.shields.io/badge/Vue-3-42b883?logo=vue.js&logoColor=white)](https://vuejs.org/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![RabbitMQ](https://img.shields.io/badge/RabbitMQ-3-FF6600?logo=rabbitmq&logoColor=white)](https://www.rabbitmq.com/)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

[![GitHub stars](https://img.shields.io/github/stars/JianFeiGan/listing-manage-system?style=social)](https://github.com/JianFeiGan/listing-manage-system/stargazers)
[![GitHub forks](https://img.shields.io/github/forks/JianFeiGan/listing-manage-system?style=social)](https://github.com/JianFeiGan/listing-manage-system/network/members)
[![GitHub issues](https://img.shields.io/github/issues/JianFeiGan/listing-manage-system)](https://github.com/JianFeiGan/listing-manage-system/issues)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

**English · [中文](README.md)**

</div>

> 💡 **In one sentence**: listing-manage-system puts the whole cross-border e-commerce operating loop — product development → product master data → sourcing & inventory → logistics → listing → platform accounts → orders → after-sales → finance → ads → AI center — into one multi-tenant SaaS system. It connects Amazon / eBay / TikTok Shop / Temu in a unified way, and each company's custom needs plug into versioned extension points instead of forking the core code.

> 🚧 **Status**: **M0 engineering foundation and M1 products & platform accounts and M2 supply chain are complete** — M0 multi-tenant RLS, tenant / login / RBAC / audit, outbox event pipeline, plugin-runner hello-world, observability, deployment scaffolding and CI gates are in place; M1 adds the product service (development projects/tasks/samples → SPU/SKU, categories, channel mappings), the platform service (accounts / shops / encrypted credentials / authorization & auto-refresh with Amazon, eBay, TikTok Shop and Temu OAuth adapters), shared auth (`lms_shared.auth`), gateway prefix routing and 6-service migration/deployment wiring; M2 adds supply (suppliers & sourcing offers, purchase orders with approval / receiving / returns, warehouses & inventory balances, append-only inventory ledger, manual adjustments, transfers & stock counts, warnings & platform inventory reconciliation, opening stock import, logistics channels / shipment packing / tracking), `lms_shared.relay` and `require_internal_token`, product i18n pricing / opening import-export and `/internal/skus/resolve`, gateway `SUPPLY_URL` routing and 7-service migration/deployment wiring (313 Python tests + 17 frontend tests, Python coverage 96.15%). Further milestones M3–M8 proceed toward V1 with all 12 modules + multi-tenancy + plugin mechanism.

---

## 📑 Table of Contents

- [What is this](#-what-is-this)
- [Business Modules (12)](#-business-modules-12)
- [Architecture](#-architecture)
- [Engineering Foundation (M0)](#-engineering-foundation-m0)
- [Tech Stack](#-tech-stack)
- [Quick Start](#-quick-start)
- [Project Structure](#-project-structure)
- [Roadmap](#-roadmap)
- [Documentation](#-documentation)
- [Contributing](#-contributing)
- [License](#-license)

---

## ✨ What is this

listing-manage-system is a **multi-tenant SaaS product management system** for small cross-border e-commerce teams (10–100 people, dozens of shops, ~100k SKUs).

- 🧩 **12 business modules**: product development, product management, sourcing, inventory, supply-chain logistics, listing, platform accounts, orders, after-sales, finance, ads, AI center
- 🌐 **4 marketplaces**: Amazon (SP-API), eBay (Sell APIs), TikTok Shop (Open API), Temu (Open API); adapter architecture for adding more
- 🏢 **Multi-tenant**: data, configuration and plugins isolated per tenant; business tables carry `tenant_id` with PostgreSQL RLS as the backstop
- 🔌 **Plugins**: per-tenant install / enable / configure, hooked into versioned extension points (`api_version`); plugins run out-of-process in `plugin-runner`
- 🔁 **Event-driven**: transactional outbox → RabbitMQ → worker consumption with retries, dead-letter queue and idempotent processing
- 📈 **Production-grade engineering**: 80% test-coverage blocking gate, ruff, mypy strict, green GitHub Actions CI
- 🚀 **Deployable**: nginx entry + docker compose scaffolding (no Kubernetes)

---

## 🧩 Business Modules (12)

| # | Module | Responsibility |
|---|---|---|
| 1 | Product Development | Idea → development task → samples → review → product |
| 2 | Product Management | SPU/SKU master data, categories & attributes, images, i18n, channel mapping, pricing |
| 3 | Sourcing | Suppliers, sourcing offers, purchase orders, follow-up, receiving |
| 4 | Inventory | Warehouses, balances, ledger, transfers, stocktake, alerts |
| 5 | Supply-chain & Logistics | Logistics channels, inbound shipments, waybills, tracking |
| 6 | Listing | Templates, bulk listing tasks, publish / update / delist, status sync |
| 7 | Platform Accounts | Platform accounts, shops, authorization, credentials, quotas & health |
| 8 | Orders | Multi-platform order sync, processing, shipping |
| 9 | After-sales | Returns, refunds, tickets |
| 10 | Finance | Settlement, AR/AP, cost, profit, exchange rates |
| 11 | Ads | Campaigns, ad data, budgets, reports |
| 12 | AI Center | Image generation, image processing, video generation, copywriting, translation, vision |

---

## 🏗️ Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│  apps/web   Vue 3 + TS + Vite + Pinia + Element Plus             │
└──────────────────────────────┬───────────────────────────────────┘
                               │ HTTPS / REST
┌──────────────────────────────▼───────────────────────────────────┐
│  gateway   JWT auth · tenant context · routing · rate limiting   │
└──────────────────────────────┬───────────────────────────────────┘
   ┌──────────┬──────────┬──────────┬──────────┬──────────┬──────────┬────────┐
   ▼          ▼          ▼          ▼          ▼          ▼          ▼        ▼
 identity   product    supply    listing     trade     finance      ads      ai
   └──────────┴──────────┴──────────┴────┬─────┴──────────┴──────────┴────────┘
                              │ sync: internal API · async: outbox → MQ events
                              ▼
             ┌─────────────────────────────────────────┐
             │ platform       accounts + marketplace adapters │
             │ worker         event consumer / retry / DLX    │
             │ plugin-runner  out-of-process plugin runtime   │
             └─────────────────────────────────────────┘
 Infra: PostgreSQL 16 · Redis 7 · RabbitMQ · object storage · OpenSearch · OpenTelemetry
```

**Principles**

- Services never share a database directly: sync via internal APIs, async via outbox events
- Every business table has `tenant_id`; PostgreSQL **RLS** (ENABLE + FORCE) backs it up; the app connects with a restricted role (non-superuser, no BYPASSRLS)
- Plugins only run through **`plugin-runner`** (out-of-process); extension points are versioned
- One schema per service, one Alembic history per service, one process per service
- All timestamps stored in UTC

---

## 🛡️ Engineering Foundation (M0)

| Capability | Description |
|---|---|
| Shared kernel `lms_shared` | Config, error model, request context, JSON logging, async SQLAlchemy sessions, RLS guard, event envelope, outbox + relay, observability |
| identity | Platform-provisioned tenants, login + JWT, RBAC (roles / permissions), append-only audit log |
| gateway | JWT auth, tenant context propagation, `/api/v1/*` routing, rate limiting (tenant / admin / IP) |
| worker | RabbitMQ consumer, exponential-backoff retry, dead-letter (`lms.events.dead`), `processed_event` idempotency |
| plugin-sdk + plugin-runner | `PluginManifest`, versioned extension points, hello-world plugin; handler allowlist, minimal env, timeout kills the process group |
| Observability | `X-Trace-Id` / W3C `traceparent` propagation, Prometheus `/metrics`, structured logging |
| Deployment scaffolding | `infra/`: docker compose (PostgreSQL 16 / Redis 7 / RabbitMQ / nginx + 4 app services), Dockerfiles, `migrate.sh`, `init.sql` |
| Quality gates | pytest coverage ≥ 80% blocking (currently **96.15%**), vitest v8 threshold 80% (currently **100%**), ruff, mypy strict, CI |
| Web | `apps/web`: Vue 3 + TypeScript + Vite + Pinia + Vue Router + Element Plus + Axios; login page + auth flow |

---

## 🛠 Tech Stack

| Layer | Choice |
|---|---|
| Frontend | Vue 3, TypeScript, Vite, Vue Router, Pinia, Element Plus, Axios |
| Frontend testing | Vitest, Vue Test Utils (E2E: Playwright) |
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async), Alembic, httpx |
| Backend tooling | uv workspace, ruff, mypy (strict), pytest, pytest-asyncio, testcontainers |
| Database | PostgreSQL 16 (schema per service + RLS) |
| Cache | Redis 7 |
| Messaging | RabbitMQ (aio-pika) |
| Storage / Search / Observability | S3-compatible storage, OpenSearch, OpenTelemetry / Prometheus |
| Deployment | nginx reverse proxy + Docker Compose |
| CI/CD | GitHub Actions |

---

## 🚀 Quick Start

**Requirements**: Python 3.12+, [uv](https://docs.astral.sh/uv/), Node.js 22+, pnpm 10, Docker (tests use testcontainers to launch PostgreSQL 16).

```bash
git clone https://github.com/JianFeiGan/listing-manage-system.git
cd listing-manage-system

# Backend dependencies + quality gates (same as CI)
uv sync --all-packages
uv run ruff check .
uv run mypy packages services
uv run pytest                  # 313 passed · 96.15% coverage (fails below 80%)

# Frontend
pnpm install --frozen-lockfile
pnpm --filter web test         # 17 passed · 100% v8 coverage
pnpm --filter web dev          # http://localhost:5173
```

**Docker Compose full-stack scaffolding** (local debugging only, not production)

```bash
cp infra/env.example infra/.env           # set POSTGRES_PASSWORD / RABBITMQ_PASSWORD / JWT_SECRET / CREDENTIAL_ENCRYPTION_KEY / INTERNAL_API_TOKEN
docker compose -f infra/docker-compose.yml up -d --build
POSTGRES_PASSWORD=<your-password> bash infra/migrate.sh   # migrate shared / identity / worker / plugin-runner / product / platform / supply
```

> See the header comment of [`infra/docker-compose.yml`](infra/docker-compose.yml) for details (required env vars, the restricted `app_user` role, platform-admin bootstrap).

### Platform OAuth Configuration & Known Limitations (M1)

- **`CREDENTIAL_ENCRYPTION_KEY`**: required by the platform service to encrypt shop credentials at rest (Fernet key); see `infra/env.example` for the generation command.
- **`OAUTH_REDIRECT_URI` and `EBAY_OAUTH_REDIRECT_URI` (eBay RuName)**: `OAUTH_REDIRECT_URI` defaults to `http://localhost/api/v1/oauth/callback` and is used by Amazon / Temu; eBay's RuName is configured separately via `EBAY_OAUTH_REDIRECT_URI`, which takes precedence for eBay authorization and token exchange when set, falling back to `OAUTH_REDIRECT_URI` when unset (or empty), so multiple marketplaces can coexist without conflict.
- **Amazon OAuth callback**: carries `selling_partner_id` and `spapi_oauth_code` (the LWA authorization code); `spapi_oauth_code` expires in **5 minutes**, so exchange it promptly.
- **Known limitations**:
  - Whether TikTok `service_id` and `app_key` always share the same value is unverified (`authorize_url` currently passes `service_id=client_id` per official docs).
  - The hex encoding detail of TikTok HMAC-SHA256 digests was not quoted verbatim in the research notes; re-check against official signature docs before production use.
  - Temu issues no refresh token; sellers must re-authorize when tokens expire or become invalid (ruling M1-10).
  - M1 does not run cross-tenant background token refresh jobs; tokens refresh lazily on access within the expiry window (ruling M1-2).

---

## 📁 Project Structure

```
.
├── apps/web                   # Vue 3 + TypeScript frontend
├── services/
│   ├── gateway                # Edge: JWT auth, tenant context, routing, rate limiting
│   ├── identity               # Tenants, users, RBAC, audit
│   ├── product                # Product domain: development projects/tasks/samples, categories, SPU/SKU, channel mappings
│   ├── supply                 # Supply chain domain: sourcing, inventory ledger, transfers & counts, opening import, shipments
│   ├── platform               # Platform account domain: accounts, shops, authorization, credentials, 4 OAuth adapters
│   ├── worker                 # Event consumption, retry, dead-letter
│   └── plugin-runner          # Out-of-process plugin runtime
├── packages/
│   ├── shared                 # Shared kernel: config, DB/RLS, events, outbox, observability
│   └── plugin-sdk             # Plugin SDK: manifest, extension points
├── infra/                     # docker compose, nginx, postgres init, migration script
├── tests/contract             # Contract / deployment / quality-gate tests
├── docs/                      # Design docs, standards, plans, prototype
├── scripts/verify_workflow.py # Workflow-compliance checker
└── .github/workflows/ci.yml   # CI gates
```

---

## 🗺️ Roadmap

| Milestone | Scope | Status |
|---|---|---|
| **M0 Engineering foundation** | monorepo, CI/CD, gateway, identity, shared kernel, outbox/events, plugin-runner skeleton + plugin SDK, observability, deployment scaffolding | ✅ Done |
| **M1 Products & platform accounts** | product (development + product management), platform (accounts / shops / authorization / adapters + 4 marketplace connectors) | ✅ Done |
| **M2 Supply chain** | supply: sourcing + inventory + logistics | ✅ Done |
| **M3 Listing** | listing: templates, bulk listing, status sync, retries | ⏳ Planned |
| **M4 Orders & after-sales** | trade: order sync, shipping, after-sales | ⏳ Planned |
| **M5 Finance & ads** | finance, ads | ⏳ Planned |
| **M6 AI Center** | ai: capability catalog, model routing, image / video / copy generation tasks, assets, quotas, moderation | ⏳ Planned |
| **M7 Plugin system hardening** | full extension points, lifecycle, isolation, audit, version compat, rollback | ⏳ Planned |
| **M8 Hardening & V1 release** | load testing, security audit, release checklist, docs | ⏳ Planned |

---

## 📚 Documentation

| Document | Content |
|---|---|
| [Design document (中文)](docs/superpowers/specs/2026-12-31-listing-manage-system-design.md) | Background, requirements for the 12 modules, domain model, architecture, milestones |
| [Detailed architecture (中文)](docs/superpowers/specs/2026-12-31-architecture-detailed.md) | C4 views, sequences, data model, API contracts, event catalog, RLS, plugin contracts |
| [Prototype (中文)](docs/superpowers/specs/2026-12-31-prototype.md) | Information architecture, page list, key flows (+ [clickable HTML prototype](docs/superpowers/prototypes/index.html)) |
| [M0 implementation plan (中文)](docs/superpowers/plans/2026-12-31-m0-engineering-foundation.md) | The 13 tasks of M0 and their verification criteria |
| [M1 implementation plan (中文)](docs/superpowers/plans/2027-01-01-m1-products-and-platform-accounts.md) | The 14 tasks of M1 (products and platform accounts) and their verification criteria |
| [M2 implementation plan (中文)](docs/superpowers/plans/2027-01-01-m2-supply.md) | The 13 tasks of M2 (supply chain) and their verification criteria |
| [Engineering standards (中文)](docs/standards/README.md) | Coding, testing, git, API, architecture, docs and workflow rules |
| [Docs index (中文)](docs/README.md) | Full documentation map |

---

## 🤝 Contributing

Contributions of all kinds are welcome — bug reports, feature requests, docs, pull requests.

- Read [CONTRIBUTING.md](CONTRIBUTING.md) first (dev setup, commit conventions, PR checklist)
- By participating you agree to the [Code of Conduct](CODE_OF_CONDUCT.md)
- Please report security issues privately as described in [SECURITY.md](SECURITY.md)

If this project helps you, please consider giving it a **Star ⭐**.

---

## 📄 License

[Apache License 2.0](LICENSE)

---

<div align="center">

## ⭐ Star History

[![Star History Chart](https://api.star-history.com/svg?repos=JianFeiGan/listing-manage-system&type=Date)](https://star-history.com/#JianFeiGan/listing-manage-system&Date)

**If this project helps you, please consider giving it a Star ⭐**

</div>
