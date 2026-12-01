---
name: backend-api-db
description: "Implement or repair Self-Controlled FastAPI endpoints, authentication, SQLAlchemy models, psycopg 3 database access, DDL, and database initialization. Use for backend API, permission, worklog, schema, CRUD, or database evolution tasks. Do not use for frontend-only work, documentation-only summaries, or production database operations without explicit authorization."
---

# Backend API and Database

## Goal

Produce authenticated, scoped, validated and migration-aware backend behavior with database and API contracts kept in sync.

## Read First

- `backend/CLAUDE.md`
- `.claude/contracts/known-risks.md`
- `app/main.py`, `app/core/config.py`, `app/core/deps.py`, `app/core/security.py`
- nearest API/schema/CRUD/model implementation
- `sql/database_ddl.sql` and `sql/init_database.py` for schema changes

## Workflow

1. State endpoint behavior, caller, auth/role/data scope, request/response and error codes.
2. Confirm whether the table and model already exist; do not duplicate schema concepts.
3. Implement model/DDL constraints before relying on application-only validation.
4. Add Pydantic schemas and CRUD/service logic.
5. Keep route functions thin and add explicit dependencies for authentication and authorization.
6. Register routers in `app/main.py` when introducing a new module.
7. Update API and database documentation.
8. Verify in an isolated database.

## Mandatory Security Review

- authentication and role/data-scope enforcement;
- horizontal/vertical privilege escalation;
- password hashing and secret handling;
- mass assignment and ownership fields;
- pagination/limits for list endpoints;
- transaction rollback and duplicate requests;
- production debug/error disclosure.

## Known Hotspots

- FastAPI currently has hardcoded `debug=True`.
- `/auth/reset-admin-password` is an unauthenticated development endpoint.
- worklog GET/POST currently lack current-user scoping and pagination.
- plan/project/report/statistic route files are empty.

## Evidence

Run Python compile/import checks plus endpoint tests for success, unauthenticated, unauthorized and invalid input. Database changes require clean-init and existing-data upgrade evidence; never use production data for verification.
