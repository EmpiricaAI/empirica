# Codebase Understanding: acme-orders-api

*Illustrative sample of the Codebase Onboarder's report. `acme-orders-api` is a fictional
Node.js repository; the report shows the shape and the confidence discipline the agent
produces, not the result of a recorded run.*

---

## What This Project Does

REST API for managing customer orders with Stripe payment integration and email notifications. Node.js/Express with PostgreSQL via Sequelize ORM. *(confidence: 0.92)*

## Architecture

```
acme-orders-api/
├── src/
│   ├── routes/          # Express route handlers
│   ├── models/          # Sequelize ORM models
│   ├── middleware/      # Auth, rate limiting, validation
│   ├── services/        # Business logic (payment, email, inventory)
│   ├── jobs/            # Background workers (unknown queue system)
│   └── utils/           # Shared helpers
├── tests/               # Jest test suite
├── migrations/          # Sequelize migrations
└── docker-compose.yml   # PostgreSQL + Redis
```

### Component Confidence Map

| Component | Confidence | Evidence |
|-----------|-----------|----------|
| Route handlers (`/orders`, `/customers`, `/webhooks`) | 0.95 | Read all 6 route files, clear RESTful patterns |
| Sequelize models (Order, Customer, Product, LineItem) | 0.90 | Read model definitions, verified associations |
| Auth middleware (JWT + API key) | 0.85 | Read middleware, traced token validation flow |
| Stripe integration | 0.70 | Read the `services/payment.js` interface, but `StripeService` uses a wrapper library I'm not familiar with |
| Email service | 0.75 | Uses the Resend API. Read the service file but couldn't verify template rendering |
| Background jobs | 0.40 | Found `jobs/` with 3 files but couldn't determine the queue system: no BullMQ, no Agenda, no obvious queue dependency |
| Deployment | 0.30 | Found `docker-compose.yml` for local dev but no CI/CD config and no production Dockerfile |

## Key Patterns Identified

1. **Service layer for data access** — routes never query models directly; they call into `services/` *(confidence: 0.9)*
2. **Webhook-driven Stripe events** — `routes/webhooks.js` handles `checkout.session.completed`, `payment_intent.payment_failed` and `invoice.paid` *(confidence: 0.95)*
3. **Middleware chain**: `auth → rateLimit → validate → handler` on all protected routes *(confidence: 0.9)*
4. **Soft deletes** on Order and Customer (`paranoid: true` in Sequelize, `deletedAt` column) *(confidence: 0.85)*

## What I Don't Know

- **Queue system for background jobs** — `jobs/orderFulfillment.js` exports a `process` function but I couldn't find what calls it. No queue library in `package.json`. Possibly a custom implementation, or the dependency is missing.
- **Production deployment** — No Dockerfile, no CI/CD config, no deployment scripts. Either deployed by hand or the config lives outside this repo.
- **Rate limiting configuration** — `middleware/rateLimit.js` reads `process.env.RATE_LIMIT_WINDOW`, but there is no `.env.example` listing the expected variables.
- **How inventory is tracked** — `services/inventory.js` imports `@acme/inventory-sdk`, a private package I can't inspect.

## Assumptions Made

| Assumption | Confidence | Basis |
|-----------|-----------|--------|
| Database is PostgreSQL in production too | 0.85 | `docker-compose.yml` runs `postgres:15` and the Sequelize dialect is `postgres`; nothing shows production config |
| Redis is meant for sessions or caching | 0.60 | It is in `docker-compose.yml`, but no Redis import was found in application code |
| API-key auth is for service-to-service calls | 0.60 | `middleware/apiKeyAuth.js` is separate from JWT auth and is mounted only on `/webhooks` and `/internal` |
| No WebSocket support | 0.55 | No `socket.io` or `ws` dependency, but `@acme/inventory-sdk` might use one internally |

## Hypotheses Tested and Rejected

- **GraphQL support**: searched for `apollo`, `graphql` and type definitions; none found. Pure REST.
- **Monorepo structure**: no `lerna.json`, no `workspaces` in `package.json`, no `packages/` directory. Single package.
- **TypeScript**: all files are `.js`, no `tsconfig.json`, and no JSDoc `@type` annotations.

## Investigation Trail

### Artifacts Logged During Investigation

```bash
empirica finding-log --finding "Express app with 6 route files, Sequelize ORM, 4 models" --impact 0.6
empirica finding-log --finding "Stripe integration is webhook-driven: 3 event types handled in routes/webhooks.js" --impact 0.7
empirica finding-log --finding "Soft deletes on Order and Customer (paranoid: true)" --impact 0.5
empirica unknown-log --unknown "Queue system for background jobs: process() is exported but no caller found"
empirica unknown-log --unknown "Production deployment config is missing from the repo"
empirica unknown-log --unknown "Rate limiting env vars are undocumented: no .env.example"
empirica unknown-log --unknown "What @acme/inventory-sdk does: private package, not inspectable"
empirica assumption-log --assumption "Redis is meant for sessions or caching, though no app code uses it yet" --confidence 0.6 --domain infrastructure
empirica assumption-log --assumption "API-key auth is for service-to-service calls" --confidence 0.6 --domain architecture
empirica deadend-log --approach "Searched for GraphQL support" --why-failed "No GraphQL dependencies or schema files found"
empirica deadend-log --approach "Looked for TypeScript config" --why-failed "Pure JavaScript, no type annotations"
```

### What a Second Investigation Would Focus On

1. Resolve the queue system unknown — check whether `@acme/inventory-sdk` bundles a queue
2. Find deployment config — check for a separate infrastructure repo
3. Verify Redis usage — it might be used by a dependency's own config
4. Map all environment variables — grep for `process.env` across the codebase

---

*In this sample the trail holds 3 findings, 4 unknowns, 2 assumptions and 2 dead ends, logged
with Bash alongside the Read, Grep and Glob calls of the investigation.*
