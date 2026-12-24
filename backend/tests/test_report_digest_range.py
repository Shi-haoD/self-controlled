"""日期区间、用户范围和真实数据集进入报告摘要的回归测试。"""
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1 import dataset
from app.api.v1 import octop_ppt as octop
from app.models.biz import BizDaily


@pytest.fixture()
def digest_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    BizDaily.__table__.create(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = Session()
    db.add_all([
        BizDaily(user_id=1, work_date=date(2026, 12, 22), project="Alpha", content="实现周报修复",
                 actual_hours=3.0, work_type="开发", difficulty="高", urgency="高"),
        BizDaily(user_id=1, work_date=date(2026, 12, 24), project="Beta", content="联调验收",
                 actual_hours=2.0, work_type="测试", difficulty="中", urgency="中"),
        BizDaily(user_id=2, work_date=date(2026, 12, 23), project="Zeta", content="其他用户记录",
                 actual_hours=9.0, work_type="开发", difficulty="中", urgency="中"),
        BizDaily(user_id=1, work_date=date(2026, 12, 25), project="Alpha", content="",
                 actual_hours=0.0, rest_hours=8.0, rest_type="双休"),
        BizDaily(user_id=1, work_date=date(2026, 1, 10), project="OldProject", content="区间外旧记录",
                 actual_hours=8.0, work_type="开发"),
    ])
    db.commit()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def test_digest_uses_confirmed_period_owner_scope_and_root_dataset(monkeypatch, digest_db):
    monkeypatch.setattr(octop, "is_superuser", lambda user, db: False)
    monkeypatch.setattr(dataset, "is_superuser", lambda user, db: False)
    md = octop._build_digest(
        digest_db, SimpleNamespace(id=1), ["daily_by_project"], 2026,
        period="2026-12-21 ~ 2026-12-27",
    )
    assert md.splitlines()[0] == "# 工作数据（2026-12-21 ~ 2026-12-27）"
    assert "- 记录条数：3（其中工作记录 2）" in md
    assert "- 累计工时：5.0 小时" in md
    assert "- 覆盖项目数：2" in md
    assert "- 有工时的工作日：2 天" in md
    assert "Alpha" in md and "Beta" in md
    assert "Zeta" not in md
    assert "OldProject" not in md
    # 默认数据集必须真的进入摘要（旧实现传 user=None，异常被吞后整段消失）。
    assert "## 按项目汇总工时（daily_by_project）" in md
    assert '"projectCount": 2' in md and '"totalHours": 5.0' in md


def test_digest_admin_scope_keeps_all_users_in_selected_period(monkeypatch, digest_db):
    monkeypatch.setattr(octop, "is_superuser", lambda user, db: True)
    monkeypatch.setattr(dataset, "is_superuser", lambda user, db: True)
    md = octop._build_digest(
        digest_db, SimpleNamespace(id=1), ["daily_by_project"], 2026,
        period="2026-12-21 ~ 2026-12-27",
    )
    assert "- 记录条数：4（其中工作记录 3）" in md
    assert "- 累计工时：14.0 小时" in md
    assert "- 覆盖项目数：3" in md
    assert "Zeta" in md
    assert "OldProject" not in md


def test_digest_range_falls_back_to_year_only_for_missing_or_invalid_period():
    assert octop._digest_range(2026, "2026-12-21 ~ 2026-12-27") == (date(2026, 12, 21), date(2026, 12, 27))
    assert octop._digest_range(2026, "") == (date(2026, 1, 1), date(2026, 12, 31))
    assert octop._digest_range(2026, "2026-12-28 ~ 2026-12-21") == (date(2026, 1, 1), date(2026, 12, 31))
    assert octop._digest_range(2026, "not-a-date") == (date(2026, 1, 1), date(2026, 12, 31))
