"""Backend-only tests for the Octop expert and imported-skill registry."""

import json
import re
from collections import Counter

from app.api.v1 import ai_platform
from app.models.ai import AiExpert, AiExpertVersion, AiSkill
from app.models.user import User
from app.services import ai_agent, ai_experts
from app.services import ai_octop_catalog as catalog
from test_ai_platform import env, ok, install_stream, _post_chat_sse

HEX64 = re.compile(r"^[0-9a-f]{64}$")
FORBIDDEN_SKILL_TOOLS = {"create_issue", "update_issue_status", "list_hosts", "host_monitor_status"}


def _descendant_keys(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from _descendant_keys(child)
    elif isinstance(value, list):
        for child in value:
            yield from _descendant_keys(child)


def _skill_state(env):
    with env.Session() as db:
        return {
            row.code: (bool(row.enabled), int(row.version or 1))
            for row in db.query(AiSkill).all()
        }


def test_octop_catalog_static_contract():
    skills = catalog.OCTOP_SKILLS
    assert len(skills) == 20
    assert len(catalog.OCTOP_SKILLS_BY_CODE) == 20
    assert len({item["code"] for item in skills}) == 20
    assert all(item["code"].startswith("octop_") for item in skills)
    assert catalog.OCTOP_ADAPTERS == ("ready", "guidance", "unavailable")
    assert Counter(item["adapter"] for item in skills) == {
        "ready": 4, "guidance": 8, "unavailable": 8,
    }
    for item in skills:
        assert item["origin"] == "octop"
        assert isinstance(item["limitations"], list) and item["limitations"]
        assert item["availability_label"] == catalog.AVAILABILITY_LABELS[item["adapter"]]
        assert item["enabled"] is (item["adapter"] != "unavailable")
        assert HEX64.fullmatch(item["source_hash"])
        assert item["source_slug"] and item["source_version"] and item["source_license"]
        assert len(item["instructions"].strip()) > 120
        assert "【Self 原生适配边界】" in item["instructions"]
        assert "TBD" not in item["instructions"] and "TODO" not in item["instructions"]
        if item["adapter"] == "unavailable":
            assert "unavailable" in item["instructions"]
        public = catalog.skill_metadata(item["code"])
        assert public == {
            "origin": "octop",
            "sourceSlug": item["source_slug"],
            "sourceVersion": item["source_version"],
            "sourceLicense": item["source_license"],
            "sourceHash": item["source_hash"],
            "adapter": item["adapter"],
            "availabilityLabel": item["availability_label"],
            "limitations": item["limitations"],
        }
        public["limitations"].append("caller mutation")
        assert len(catalog.skill_metadata(item["code"])["limitations"]) == len(item["limitations"])
    assert catalog.skill_metadata("builtin_office_documents")["origin"] == "self"
    assert catalog.skill_metadata("builtin_office_documents")["adapter"] == "ready"

    experts = catalog.OCTOP_EXPERTS
    assert [item["code"] for item in experts] == [
        "office-automation", "academic-statistical-analysis", "finance-investment-research",
    ]
    assert len(catalog.OCTOP_EXPERTS_BY_CODE) == 3
    imported_seen = []
    for expert in experts:
        assert expert["enabled"] is True and expert["builtin"] is True
        assert expert["name"] and expert["emoji"] and expert["color"] and expert["icon_name"]
        assert expert["welcome"] and len(expert["quick_prompts"]) == 6
        assert len(expert["instructions"].strip()) > 200
        assert HEX64.fullmatch(expert["source_hash"])
        assert expert["source_hash"] == expert["source_hashes"]["soul_md"]
        assert expert["default_skill_code"] in expert["skill_codes"]
        imported_seen.extend(code for code in expert["skill_codes"] if code.startswith("octop_"))
        if expert["code"] == "office-automation":
            assert expert["default_skill_code"] == "builtin_office_documents"
            assert normalized_prompt_has_office(expert)
    assert len(imported_seen) == len(set(imported_seen)) == 20
    assert set(imported_seen) == set(catalog.OCTOP_SKILLS_BY_CODE)
    enabled_skills = [item for item in skills if item["enabled"]]
    assert len(enabled_skills) == 12
    for expert in experts:
        owned = [item for item in skills if item["expert_code"] == expert["code"]]
        assert len(owned) == len(expert["skill_codes"]) - (1 if expert["code"] == "office-automation" else 0)
        assert any(item["enabled"] for item in owned), expert["code"]


def normalized_prompt_has_office(expert):
    """The office expert keeps its existing emoji and opens as the Self persona."""
    return expert["emoji"] == "📄" and expert["instructions"].splitlines()[0].startswith("你是「小办」")


def test_octop_seed_exposes_experts_and_metadata(env):
    env.use("full")
    listed = ok(env.get("/experts"))
    assert listed["total"] == len(listed["items"]) == 3
    assert "instructions" not in set(_descendant_keys(listed))
    dumped = json.dumps(listed, ensure_ascii=False)
    assert "【Self 原生适配边界】" not in dumped

    expected = catalog.OCTOP_EXPERTS_BY_CODE
    for expert in listed["items"]:
        source = expected[expert["code"]]
        assert expert["name"] == source["name"]
        assert expert["emoji"] == source["emoji"]
        assert expert["color"] == source["color"]
        assert expert["iconName"] == source["icon_name"]
        assert expert["defaultSkillCode"] == source["default_skill_code"]
        assert expert["version"] == source["version"]
        assert expert["quickPrompts"] == source["quick_prompts"]
        assert expert["enabled"] is True and expert["builtin"] is True
        assert [item["code"] for item in expert["skills"]] == source["skill_codes"]
        assert len(expert["skills"]) == 7
        defaults = [item for item in expert["skills"] if item["isDefault"]]
        assert len(defaults) == 1 and defaults[0]["code"] == expert["defaultSkillCode"]
        assert expert["defaultSkillId"] == defaults[0]["id"]
        assert defaults[0]["enabled"] is True
        for skill in expert["skills"]:
            assert "instructions" not in skill
            assert skill["id"] and skill["title"] and skill["description"]
            assert skill["builtin"] is True and isinstance(skill["limitations"], list)
            assert isinstance(skill["allowedTools"], list) and "generate_document" in skill["allowedTools"]
            assert FORBIDDEN_SKILL_TOOLS.isdisjoint(skill["allowedTools"])
            if skill["code"].startswith("octop_"):
                cs = catalog.OCTOP_SKILLS_BY_CODE[skill["code"]]
                assert skill["origin"] == "octop"
                assert skill["adapter"] == cs["adapter"]
                assert skill["availabilityLabel"] == cs["availability_label"]
                assert skill["sourceSlug"] == cs["source_slug"]
                assert skill["sourceVersion"] == cs["source_version"]
                assert skill["sourceLicense"] == cs["source_license"]
                assert skill["sourceHash"] == cs["source_hash"]
                assert skill["limitations"] == cs["limitations"]
                assert skill["enabled"] is cs["enabled"]
            else:
                assert expert["code"] == "office-automation"
                assert skill["code"] == "builtin_office_documents"
                assert skill["origin"] == "self" and skill["adapter"] == "ready"
                assert skill["isDefault"] is True

    with env.Session() as db:
        assert db.query(AiExpert).count() == 3
        assert db.query(AiExpertVersion).count() == 3
        for row in db.query(AiExpertVersion).all():
            assert row.snapshot.get("instructions")
        assert db.query(AiSkill).count() == 24

    all_skills = ok(env.get("/skills?includeDisabled=1"))
    assert all_skills["total"] == 24
    by_code = {skill["code"]: skill for skill in all_skills["items"]}
    assert {item["code"] for item in catalog.OCTOP_SKILLS}.issubset(by_code)
    assert sum(1 for skill in by_code.values() if skill["origin"] == "octop") == 20
    assert sum(1 for skill in by_code.values() if skill["enabled"]) == 16  # 4 self + 12 Octop
    for cs in catalog.OCTOP_SKILLS:
        skill = by_code[cs["code"]]
        assert skill["builtin"] is True and skill["origin"] == "octop"
        assert skill["enabled"] is cs["enabled"]
        assert skill["adapter"] == cs["adapter"]
        assert skill["availabilityLabel"] == cs["availability_label"]
        assert skill["sourceHash"] == cs["source_hash"]
        assert skill["limitations"] == cs["limitations"]
        assert FORBIDDEN_SKILL_TOOLS.isdisjoint(skill["allowedTools"])

    visible = ok(env.get("/skills"))
    visible_codes = {skill["code"] for skill in visible["items"]}
    disabled_codes = {item["code"] for item in catalog.OCTOP_SKILLS if not item["enabled"]}
    assert visible["total"] == 16 and len(visible_codes) == 16
    assert visible_codes.isdisjoint(disabled_codes)
    assert disabled_codes.issubset(set(by_code))
    assert all(not by_code[code]["enabled"] for code in disabled_codes)


def test_octop_seed_keeps_admin_disabled_imported_skill_disabled(env):
    env.use("admin")
    initial = ok(env.get("/experts"))
    assert initial["total"] == 3
    all_skills = ok(env.get("/skills?includeDisabled=1"))
    assert all_skills["total"] == 24
    target = next(skill for skill in all_skills["items"]
                  if skill["code"] == "octop_valuation_analysis")
    assert target["enabled"] is True and target["adapter"] == "guidance"
    updated = ok(env.put("/skills/%d" % target["id"], json={"enabled": False}))
    assert updated["enabled"] is False and updated["version"] == target["version"] + 1
    before = _skill_state(env)
    assert before[target["code"]][0] is False

    for _ in range(2):
        with env.Session() as db:
            ai_platform.ensure_builtins(db)
            ai_experts.ensure_builtin_experts(db)
    ok(env.get("/experts"))
    ok(env.get("/skills?includeDisabled=1"))
    assert _skill_state(env) == before
    with env.Session() as db:
        assert db.query(AiExpert).count() == 3
        assert db.query(AiExpertVersion).count() == 3
        assert db.query(AiSkill).count() == 24

    visible = ok(env.get("/skills"))
    assert target["id"] not in {skill["id"] for skill in visible["items"]}
    admin_all = ok(env.get("/skills?includeDisabled=1"))
    disabled = next(skill for skill in admin_all["items"] if skill["code"] == target["code"])
    assert disabled["id"] == target["id"] and disabled["enabled"] is False
    experts = ok(env.get("/experts"))
    finance = next(e for e in experts["items"] if e["code"] == "finance-investment-research")
    in_expert = next(s for s in finance["skills"] if s["code"] == target["code"])
    assert in_expert["enabled"] is False and in_expert["isDefault"] is False
    assert finance["defaultSkillCode"] == "octop_finance_investment_research"
    assert any(s["isDefault"] and s["enabled"] for s in finance["skills"])


def test_expert_seed_upgrades_old_office_and_restores_missing_rows(env):
    env.use("full")
    first = ok(env.get("/experts"))
    assert first["total"] == 3
    with env.Session() as db:
        office = db.query(AiExpert).filter(AiExpert.code == "office-automation").one()
        office_id = office.id
        db.query(AiExpertVersion).filter(AiExpertVersion.expert_id == office.id).delete(synchronize_session=False)
        office.name = "旧版小办"
        office.emoji = "X"
        office.welcome = "旧欢迎词"
        office.instructions = "旧版提示词"
        office.quick_prompts = ["旧问题"]
        office.default_skill_code = "wrong-skill"
        office.version = "1.0.0"
        office.source_hash = "legacy-hash"
        office.source_version = "0.0.1"
        office.source = "legacy"
        office.enabled = False
        office.builtin = False
        office.sort_order = 99
        db.add(AiExpertVersion(
            expert_id=office.id, version="1.0.0",
            snapshot={"code": "office-automation", "instructions": "OLD-LEGACY-INSTRUCTIONS"},
        ))
        db.commit()
    upgraded = ok(env.get("/experts"))
    office_api = next(e for e in upgraded["items"] if e["code"] == "office-automation")
    assert office_api["id"] == office_id
    assert office_api["version"] == "1.0.0-native.1"
    assert office_api["name"] == ai_experts.BUILTIN_EXPERT_NAME
    assert office_api["emoji"] == "📄"
    assert office_api["defaultSkillCode"] == "builtin_office_documents"
    assert office_api["quickPrompts"] == ai_experts.BUILTIN_EXPERT_QUICK_PROMPTS
    assert "OLD-LEGACY-INSTRUCTIONS" not in json.dumps(upgraded, ensure_ascii=False)
    with env.Session() as db:
        office = db.query(AiExpert).filter(AiExpert.code == "office-automation").one()
        assert office.id == office_id and office.enabled is True and office.builtin is True
        assert office.instructions == ai_experts.BUILTIN_EXPERT_INSTRUCTIONS
        assert office.default_skill_code == "builtin_office_documents"
        snapshots = db.query(AiExpertVersion).filter(
            AiExpertVersion.expert_id == office.id).order_by(AiExpertVersion.version).all()
        assert [row.version for row in snapshots] == ["1.0.0", "1.0.0-native.1"]
        assert snapshots[0].snapshot["instructions"] == "OLD-LEGACY-INSTRUCTIONS"
        assert snapshots[1].snapshot["instructions"] == ai_experts.BUILTIN_EXPERT_INSTRUCTIONS

    with env.Session() as db:
        finance = db.query(AiExpert).filter(AiExpert.code == "finance-investment-research").one()
        db.query(AiExpertVersion).filter(
            AiExpertVersion.expert_id == finance.id).delete(synchronize_session=False)
        db.delete(finance)
        db.commit()
    restored = ok(env.get("/experts"))
    finance_api = next(e for e in restored["items"] if e["code"] == "finance-investment-research")
    assert finance_api["name"] == catalog.OCTOP_EXPERTS_BY_CODE["finance-investment-research"]["name"]
    assert finance_api["defaultSkillCode"] == "octop_finance_investment_research"
    assert finance_api["emoji"] == "📈" and finance_api["color"] == "#059669"
    ok(env.get("/experts"))
    with env.Session() as db:
        assert db.query(AiExpert).count() == 3
        assert db.query(AiExpertVersion).filter(
            AiExpertVersion.expert_id == finance_api["id"]).count() == 1
        assert db.query(AiExpertVersion).filter(
            AiExpertVersion.expert_id == office_id).count() == 2


def test_imported_guidance_skill_chat_tools_are_intersection(env, monkeypatch):
    env.use("full")
    experts = ok(env.get("/experts"))["items"]
    academic = next(e for e in experts if e["code"] == "academic-statistical-analysis")
    skill = next(s for s in academic["skills"]
                 if s["code"] == "octop_academic_statistical_analysis")
    assert skill["adapter"] == "guidance" and skill["enabled"] is True and skill["isDefault"] is True
    with env.Session() as db:
        user = db.get(User, env.ids.full)
        available = ai_agent.agent_tool_names(db, user)
    assert available
    expected = set(skill["allowedTools"]) & set(available)
    assert expected == set(skill["allowedTools"])
    assert "create_issue" in available and "create_issue" not in expected

    stream = install_stream(env, monkeypatch, [{"text": "我先给出方法建议。"}])
    events = _post_chat_sse(env, {
        "mode": "agent", "content": "请给我统计方法框架",
        "expertId": academic["id"], "skillId": skill["id"],
    })
    run_start = events[0]
    assert run_start["type"] == "run_start"
    assert run_start["skill"]["code"] == skill["code"]
    sent_tools = [t["function"]["name"] for t in stream.calls[0]["tools"]]
    assert set(sent_tools) == expected
    assert FORBIDDEN_SKILL_TOOLS.isdisjoint(sent_tools)
    assert "generate_document" in sent_tools
    detail = ok(env.get("/runs/%d" % run_start["runId"]))
    assert detail["context"]["skill"]["code"] == skill["code"]
    assert detail["context"]["allowedTools"] == sent_tools

    # Narrow the account tool set after seeding: the skill may not add tools back.
    narrowed = [name for name in available if name != "generate_document"]
    monkeypatch.setattr(ai_agent, "agent_tool_names", lambda db, user: list(narrowed))
    stream2 = install_stream(env, monkeypatch, [{"text": "仅按现有工具与已知数据回答。"}])
    events2 = _post_chat_sse(env, {
        "mode": "agent", "content": "请继续给数据分析计划",
        "expertId": academic["id"], "skillId": skill["id"],
    })
    sent_tools2 = [t["function"]["name"] for t in stream2.calls[0]["tools"]]
    assert set(sent_tools2) == set(skill["allowedTools"]) & set(narrowed)
    assert "generate_document" not in sent_tools2
    detail2 = ok(env.get("/runs/%d" % events2[0]["runId"]))
    assert detail2["context"]["allowedTools"] == sent_tools2


def test_disabled_default_skill_falls_back_for_expert_chat(env, monkeypatch):
    env.use("admin")
    experts = ok(env.get("/experts"))["items"]
    academic = next(e for e in experts if e["code"] == "academic-statistical-analysis")
    default = next(s for s in academic["skills"] if s["id"] == academic["defaultSkillId"])
    assert default["enabled"] is True and default["adapter"] == "guidance"
    ok(env.put("/skills/%d" % default["id"], json={"enabled": False}))

    # An explicit request for the disabled skill still fails; only an omitted skillId falls back.
    explicit = env.post("/chat/stream", json={
        "mode": "agent", "content": "显式选择已停用技能",
        "expertId": academic["id"], "skillId": default["id"],
    })
    assert explicit.status_code == 200
    assert explicit.json().get("code") == 4004

    after = next(e for e in ok(env.get("/experts"))["items"]
                 if e["code"] == "academic-statistical-analysis")
    enabled = [s for s in after["skills"] if s["enabled"]]
    assert enabled and all(s["adapter"] != "unavailable" for s in enabled)
    fallback = enabled[0]
    assert fallback["id"] != default["id"]
    assert fallback["allowedTools"] == next(
        s for s in academic["skills"] if s["id"] == fallback["id"]
    )["allowedTools"]

    stream = install_stream(env, monkeypatch, [{"text": "已回退到一个仍可用的专家配套技能。"}])
    events = _post_chat_sse(env, {
        "mode": "agent", "content": "不选择具体技能，请给统计建议",
        "expertId": academic["id"],
    })
    assert not [e for e in events if e.get("type") == "error"], events
    run_start = events[0]
    assert run_start["type"] == "run_start" and run_start["skill"]["code"] == fallback["code"]
    assert run_start["skill"]["id"] == fallback["id"]
    assert events[-1]["type"] == "done"
    sent_tools = [t["function"]["name"] for t in stream.calls[0]["tools"]]
    with env.Session() as db:
        available = ai_agent.agent_tool_names(db, db.get(User, env.ids.admin))
    assert set(sent_tools) == set(fallback["allowedTools"]) & set(available)
    assert FORBIDDEN_SKILL_TOOLS.isdisjoint(sent_tools)
    detail = ok(env.get("/runs/%d" % run_start["runId"]))
    assert detail["context"]["skill"]["code"] == fallback["code"]
    assert detail["context"]["allowedTools"] == sent_tools


def test_unavailable_adapter_skill_cannot_be_enabled_or_chat_selected(env):
    env.use("admin")
    ok(env.get("/experts"))
    all_skills = ok(env.get("/skills?includeDisabled=1"))["items"]
    target = next(s for s in all_skills if s["adapter"] == "unavailable")
    assert target["enabled"] is False
    resp = env.put("/skills/%d" % target["id"], json={"enabled": True})
    assert resp.status_code == 200
    assert resp.json().get("code") == 4000
    assert "外部运行时" in resp.json().get("message", "")
    after = ok(env.get("/skills?includeDisabled=1"))["items"]
    assert next(s for s in after if s["id"] == target["id"])["enabled"] is False

    # Even historically inconsistent enabled=true rows stay unrunnable through chat.
    with env.Session() as db:
        row = db.get(AiSkill, target["id"])
        row.enabled = True
        db.commit()
    refused = env.post("/chat/stream", json={
        "mode": "agent", "content": "尝试调用不可用适配器", "skillId": target["id"],
    })
    assert refused.status_code == 200 and refused.json().get("code") == 4004
