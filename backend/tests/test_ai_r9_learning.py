"""R9 learning-center API tests: versioned courses, prerequisite gates, quizzes and per-user persistence."""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

@compiles(JSONB, "sqlite")
def _jsonb_to_sqlite(element, compiler, **kw):
    return "JSON"

from app.api.v1 import ai_learning as ai_learning_api
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.ai_learning import AiLearningProgress, AiLearningQuizAttempt
from app.models.base import Base
from app.models.user import Role, User


TABLES = [Role.__table__, User.__table__, AiLearningProgress.__table__, AiLearningQuizAttempt.__table__]


def ok(resp):
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("code") == 0, body
    return body.get("data")


def bad(resp, *codes):
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("code") in tuple(codes), body
    return body


@pytest.fixture
def env(tmp_path):
    engine = create_engine("sqlite:///" + (tmp_path / "ai-learning.sqlite3").as_posix(), connect_args={"check_same_thread": False}, future=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine, tables=TABLES)
    with Session() as db:
        role = Role(role_name="学习者", role_code="learner", permissions=[])
        db.add(role); db.flush()
        alice = User(username="r9-alice", password="x", real_name="Alice", role_id=role.id)
        bob = User(username="r9-bob", password="x", real_name="Bob", role_id=role.id)
        db.add_all([alice, bob]); db.commit()
        ids = SimpleNamespace(alice=alice.id, bob=bob.id)
    state = {"user_id": ids.alice}

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    def override_user():
        with Session() as db:
            return db.get(User, state["user_id"])

    app = FastAPI()
    app.include_router(ai_learning_api.router, prefix="/api/v1/ai-learning")
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    client = TestClient(app)
    ns = SimpleNamespace(Session=Session, client=client, ids=ids)
    ns.use = lambda name: state.__setitem__("user_id", ids.__dict__[name])
    try:
        yield ns
    finally:
        client.close(); engine.dispose()


def test_course_catalog_prerequisites_personal_notes_quiz_and_isolation(env):
    env.use("alice")
    cat = ok(env.client.get("/api/v1/ai-learning/courses"))
    assert cat["version"] == "2026-12-24.2" and len(cat["courses"]) == 3
    by_id = {c["id"]: c for c in cat["courses"]}
    beginner = by_id["ai-zero-foundations"]
    assert beginner["lessonCount"] == 10 and beginner["lessons"][0]["id"] == "ai-landscape"
    course = by_id["local-ai-foundations"]
    assert course["lessonCount"] == 6 and [x["id"] for x in course["lessons"]][0] == "prompt-roles"
    practice = by_id["ai-workflow-practice"]
    assert practice["lessonCount"] == 6 and practice["lessons"][0]["id"] == "workflow-report-brief"
    assert practice["lessons"][-1]["id"] == "workflow-reusable"
    assert all("content" not in x for x in cat["courses"][0]["lessons"])
    assert all("content" not in x for x in course["lessons"])
    intro = ok(env.client.get("/api/v1/ai-learning/courses/ai-landscape?includeAnswers=true"))
    assert intro["course"]["id"] == "ai-zero-foundations" and len(intro["quiz"]) == 2
    assert "content" in intro["lesson"] and intro["quiz"][0]["answer"] == 0 and intro["quiz"][1]["answer"] == 1
    assert all("（" in x for x in [intro["lesson"]["content"]])
    detail = ok(env.client.get("/api/v1/ai-learning/courses/prompt-roles"))
    assert detail["lesson"]["content"] and "quiz" in detail and "answer" not in detail["quiz"][0]
    with_answers = ok(env.client.get("/api/v1/ai-learning/courses/prompt-roles?includeAnswers=true"))
    assert "answer" in with_answers["quiz"][0]
    assert bad(env.client.get("/api/v1/ai-learning/courses/no-such-lesson"), 4004)

    initial = ok(env.client.get("/api/v1/ai-learning/state"))
    assert initial["completedCount"] == 0 and initial["progress"] == {}
    p = ok(env.client.post("/api/v1/ai-learning/lessons/prompt-roles/progress", json={"viewed": True, "note": "Alice 私人笔记-MARKER", "favorite": True}))
    assert p["favorite"] is True and p["note"] == "Alice 私人笔记-MARKER" and p["lastViewedAt"]
    assert bad(env.client.post("/api/v1/ai-learning/lessons/rag-citations/progress", json={"complete": True}), 4000)
    assert bad(env.client.post("/api/v1/ai-learning/lessons/prompt-roles/progress", json={"note": "x" * 8001}), 4000)

    wrong = ok(env.client.post("/api/v1/ai-learning/lessons/prompt-roles/quiz", json={"answers": [0, 0]}))
    assert wrong["score"] == 0 and wrong["passed"] is False and wrong["progress"]["status"] != "completed"
    bad(env.client.post("/api/v1/ai-learning/lessons/prompt-roles/quiz", json={"answers": []}), 4000)
    answers = [x["answer"] for x in with_answers["quiz"]]
    passed = ok(env.client.post("/api/v1/ai-learning/lessons/prompt-roles/quiz", json={"answers": answers}))
    assert passed["score"] == 100 and passed["passed"] is True and passed["progress"]["status"] == "completed"
    assert len(passed["results"]) == 2 and passed["results"][0]["correctAnswer"] == answers[0]
    after = ok(env.client.get("/api/v1/ai-learning/state"))
    assert after["completedLessonIds"] == ["prompt-roles"] and after["lastViewedLessonId"] == "prompt-roles"
    assert after["progress"]["prompt-roles"]["note"] == "Alice 私人笔记-MARKER"
    attempts = ok(env.client.get("/api/v1/ai-learning/attempts?lessonId=prompt-roles"))["items"]
    assert len(attempts) == 2 and attempts[0]["passed"] is True

    env.use("bob")
    assert ok(env.client.get("/api/v1/ai-learning/state"))["completedCount"] == 0
    assert ok(env.client.get("/api/v1/ai-learning/attempts"))["items"] == []
    assert ok(env.client.post("/api/v1/ai-learning/lessons/context-sampling/quiz", json={"answers": [1, 1]}))["progress"]["status"] != "completed"

    env.use("alice")
    assert ok(env.client.get("/api/v1/ai-learning/state"))["completedCount"] == 1
    ctx = ok(env.client.get("/api/v1/ai-learning/courses/context-sampling?includeAnswers=true"))
    p2 = ok(env.client.post("/api/v1/ai-learning/lessons/context-sampling/quiz", json={"answers": [x["answer"] for x in ctx["quiz"]]}))
    assert p2["progress"]["status"] == "completed"
    # persistence across a fresh HTTP request is the server state, not client localStorage
    assert ok(env.client.get("/api/v1/ai-learning/state"))["completedCount"] == 2
