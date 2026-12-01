---
name: deploy-verify
description: "Audit, change, or verify Self-Controlled Docker Compose, Dockerfiles, Nginx, environment variables, CI workflows, and production smoke checks. Use for deployment, container, proxy, CI/CD, health-check, or environment configuration tasks. Do not use for ordinary feature development or any real deployment/publish action without explicit authorization."
---

# Deploy Verify

## Goal

Make the actual built artifact, runtime configuration, network path and verification evidence agree across Compose, Dockerfiles, Nginx and CI.

## Read First

- `CLAUDE.md`
- `.claude/contracts/acceptance-contract.md`
- `.claude/contracts/known-risks.md`
- `docker-compose.yml`
- `docker/backend/Dockerfile`
- `docker/frontend/Dockerfile`
- all Nginx files that may be selected
- relevant `frontend/.github/workflows/*.yml`

## Workflow

1. Identify target environment and desired frontend artifact.
2. Draw the effective path: browser → Nginx → backend → PostgreSQL.
3. Resolve build context, Dockerfile path, copied artifact and runtime command.
4. Separate build-time Vite variables from runtime Nginx/backend variables.
5. Inspect secrets, default credentials, CORS, debug, ports, health checks and volumes.
6. Run static Compose validation and image build.
7. With authorization, start an isolated stack and run smoke checks.
8. Treat external CI/deploy as a separate verifier gate.

## Current Deviance Checks

- Frontend image currently builds `@vben/playground`, not `web-antd`.
- Multiple Nginx files have different proxy targets.
- Compose contains example database and JWT credentials.
- Backend hardcodes FastAPI debug mode.
- Multiple workflows are gated to `vbenjs/vue-vben-admin`.

These checks surface deployment drift; they are not green-pass assumptions.

## Guardrails

- Do not run publish, push, remote deploy, DNS change or production restart without authorization.
- Do not delete volumes or overwrite real environment files.
- Never print secrets in logs or final output.
- Do not report CI verified unless a real workflow run succeeded.

## Evidence

Start with `docker compose config` and build logs. Runtime proof should include container status, effective Nginx config, frontend response, backend ping/login, one protected endpoint, and relevant logs. Report `candidate_complete` if remote or production checks remain.
