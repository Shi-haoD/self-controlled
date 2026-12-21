# Self AI Sandbox (Phase C2)

Internal-only FastAPI service used by `self_backend` to run approved Python analysis
for the octop-harness Agent runtime. It is not exposed through nginx.

Isolation per invocation:
- bubblewrap creates fresh user, mount, PID, UTS, cgroup and network namespaces;
- only the read-only system filesystem and this job's `/workspace` are visible;
- `/data`, `/app`, `/tmp` are masked or private to the job;
- environment is cleared, Python runs with `-I -B`;
- RLIMIT CPU / address-space / file-size / descriptors / processes and a wall-clock timeout;
- the container is on an internal-only compose network and has no Internet route.

API: `GET /healthz`, `POST /v1/execute` (Bearer service token), input JSON
`{runId,userId,code,timeoutSeconds}`. Outputs are new/changed files returned as base64;
the caller stores them as private AiArtifact rows. Jobs run one at a time and are deleted
after each request.

Set `SC_AI_SANDBOX_TOKEN`, `SC_AI_SANDBOX_USER_WORKSPACES` (read-only user workspace root),
`SC_AI_SANDBOX_RUN_ROOT`, `SC_AI_SANDBOX_MEMORY_MB` (default 640).
