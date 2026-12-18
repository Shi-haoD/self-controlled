# API 路由清单

> 由 `scripts/gen_skill_docs.py` 自动生成，改动后端后请重新运行。

所有接口统一返回 `{code, message, data}`；成功 `code=0`。
鉴权：`Authorization: Bearer <accessToken>`；权限校验见 `backend/app/core/perms.py`。

## `/api/v1/auth`（`auth.py`）

| 方法 | 路径 |
| --- | --- |
| POST | `/api/v1/auth/login` |
| POST | `/api/v1/auth/register` |
| GET | `/api/v1/auth/codes` |
| GET | `/api/v1/auth/ping` |
| POST | `/api/v1/auth/logout` |
| POST | `/api/v1/auth/change-password` |
| POST | `/api/v1/auth/reset-admin-password` |
| POST | `/api/v1/auth/refresh` |

## `/api/v1/user`（`user.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/user/info` |

## `/api/v1/menu`（`menu.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/menu/all` |
| GET | `/api/v1/menu/tree` |
| POST | `/api/v1/menu/sync` |

## `/api/v1/timezone`（`timezone.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/timezone/getTimezoneOptions` |
| GET | `/api/v1/timezone/getTimezone` |
| POST | `/api/v1/timezone/setTimezone` |

## `/api/v1/worklog`（`worklog.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/worklog` |
| POST | `/api/v1/worklog` |

## `/api/v1/system`（`system.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/system/codes` |
| GET | `/api/v1/system/codes/all` |
| GET | `/api/v1/system/menus` |
| GET | `/api/v1/system/menus/all` |
| GET | `/api/v1/system/menus/list` |
| GET | `/api/v1/system/timezones` |
| GET | `/api/v1/system/timezones/options` |

## `/api/v1/ai`（`ai.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/ai/providers` |
| POST | `/api/v1/ai/providers` |
| PUT | `/api/v1/ai/providers/{provider_id}` |
| DELETE | `/api/v1/ai/providers/{provider_id}` |
| GET | `/api/v1/ai/providers/{provider_id}/models` |
| POST | `/api/v1/ai/providers/{provider_id}/default` |
| POST | `/api/v1/ai/providers/{provider_id}/test` |
| GET | `/api/v1/ai/config` |
| PUT | `/api/v1/ai/config` |
| POST | `/api/v1/ai/chat` |
| POST | `/api/v1/ai/chat/stream` |
| GET | `/api/v1/ai/conversations` |
| GET | `/api/v1/ai/conversations/{conversation_id}` |
| PUT | `/api/v1/ai/conversations/{conversation_id}` |
| DELETE | `/api/v1/ai/conversations/{conversation_id}` |
| GET | `/api/v1/ai/usage/summary` |
| GET | `/api/v1/ai/usage/logs` |

## `/api/v1/ai`（`ai_platform.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/ai/agent/tools` |
| GET | `/api/v1/ai/skills` |
| POST | `/api/v1/ai/skills` |
| PUT | `/api/v1/ai/skills/{skill_id}` |
| DELETE | `/api/v1/ai/skills/{skill_id}` |
| GET | `/api/v1/ai/skills/{skill_id}/versions` |
| GET | `/api/v1/ai/knowledge` |
| POST | `/api/v1/ai/knowledge` |
| GET | `/api/v1/ai/knowledge/{doc_id}` |
| PUT | `/api/v1/ai/knowledge/{doc_id}` |
| DELETE | `/api/v1/ai/knowledge/{doc_id}` |
| GET | `/api/v1/ai/runs` |
| GET | `/api/v1/ai/runs/{run_id}` |
| GET | `/api/v1/ai/eval/cases` |
| POST | `/api/v1/ai/eval/cases` |
| POST | `/api/v1/ai/eval/cases/from-run/{run_id}` |
| POST | `/api/v1/ai/eval/cases/{case_id}/run` |
| PUT | `/api/v1/ai/eval/cases/{case_id}` |
| DELETE | `/api/v1/ai/eval/cases/{case_id}` |
| GET | `/api/v1/ai/eval/cases/{case_id}/attempts` |
| GET | `/api/v1/ai/teams` |
| POST | `/api/v1/ai/teams` |
| PUT | `/api/v1/ai/teams/{team_id}` |
| DELETE | `/api/v1/ai/teams/{team_id}` |
| POST | `/api/v1/ai/teams/{team_id}/run` |
| GET | `/api/v1/ai/schedules` |
| POST | `/api/v1/ai/schedules` |
| PUT | `/api/v1/ai/schedules/{schedule_id}` |
| DELETE | `/api/v1/ai/schedules/{schedule_id}` |
| POST | `/api/v1/ai/schedules/{schedule_id}/run-now` |
| GET | `/api/v1/ai/schedules/{schedule_id}/runs` |

