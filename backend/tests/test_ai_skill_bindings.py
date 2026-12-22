"""R4: real skill packages, independent expert bindings, and run manifest scope."""

from app.models.ai import AiExpertSkillConfig, AiRunSkillManifest
from app.models.user import User
from app.services import ai_agent, ai_experts, ai_runtime
from test_ai_platform import env, ok, bad, install_stream, _post_chat_sse


def _make_skill(env, title, tools):
    created = ok(env.post("/skills", json={
        "title": title,
        "instructions": "只按 " + title + " 的边界使用工具并如实回答。",
        "allowedTools": tools,
        "shared": True,
    }))
    assert created["builtin"] is True and created["enabled"] is True
    return created


def _office(env):
    return next(e for e in ok(env.get("/experts"))["items"] if e["code"] == "office-automation")


def test_skill_package_expert_binding_union_and_run_manifest(env, monkeypatch):
    env.use("admin")
    expert = _office(env)
    baseline = expert["skillBinding"]
    assert baseline["selectionMode"] == "expert_default"
    assert baseline["boundSkills"] and baseline["bindingVersion"] >= 1
    baseline_version = baseline["bindingVersion"]
    initial_bound = [s["id"] for s in baseline["boundSkills"]]

    a = _make_skill(env, "并集技能 A", ["list_issues", "list_datasets"])
    b = _make_skill(env, "并集技能 B", ["list_datasets", "search_knowledge"])
    c = _make_skill(env, "并集技能 C", ["search_knowledge"])
    pkg = ok(env.post("/skill-packages", json={
        "name": "R4 联合技能包", "description": "覆盖重复成员与顺序",
        "skillIds": [c["id"], b["id"]],
    }))
    assert pkg["skillIds"] == [c["id"], b["id"]], pkg
    assert [s["id"] for s in pkg["skills"]] == [c["id"], b["id"]]
    assert pkg["allowedTools"] == ["search_knowledge", "list_datasets"]
    assert pkg["version"] == 1 and pkg["enabled"] is True
    bad(env.post("/skill-packages", json={"name": "重复", "skillIds": [c["id"], c["id"]]}), 4000)
    bad(env.post("/skill-packages", json={"name": "不存在", "skillIds": [999999]}), 4000)

    env.use("full")
    bad(env.post("/skill-packages", json={"name": "越权建包", "skillIds": []}), 4003)
    bad(env.put("/experts/%d/skills" % expert["id"], json={"skillIds": [a["id"]]}), 4003)
    read_view = ok(env.get("/experts/%d/skills" % expert["id"]))
    assert read_view["canEdit"] is False and read_view["revisions"] == []
    assert read_view["skillBinding"]["selectionMode"] == "expert_default"
    assert all(p["id"] != pkg["id"] or [s["id"] for s in p["skills"]] == [c["id"], b["id"]]
               for p in ok(env.get("/skill-packages"))["items"] if p["id"] == pkg["id"])

    env.use("admin")
    bad(env.put("/experts/%d/skills" % expert["id"], json={"skillIds": [999999]}), 4000)
    bad(env.put("/experts/%d/skills" % expert["id"], json={"skillIds": ["bad"]}), 4000)
    bound = ok(env.put("/experts/%d/skills" % expert["id"], json={
        "skillIds": [a["id"], b["id"]], "packageIds": [pkg["id"]],
    }))
    binding = bound["skillBinding"]
    assert bound["canEdit"] is True
    assert binding["selectionMode"] == "expert_default" and binding["configured"] is True
    assert [s["id"] for s in binding["boundSkills"]] == [a["id"], b["id"]]
    assert [p["id"] for p in binding["boundPackages"]] == [pkg["id"]]
    assert [s["id"] for s in binding["effectiveSkills"]] == [a["id"], b["id"], c["id"]]
    assert binding["allowedTools"] == ["list_issues", "list_datasets", "search_knowledge"]
    b_entry = next(s for s in binding["effectiveSkills"] if s["id"] == b["id"])
    assert set(b_entry["sources"]) == {"专家直绑", "技能包「R4 联合技能包」"}
    assert binding["bindingVersion"] == baseline_version + 1
    assert len(bound["revisions"]) >= 2
    assert bound["revisions"][-1]["snapshot"]["bindingVersion"] == baseline_version
    assert [s["id"] for s in bound["revisions"][-1]["snapshot"]["skills"]] == initial_bound
    assert [s["id"] for s in bound["revisions"][0]["snapshot"]["skills"]] == [a["id"], b["id"]]
    assert [p["id"] for p in bound["revisions"][0]["snapshot"]["packages"]] == [pkg["id"]]
    configured_office = _office(env)
    assert configured_office["availability"]["state"] != "unavailable"
    assert configured_office["skillBinding"]["effectiveSkillCount"] == 3

    # 重新执行内置种子：default_skill_code 可被重写，但独立绑定配置不能被覆盖。
    with env.Session() as db:
        ai_experts.ensure_builtin_experts(db)
    after_seed = _office(env)["skillBinding"]
    assert after_seed["bindingVersion"] == binding["bindingVersion"]
    assert [s["id"] for s in after_seed["boundSkills"]] == [a["id"], b["id"]]
    assert [p["id"] for p in after_seed["boundPackages"]] == [pkg["id"]]

    env.use("full")
    stream = install_stream(env, monkeypatch, [{"text": "已按专家默认技能范围回答。"}])
    events = _post_chat_sse(env, {
        "mode": "agent", "content": "请依据专家绑定给出结论", "expertId": expert["id"],
    })
    assert events[0]["type"] == "run_start" and events[-1]["type"] == "done"
    sent = [t["function"]["name"] for t in stream.calls[0]["tools"]]
    with env.Session() as db:
        available = set(ai_agent.agent_tool_names(db, db.get(User, env.ids.full)))
    assert set(sent) == {"list_issues", "list_datasets", "search_knowledge"} <= available
    detail = ok(env.get("/runs/%d" % events[0]["runId"]))
    manifest = detail["context"]["skillBinding"]
    assert manifest["selectionMode"] == "expert_default"
    assert manifest["bindingVersion"] == binding["bindingVersion"]
    assert [s["id"] for s in manifest["effectiveSkills"]] == [a["id"], b["id"], c["id"]]
    assert manifest["allowedTools"] == sent and detail["context"]["allowedTools"] == sent
    with env.Session() as db:
        row = db.query(AiRunSkillManifest).filter(AiRunSkillManifest.run_id == events[0]["runId"]).one()
        assert row.selection_mode == "expert_default" and row.binding_version == binding["bindingVersion"]
        assert [s["id"] for s in row.effective_skills] == [a["id"], b["id"], c["id"]]

    # 删除会话必须先清理新外键子表，不能被 run skill manifest 卡住。
    ok(env.delete("/conversations/%d" % detail["conversationId"]))
    with env.Session() as db:
        assert db.query(AiRunSkillManifest).filter(AiRunSkillManifest.run_id == events[0]["runId"]).first() is None

    # 停用直绑 A：只剩 B 和包中的 C，仍不会回退为全量工具。
    env.use("admin")
    ok(env.put("/skills/%d" % a["id"], json={"enabled": False}))
    env.use("full")
    reduced = ok(env.get("/experts/%d/skills" % expert["id"]))["skillBinding"]
    assert [s["id"] for s in reduced["effectiveSkills"]] == [b["id"], c["id"]]
    assert [s["id"] for s in reduced["ignoredSkills"]] == [a["id"]]
    assert reduced["ignoredSkills"][0]["reason"] == "技能已停用"
    assert reduced["allowedTools"] == ["list_datasets", "search_knowledge"]
    assert _office(env)["availability"]["state"] != "unavailable"
    stream2 = install_stream(env, monkeypatch, [{"text": "已按剩余技能范围回答。"}])
    events2 = _post_chat_sse(env, {
        "mode": "agent", "content": "A 停用后再回答", "expertId": expert["id"],
    })
    assert events2[0]["type"] == "run_start" and events2[-1]["type"] == "done"
    sent2 = [t["function"]["name"] for t in stream2.calls[0]["tools"]]
    assert set(sent2) == {"list_datasets", "search_knowledge"}
    manifest2 = ok(env.get("/runs/%d" % events2[0]["runId"]))["context"]["skillBinding"]
    assert [s["id"] for s in manifest2["effectiveSkills"]] == [b["id"], c["id"]]
    assert [s["id"] for s in manifest2["ignoredSkills"]] == [a["id"]]

    # 全部不可用：preview 与 direct stream 都报可读配置错误，且不能调用模型。
    env.use("admin")
    ok(env.put("/skills/%d" % b["id"], json={"enabled": False}))
    ok(env.put("/skills/%d" % c["id"], json={"enabled": False}))
    env.use("full")
    empty = ok(env.get("/experts/%d/skills" % expert["id"]))["skillBinding"]
    assert empty["effectiveSkills"] == []
    assert _office(env)["skillBinding"]["effectiveSkillCount"] == 0
    empty_office = _office(env)
    assert empty_office["availability"]["state"] == "unavailable"
    assert any("没有可用技能" in reason for reason in empty_office["availability"]["reasons"])
    assert {s["id"] for s in empty["ignoredSkills"]} == {a["id"], b["id"], c["id"]}
    assert any("没有可用技能" in w for w in empty["warnings"])
    preview_block = bad(env.post("/chat/preview", json={
        "mode": "agent", "content": "全部停用后的预览", "expertId": expert["id"],
    }), 4004)
    assert "该专家当前没有可用技能" in preview_block["message"]
    blocked_stream = install_stream(env, monkeypatch, [{"text": "不应被调用"}])
    direct_block = env.post("/chat/stream", json={
        "mode": "agent", "content": "全部停用后的直发", "expertId": expert["id"],
    })
    assert direct_block.status_code == 200
    assert direct_block.json()["code"] == 4004
    assert "该专家当前没有可用技能" in direct_block.json()["message"]
    assert blocked_stream.calls == []


