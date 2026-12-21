"""Stage A: server-computed runtime, availability and truthful capability states."""

import json
from collections import Counter

from app.models.ai import AiExpert, AiProvider, AiSkill
from app.services import ai_experts
from test_ai_platform import env, ok  # noqa: F401 (shared fixtures)

# Fields the AI assistant dropdown and old expert page already consume.
LEGACY_EXPERT_FIELDS = {
    "id", "code", "name", "emoji", "color", "iconName", "tagline", "description",
    "welcome", "quickPrompts", "defaultSkillId", "defaultSkillCode", "skills",
    "version", "source", "sourceVersion", "sourceHash", "sourceHashes", "builtin",
    "enabled", "sortOrder", "createTime", "updateTime",
}
LEGACY_SKILL_FIELDS = {
    "id", "code", "title", "description", "enabled", "version", "isDefault",
    "builtin", "allowedTools", "origin", "sourceSlug", "sourceVersion",
    "sourceLicense", "sourceHash", "adapter", "availabilityLabel", "limitations",
}


def _experts(env):
    return {item["code"]: item for item in ok(env.get("/experts"))["items"]}


def _skill_counts(expert):
    return Counter(skill["state"] for skill in expert["skills"])


def test_experts_report_legacy_runtime_and_effective_capability_states(env):
    env.use("full")
    experts = _experts(env)
    assert len(experts) == 3
    for expert in experts.values():
        assert LEGACY_EXPERT_FIELDS <= set(expert)
        # 阶段 A 没有接入 octop-harness；不能靠改字段名或版本自证新内核。
        assert expert["runtime"] == {
            "engine": ai_experts.EXPERT_RUNTIME_ENGINE,
            "version": ai_experts.EXPERT_RUNTIME_VERSION,
            "ready": True,
        }
        assert expert["runtime"]["engine"] == "legacy"
        assert expert["runtime"]["version"] == "legacy-python-loop"
        assert set(expert["availability"]) == {"state", "reasons"}
        assert expert["availability"]["state"] in {"ready", "limited", "unavailable"}
        assert isinstance(expert["availability"]["reasons"], list)
        assert len(expert["capabilities"]) == len(expert["skills"]) == 7
        for cap, skill in zip(expert["capabilities"], expert["skills"]):
            assert LEGACY_SKILL_FIELDS <= set(skill)
            assert skill["state"] in {"ready", "limited", "unavailable"}
            assert isinstance(skill["stateReason"], str)
            assert set(cap) == {"label", "state", "reason", "skillCode"}
            assert cap["label"] == skill["title"]
            assert cap["state"] == skill["state"]
            assert cap["reason"] == skill["stateReason"]
            assert cap["skillCode"] == skill["code"]
        assert "instructions" not in json.dumps(expert, ensure_ascii=False)
        assert expert["quickPrompts"] and expert["welcome"] and expert["description"]
        assert expert["defaultSkillId"] in {s["id"] for s in expert["skills"]}

    office = experts["office-automation"]
    assert office["availability"] == {"state": "ready", "reasons": []}
    assert _skill_counts(office) == {"ready": 5, "unavailable": 2}
    assert all(s["adapter"] == "ready" for s in office["skills"] if s["state"] == "ready")
    assert all(c["state"] != "ready" for c in office["capabilities"]
               if any(s["code"] == c["skillCode"] and s["adapter"] == "unavailable"
                      for s in office["skills"]))

    academic = experts["academic-statistical-analysis"]
    assert academic["availability"]["state"] == "limited"
    assert any("方法指引" in reason for reason in academic["availability"]["reasons"])
    assert _skill_counts(academic) == {"limited": 3, "unavailable": 4}
    assert all(s["adapter"] == "guidance" for s in academic["skills"]
               if s["state"] == "limited")

    finance = experts["finance-investment-research"]
    assert finance["availability"]["state"] == "limited"
    assert _skill_counts(finance) == {"limited": 5, "unavailable": 2}
    # 全局 Octop 目录仍有 4 ready / 8 guidance / 8 unavailable；专家页只显示其中
    # 对应配套。guidance 只能出现在 limited，绝不显示为可执行 ready。
    assert sum(1 for e in experts.values() for s in e["skills"]
               if s["adapter"] == "guidance" and s["state"] == "ready") == 0
    assert sum(1 for e in experts.values() for s in e["skills"]
               if s["adapter"] == "unavailable" and s["state"] != "unavailable") == 0