## `/api/v1/ai`（`ai_control.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/ai/approvals` |
| POST | `/api/v1/ai/approvals/{approval_id}/decision` |
| POST | `/api/v1/ai/approvals/{approval_id}/rollback` |

## `/api/v1/ai`（`ai_workspace.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/ai/experts` |
| GET | `/api/v1/ai/artifacts` |
| GET | `/api/v1/ai/artifacts/{artifact_id}/download` |

## `/api/v1`（`biz.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/biz/dicts` |
| GET | `/api/v1/biz/dicts/{code}/items` |
| POST | `/api/v1/biz/dicts` |
| DELETE | `/api/v1/biz/dicts/{dict_id}` |
| POST | `/api/v1/biz/dict-items` |
| PUT | `/api/v1/biz/dict-items/{item_id}` |
| DELETE | `/api/v1/biz/dict-items/{item_id}` |
| POST | `/api/v1/biz/daily/upload` |
| GET | `/api/v1/biz/options` |
| GET | `/api/v1/biz/stats/work` |
| GET | `/api/v1/biz/stats/overview` |
| GET | `/api/v1/biz/stats/plan` |
| GET | `/api/v1/admin/menus/tree` |
| POST | `/api/v1/admin/users/{user_id}/password` |
| POST | `/api/v1/admin/users/{user_id}/reset-password` |
| GET | `/api/v1/admin/permissions/tree` |
| GET | `/api/v1/admin/roles/{role_id}/permissions` |
| PUT | `/api/v1/admin/roles/{role_id}/permissions` |
| GET | `/api/v1/admin/options` |
| GET | `/api/v1/admin/depts/tree` |
| GET | `/api/v1/admin/roles/{role_id}/users` |
| GET | `/api/v1/admin/depts/{dept_id}/users` |
| GET | `/api/v1/biz/site-content/{key}` |

## `/api/v1/report`（`export.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/report/export/templates` |
| POST | `/api/v1/report/export` |

## `/api/v1/report`（`report.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/report/dashboard` |
| GET | `/api/v1/report/mindmap` |
| POST | `/api/v1/report/generate` |
| GET | `/api/v1/report/export/{entity}` |
| GET | `/api/v1/report/analytics` |
| GET | `/api/v1/report/holidays` |
| POST | `/api/v1/report/weekly-text` |

## `/api/v1`（`ai_task.py`）

| 方法 | 路径 |
| --- | --- |
| POST | `/api/v1/report/save-doc` |
| GET | `/api/v1/report/prompts` |
| POST | `/api/v1/report/task/start` |
| GET | `/api/v1/report/task/{tid}` |
| GET | `/api/v1/report/file/{tid}` |
| GET | `/api/v1/report/tasks/history` |

## `/api/v1/ppt`（`ppt.py`）