def test_package_lifecycle_revisions_and_invisible_skill_filter(env):
    env.use("full")
    private = ok(env.post("/skills", json={
        "title": "仅 full 可见的私有技能", "instructions": "只读私有技能。",
        "allowedTools": ["list_issues"], "shared": False,
    }))
    assert private["ownerId"] == env.ids.full and private["builtin"] is False
    env.use("admin")
    shared = _make_skill(env, "共享技能 D", ["list_datasets"])
    pkg = ok(env.post("/skill-packages", json={
        "name": "混合可见性包", "skillIds": [private["id"], shared["id"]],
    }))
    expert = _office(env)
    bound = ok(env.put("/experts/%d/skills" % expert["id"], json={
        "skillIds": [], "packageIds": [pkg["id"]],
    }))["skillBinding"]
    assert [s["id"] for s in bound["effectiveSkills"]] == [private["id"], shared["id"]]
    version_after_bind = bound["bindingVersion"]

    # 当前账号不可见的私有技能必须被忽略并给出原因。
    env.use("other")
    other_plan = ok(env.get("/experts/%d/skills" % expert["id"]))["skillBinding"]
    assert [s["id"] for s in other_plan["effectiveSkills"]] == [shared["id"]]
    assert [s["id"] for s in other_plan["ignoredSkills"]] == [private["id"]]
    assert other_plan["ignoredSkills"][0]["reason"] == "当前账号无权使用该技能"
    assert other_plan["allowedTools"] == ["list_datasets"]

    # 停用技能包：绑定仍存在但有效集为空，并且绑定版本递增。
    env.use("admin")
    updated = ok(env.put("/skill-packages/%d" % pkg["id"], json={"enabled": False}))
    assert updated["enabled"] is False and updated["version"] == 2
    disabled_plan = ok(env.get("/experts/%d/skills" % expert["id"]))["skillBinding"]
    assert disabled_plan["effectiveSkills"] == []
    assert disabled_plan["ignoredPackages"][0]["id"] == pkg["id"]
    assert disabled_plan["ignoredPackages"][0]["reason"] == "技能包已停用"
    assert any("已停用" in w for w in disabled_plan["warnings"])
    assert disabled_plan["bindingVersion"] == version_after_bind + 1
    env.use("full")
    assert pkg["id"] not in {p["id"] for p in ok(env.get("/skill-packages"))["items"]}
    env.use("admin")
    assert pkg["id"] in {p["id"] for p in ok(env.get("/skill-packages?includeDisabled=1"))["items"]}

    # 重新启用并移除私有成员：只保留共享 D，版本与审计修订继续推进。
    ok(env.put("/skill-packages/%d" % pkg["id"], json={
        "enabled": True, "skillIds": [shared["id"]],
    }))
    restored = ok(env.get("/experts/%d/skills" % expert["id"]))["skillBinding"]
    assert [s["id"] for s in restored["effectiveSkills"]] == [shared["id"]]
    assert restored["ignoredSkills"] == [] and restored["ignoredPackages"] == []
    assert restored["bindingVersion"] == version_after_bind + 2
    env.use("full")
    visible_plan = ok(env.get("/experts/%d/skills" % expert["id"]))["skillBinding"]
    assert [s["id"] for s in visible_plan["effectiveSkills"]] == [shared["id"]]

    # 删除技能包：专家绑定被清理，绑定版本递增且不会回到默认/全量工具。
    env.use("admin")
    before_delete_version = restored["bindingVersion"]
    ok(env.delete("/skill-packages/%d" % pkg["id"]))
    after_delete = ok(env.get("/experts/%d/skills" % expert["id"]))["skillBinding"]
    assert after_delete["boundPackages"] == [] and after_delete["boundSkills"] == []
    assert after_delete["effectiveSkills"] == [] and after_delete["bindingVersion"] == before_delete_version + 1
    with env.Session() as db:
        assert db.query(AiExpertSkillConfig).filter(AiExpertSkillConfig.expert_id == expert["id"]).one()
    env.use("full")
    blocked = env.post("/chat/stream", json={
        "mode": "agent", "content": "包删掉后不应回退全量", "expertId": expert["id"],
    })
    assert blocked.status_code == 200 and blocked.json()["code"] == 4004