def test_ready_skills_are_only_limited_for_a_user_without_tool_permission(env):
    env.use("viewer")  # ai.chat.view only, no report.tools.use
    experts = _experts(env)
    office = experts["office-automation"]
    assert office["availability"]["state"] == "limited"
    assert any("report.tools.use" in reason for reason in office["availability"]["reasons"])
    assert all(skill["state"] != "ready" for skill in office["skills"])
    assert all(cap["state"] != "ready" for cap in office["capabilities"])
    ready_skills = [s for s in office["skills"] if s["adapter"] == "ready"]
    assert len(ready_skills) == 5
    for skill in ready_skills:
        assert skill["state"] == "limited"
        assert "report.tools.use" in skill["stateReason"]
        assert skill["enabled"] is True and skill["adapter"] == "ready"  # old fields intact
    # 方法指引本来就不依赖工具，仍应如实保持 limited。
    assert experts["academic-statistical-analysis"]["availability"]["state"] == "limited"
    assert experts["finance-investment-research"]["availability"]["state"] == "limited"


def test_missing_provider_makes_experts_unavailable_without_renaming_engine(env):
    env.use("full")
    with env.Session() as db:
        db.query(AiProvider).update({AiProvider.enabled: 0})
        db.commit()
    for expert in _experts(env).values():
        assert expert["runtime"]["engine"] == "legacy" and expert["runtime"]["ready"] is True
        assert expert["availability"]["state"] == "unavailable"
        assert any("模型服务商" in reason for reason in expert["availability"]["reasons"])
        assert all(skill["state"] == "unavailable" for skill in expert["skills"])
        assert all(cap["state"] == "unavailable" for cap in expert["capabilities"])


def test_disabled_skills_leave_no_executable_capability_and_keep_reason(env):
    env.use("full")
    office = _experts(env)["office-automation"]
    codes = [skill["code"] for skill in office["skills"]]
    with env.Session() as db:
        rows = db.query(AiSkill).filter(AiSkill.code.in_(codes)).all()
        assert len(rows) == len(codes)
        for row in rows:
            row.enabled = False
        assert db.query(AiExpert).filter(AiExpert.code == "office-automation").count() == 1
        db.commit()
    office = _experts(env)["office-automation"]
    assert office["availability"]["state"] == "unavailable"
    assert office["availability"]["reasons"]
    assert "暂无已启用的配套技能" in office["availability"]["reasons"][-1]
    assert all(skill["state"] == "unavailable" for skill in office["skills"])
    assert all(cap["state"] == "unavailable" for cap in office["capabilities"])
    assert all(skill["enabled"] is False for skill in office["skills"])


def test_unready_runtime_downgrades_every_capability(env, monkeypatch):
    env.use("full")
    monkeypatch.setattr(ai_experts, "expert_runtime_status", lambda: {
        "engine": "legacy", "version": ai_experts.EXPERT_RUNTIME_VERSION, "ready": False,
    })
    for expert in _experts(env).values():
        assert expert["runtime"]["ready"] is False
        assert expert["availability"]["state"] == "unavailable"
        assert any("执行内核" in reason for reason in expert["availability"]["reasons"])
        assert all(cap["state"] == "unavailable" for cap in expert["capabilities"])
        assert all(skill["state"] == "unavailable" for skill in expert["skills"])


def test_expert_runtime_status_reports_new_engine_only_when_health_is_ok(monkeypatch):
    monkeypatch.delenv("SC_AI_AGENT_ENGINE", raising=False)
    assert ai_experts.expert_runtime_status()["engine"] == "legacy"

    monkeypatch.setenv("SC_AI_AGENT_ENGINE", "octop_harness")
    monkeypatch.setenv("SC_AI_RUNTIME_TOKEN", "test-service-token")
    calls = []

    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {"status": "ok", "engine": "octop-harness", "engineVersion": "1.0.15"}

    def healthy_get(url, timeout):
        calls.append((url, timeout))
        return Response()

    monkeypatch.setattr(ai_experts.httpx, "get", healthy_get)
    status = ai_experts.expert_runtime_status()
    assert status == {"engine": "octop-harness", "version": "1.0.15", "ready": True}
    assert calls and calls[0][0].endswith("/healthz")

    def down_get(url, timeout):
        raise ai_experts.httpx.ConnectError("down")

    monkeypatch.setattr(ai_experts.httpx, "get", down_get)
    down = ai_experts.expert_runtime_status()
    assert down == {"engine": "octop-harness", "version": "1.0.15", "ready": False}

    Response.json = staticmethod(lambda: {"status": "ok", "engine": "legacy", "engineVersion": "1.0.15"})
    monkeypatch.setattr(ai_experts.httpx, "get", healthy_get)
    assert ai_experts.expert_runtime_status()["ready"] is False