| 方法 | 路径 |
| --- | --- |
| POST | `/api/v1/ppt/upload` |
| GET | `/api/v1/ppt/{tid}/structure` |
| POST | `/api/v1/ppt/{tid}/reanalyze` |
| GET | `/api/v1/ppt/{tid}/download` |
| GET | `/api/v1/ppt/{tid}/pptslides` |
| GET | `/api/v1/ppt/{tid}/slides` |
| GET | `/api/v1/ppt/doc/{doc_id}/slides` |
| GET | `/api/v1/ppt/doc/{doc_id}/file` |
| GET | `/api/v1/ppt/gen/{tid}/file` |

## `/api/v1/calendar`（`calendar.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/calendar/month` |
| POST | `/api/v1/calendar/events` |
| PUT | `/api/v1/calendar/events/{eid}` |
| DELETE | `/api/v1/calendar/events/{eid}` |
| GET | `/api/v1/calendar/reminders/due` |
| POST | `/api/v1/calendar/reminders/{eid}/ack` |
| GET | `/api/v1/calendar/reminders/upcoming` |
| PUT | `/api/v1/calendar/leaves` |

## `/api/v1/mindmap`（`mindmap.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/mindmap/data` |
| POST | `/api/v1/mindmap/ai` |

## `/api/v1/bug`（`bug.py`）

| 方法 | 路径 |
| --- | --- |
| POST | `/api/v1/bug/upload` |
| GET | `/api/v1/bug/list` |
| POST | `/api/v1/bug/save` |
| POST | `/api/v1/bug/{bid}/transition` |
| DELETE | `/api/v1/bug/{bid}` |
| GET | `/api/v1/bug/project-board` |

## `/api/v1/plan`（`plan.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/plan/years` |
| GET | `/api/v1/plan/by-year` |
| GET | `/api/v1/plan/export` |
| POST | `/api/v1/plan/ai` |
| POST | `/api/v1/plan/adopt` |
| POST | `/api/v1/plan/ai-generate` |

## `/api/v1`（`custom.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/custom/conns` |
| POST | `/api/v1/custom/conns` |
| PUT | `/api/v1/custom/conns/{cid}` |
| DELETE | `/api/v1/custom/conns/{cid}` |
| POST | `/api/v1/custom/conns/{cid}/test` |
| POST | `/api/v1/custom/conns/test` |

## `/api/v1`（`connmeta.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/custom/conns/{cid}/tables` |
| GET | `/api/v1/custom/conns/{cid}/preview` |
| GET | `/api/v1/custom/conns/{cid}/columns` |
| GET | `/api/v1/custom/conns/{cid}/distinct` |
| POST | `/api/v1/custom/conns/{cid}/query` |
| POST | `/api/v1/custom/upload` |

## `/api/v1`（`automation.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/ai/automation/meta` |
| GET | `/api/v1/ai/automation/jobs` |
| POST | `/api/v1/ai/automation/jobs` |
| PUT | `/api/v1/ai/automation/jobs/{jid}` |
| DELETE | `/api/v1/ai/automation/jobs/{jid}` |
| POST | `/api/v1/ai/automation/jobs/{jid}/run` |
| GET | `/api/v1/ai/automation/logs` |
| GET | `/api/v1/ai/automation/rest-days` |
| POST | `/api/v1/ai/automation/rest-days/seed` |
| POST | `/api/v1/ai/automation/rest-days` |
| DELETE | `/api/v1/ai/automation/rest-days/{rid}` |

## `/api/v1/project`（`projlink.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/project/links` |
| POST | `/api/v1/project/links` |
| PUT | `/api/v1/project/links/{lid}` |
| DELETE | `/api/v1/project/links/{lid}` |
| POST | `/api/v1/project/links/import` |

