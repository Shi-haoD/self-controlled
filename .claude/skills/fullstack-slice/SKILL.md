---
name: fullstack-slice
description: "Implement an end-to-end Self-Controlled business slice spanning Vue pages, API client, FastAPI endpoint, schema, CRUD, model, and database. Use when adding a new business entity, CRUD flow, or frontend-backend integration. Do not use for frontend-only visual tweaks, backend-only bug fixes, or deployment-only work."
---

# Full-stack Slice

## Goal

Deliver one observable business capability across frontend, backend, database, permissions, documentation, and verification without leaving orphan layers.

## Read First

- `CLAUDE.md`
- `frontend/CLAUDE.md`
- `backend/CLAUDE.md`
- `.claude/contracts/known-risks.md`
- nearest existing feature with similar behavior

## Workflow

1. Define the user behavior, fields, permission boundary, error behavior, and acceptance checks.
2. Trace an existing vertical slice before creating files.
3. Design database fields, constraints, ownership, pagination, and migration/rollback.
4. Implement backend in order: model → schema → CRUD/service → API → router registration.
5. Implement frontend in order: DTO/API → route/menu/access → page/form/table → error/loading states.
6. Update API/database/project documentation.
7. Verify success, validation failure, unauthenticated, unauthorized, empty, and pagination cases.

## Guardrails

- Do not implement only a UI shell for a capability that requires persisted data.
- Do not expose unscoped list/create/update endpoints.
- Do not put direct axios calls in views or raw SQL in routes.
- Do not claim project/plan/report/statistic APIs exist until their empty route modules are implemented and registered.
- Do not mutate production data or secrets.

## Evidence

Select commands from `.claude/contracts/acceptance-contract.md`. Deliver a claim/evidence/missing/status table and keep status at `candidate_complete` until all external integration checks pass.