def test_skill_delete_cleans_direct_binding_and_package_member(env):
    env.use("admin")
    victim = ok(env.post("/skills", json={
        "title": "待删除技能 V", "instructions": "仅用于删除清理验收。",
        "allowedTools": ["list_issues"], "shared": False,
    }))
    assert victim["builtin"] is False and victim["ownerId"] == env.ids.admin
    pkg = ok(env.post("/skill-packages", json={"name": "待清空包", "skillIds": [victim["id"]]}))
    expert = _office(env)
    binding = ok(env.put("/experts/%d/skills" % expert["id"], json={
        "skillIds": [victim["id"]], "packageIds": [pkg["id"]],
    }))["skillBinding"]
    before = binding["bindingVersion"]
    ok(env.delete("/skills/%d" % victim["id"]))
    after = ok(env.get("/experts/%d/skills" % expert["id"]))["skillBinding"]
    assert after["boundSkills"] == [] and after["effectiveSkills"] == []
    assert [p["id"] for p in after["boundPackages"]] == [pkg["id"]]
    assert after["boundPackages"][0]["skillIds"] == []
    assert after["ignoredPackages"][0]["id"] == pkg["id"]
    assert after["bindingVersion"] == before + 1
    package_view = next(p for p in ok(env.get("/skill-packages?includeDisabled=1"))["items"]
                       if p["id"] == pkg["id"])
    assert package_view["skillIds"] == [] and package_view["version"] == 2


def test_strict_runtime_filter_never_reopens_capability_tools():
    names = ["list_issues", "write_file", "memory_search"]
    # 兼容旧显式技能路径仍保留能力工具；R4 绑定路径的 strict=True 只能保留技能声明集。
    loose = ai_runtime._filter_runtime_tool_names(names, ["list_issues"])
    assert "write_file" in loose and "memory_search" in loose
    strict = ai_runtime._filter_runtime_tool_names(names, ["list_issues"], strict=True)
    assert strict == ["list_issues"]
    assert ai_runtime._filter_runtime_tool_names(names, [], strict=True) == []
    assert ai_runtime._filter_runtime_tool_names(names, None, strict=True) == names