## `/api/v1/apikey`（`apikey.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/apikey/keys` |
| POST | `/api/v1/apikey/keys` |
| PUT | `/api/v1/apikey/keys/{kid}` |
| DELETE | `/api/v1/apikey/keys/{kid}` |
| POST | `/api/v1/apikey/keys/{kid}/test` |
| POST | `/api/v1/apikey/test-raw` |
| POST | `/api/v1/apikey/keys/{kid}/models` |
| GET | `/api/v1/apikey/keys/audit` |
| GET | `/api/v1/apikey/providers` |
| GET | `/api/v1/apikey/providers/default` |
| PUT | `/api/v1/apikey/providers/{pid}` |
| POST | `/api/v1/apikey/providers/{pid}/models` |
| POST | `/api/v1/apikey/providers/{pid}/test` |

## `/api/v1/project`（`project_info.py`）

| 方法 | 路径 |
| --- | --- |
| POST | `/api/v1/project/upload` |
| GET | `/api/v1/project/info` |
| POST | `/api/v1/project/info` |
| GET | `/api/v1/project/detail/{project_id}` |
| DELETE | `/api/v1/project/info/{project_id}` |
| GET | `/api/v1/project/candidates` |
| POST | `/api/v1/project/info/reorder` |
| POST | `/api/v1/project/info/quick` |

## `/api/v1`（`screen.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/custom/screens` |
| GET | `/api/v1/custom/screens/{sid}` |
| POST | `/api/v1/custom/screens` |
| PUT | `/api/v1/custom/screens/{sid}` |
| DELETE | `/api/v1/custom/screens/{sid}` |
| POST | `/api/v1/custom/screens/run` |
| POST | `/api/v1/custom/screens/{sid}/preview` |
| GET | `/api/v1/custom/screens/menus/parents` |
| GET | `/api/v1/custom/screens-mounted` |
| POST | `/api/v1/custom/screens/{sid}/mount` |
| DELETE | `/api/v1/custom/screens/{sid}/mount` |

## `/api/v1/dataset`（`dataset.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/dataset/list` |
| POST | `/api/v1/dataset/preview` |

## `/api/v1/report`（`ai_tools.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/report/ai-tools/mcp/tools` |
| POST | `/api/v1/report/ai-tools/mcp/call` |
| GET | `/api/v1/report/ai-tools/mcp/calls` |
| GET | `/api/v1/report/ai-tools/skills` |
| GET | `/api/v1/report/ai-tools/skills/content` |
| GET | `/api/v1/report/ai-tools/skills/check` |
| POST | `/api/v1/report/ai-tools/mcp` |

## `/api/v1/report`（`octop_ppt.py`）

| 方法 | 路径 |
| --- | --- |
| POST | `/api/v1/report/ppt/octop/report` |
| GET | `/api/v1/report/ppt/octop/models` |
| GET | `/api/v1/report/ppt/octop/experts` |
| GET | `/api/v1/report/ppt/octop/tasks` |
| GET | `/api/v1/report/ppt/octop/health` |
| POST | `/api/v1/report/ppt/octop/start` |
| GET | `/api/v1/report/ppt/octop/task/{tid}` |
| GET | `/api/v1/report/ppt/doc/{doc_id}/slides` |
| GET | `/api/v1/report/ppt/doc/{doc_id}/file` |

## `/api/v1/local-ai`（`local_ai.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/local-ai/ui` |

## `/api/v1/monitor`（`monitor.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/monitor/overview` |
| GET | `/api/v1/monitor/history` |
| GET | `/api/v1/monitor/settings` |
| PUT | `/api/v1/monitor/settings` |
| POST | `/api/v1/monitor/clean` |

## `/api/v1/hosts`（`hosts.py`）

| 方法 | 路径 |
| --- | --- |
| GET | `/api/v1/hosts` |
| POST | `/api/v1/hosts` |
| PUT | `/api/v1/hosts/{host_id}` |
| DELETE | `/api/v1/hosts/{host_id}` |
| POST | `/api/v1/hosts/{host_id}/test` |
| GET | `/api/v1/hosts/{host_id}/metrics` |
| POST | `/api/v1/hosts/{host_id}/exec` |
| GET | `/api/v1/hosts/{host_id}/logs` |
