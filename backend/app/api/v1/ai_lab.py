"""本地 AI 实验台 API：管理员专用，所有记录归 Self 数据库所有。

网关不可用时只允许草稿/预设/数据集/配方编辑；不会创建伪 running 或伪成功记录。
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Query
from sqlalchemy.orm import Session

from app.api.v1.local_ai import require_local_ai_admin
from app.core.deps import get_db
from app.models.ai_lab import (
    AiLabAdapter, AiLabComparison, AiLabDataset, AiLabDatasetVersion,
    AiLabPreset, AiLabRun, AiLabTrainingJob, AiLabTrainingRecipe,
)
from app.models.user import User
from app.services import ai_lab
from app.utils.response import fail_response, success_response

router = APIRouter()


def _bad(exc: Exception):
    return fail_response(str(exc) or "参数不合法", 4000)


def _not_found(message: str):
    return fail_response(message, 4004)


def _preset_owned(db: Session, user: User, preset_id: int) -> Optional[AiLabPreset]:
    return (
        db.query(AiLabPreset)
        .filter(AiLabPreset.id == preset_id, AiLabPreset.user_id == user.id)
        .first()
    )


def _run_owned(db: Session, user: User, run_id: int) -> Optional[AiLabRun]:
    return (
        db.query(AiLabRun)
        .filter(AiLabRun.id == run_id, AiLabRun.user_id == user.id)
        .first()
    )


def _dataset_owned(db: Session, user: User, dataset_id: int) -> Optional[AiLabDataset]:
    return (
        db.query(AiLabDataset)
        .filter(AiLabDataset.id == dataset_id, AiLabDataset.user_id == user.id)
        .first()
    )


def _dataset_version(db: Session, dataset_id: int, version: int) -> Optional[AiLabDatasetVersion]:
    return (
        db.query(AiLabDatasetVersion)
        .filter(
            AiLabDatasetVersion.dataset_id == dataset_id,
            AiLabDatasetVersion.version == version,
        )
        .first()
    )


def _recipe_owned(db: Session, user: User, recipe_id: int) -> Optional[AiLabTrainingRecipe]:
    return (
        db.query(AiLabTrainingRecipe)
        .filter(AiLabTrainingRecipe.id == recipe_id, AiLabTrainingRecipe.user_id == user.id)
        .first()
    )


def _job_owned(db: Session, user: User, job_id: int) -> Optional[AiLabTrainingJob]:
    return (
        db.query(AiLabTrainingJob)
        .filter(AiLabTrainingJob.id == job_id, AiLabTrainingJob.user_id == user.id)
        .first()
    )


def _gateway_ready(db: Session) -> Dict[str, Any]:
    """Fresh probe; callers must refuse execution when online is false."""
    return ai_lab.probe_gateway(db)


def _offline_message(gw: Dict[str, Any]) -> str:
    reason = gw.get("reason") or "本地 AI 网关不可用"
    return "本地 AI 网关当前不可用，未执行、未创建伪成功记录：" + str(reason)


@router.get("/overview", summary="本地 AI 实验台总览（实时网关状态、参数与训练门禁）")
def lab_overview(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    return success_response(ai_lab.overview(db, current_user))


@router.get("/meta", summary="AI Lab 能力与参数 schema")
def lab_meta(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    gw = ai_lab.probe_gateway(db)
    schema = gw.get("schema") or {}
    return success_response({
        "gateway": gw,
        "parameters": ai_lab.parameter_schema(db),
        "defaults": ai_lab.default_params(),
        "trainer": ai_lab.trainer_state(),
        "limits": {"maxCompareSets": ai_lab.MAX_COMPARE_SETS, "maxPromptChars": ai_lab.MAX_PROMPT_CHARS, "maxDatasetChars": ai_lab.MAX_DATASET_CHARS},
        "methods": sorted(ai_lab.TRAINER_METHODS),
        "modelIds": schema.get("modelIds") or [],
    })


@router.post("/preview", summary="生成参数调试的最终请求预览（不发送）")
def lab_preview(
    payload: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    try:
        out = ai_lab.build_request_preview(payload, ai_lab.allowed_parameter_keys(db))
    except ValueError as exc:
        return _bad(exc)
    return success_response(out)


@router.get("/presets", summary="我的 AI Lab 预设")
def list_presets(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    rows = (
        db.query(AiLabPreset)
        .filter(AiLabPreset.user_id == current_user.id)
        .order_by(AiLabPreset.id.desc())
        .all()
    )
    return success_response({"items": [ai_lab.preset_dict(x) for x in rows]})


@router.post("/presets", summary="保存参数预设")
def create_preset(
    payload: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    try:
        p = ai_lab.create_preset(db, current_user, payload)
    except ValueError as exc:
        return _bad(exc)
    return success_response(ai_lab.preset_dict(p))


@router.put("/presets/{preset_id}", summary="更新参数预设")
def update_preset(
    preset_id: int,
    payload: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    p = _preset_owned(db, current_user, preset_id)
    if not p:
        return _not_found("预设不存在")
    try:
        p = ai_lab.update_preset(db, p, payload)
    except ValueError as exc:
        db.rollback()
        return _bad(exc)
    return success_response(ai_lab.preset_dict(p))


@router.delete("/presets/{preset_id}", summary="删除参数预设")
def delete_preset(
    preset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    p = _preset_owned(db, current_user, preset_id)
    if not p:
        return _not_found("预设不存在")
    db.delete(p)
    db.commit()
    return success_response({"deleted": preset_id})


@router.get("/runs", summary="AI Lab 单次调试与对照运行")
def list_runs(
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    q = db.query(AiLabRun).filter(AiLabRun.user_id == current_user.id)
    total = q.count()
    rows = q.order_by(AiLabRun.id.desc()).limit(limit).all()
    return success_response({"items": [ai_lab.run_dict(x) for x in rows], "total": total})


@router.post("/runs", summary="发起单次参数调试（真实网关可用时才执行）")
def create_run(
    payload: Dict[str, Any] = Body(...),
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    gw = _gateway_ready(db)
    if not gw.get("online"):
        return fail_response(_offline_message(gw), 5030)
    try:
        r = ai_lab.create_run(db, current_user, payload, allowed_keys=ai_lab.allowed_parameter_keys(db))
    except ValueError as exc:
        return _bad(exc)
    if background_tasks is not None:
        background_tasks.add_task(ai_lab.execute_run_job, r.id)
    return success_response(ai_lab.run_dict(r), "调试运行已排队")


@router.get("/runs/{run_id}", summary="AI Lab 运行详情")
def get_run(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    r = _run_owned(db, current_user, run_id)
    if not r:
        return _not_found("运行不存在")
    return success_response(ai_lab.run_dict(r))


@router.post("/runs/{run_id}/cancel", summary="取消 AI Lab 运行（不自动重试）")
def cancel_run(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    r = _run_owned(db, current_user, run_id)
    if not r:
        return _not_found("运行不存在")
    ok = ai_lab.cancel_run(db, current_user, r)
    return success_response({"cancelled": bool(ok), "run": ai_lab.run_dict(r)}, "已记录取消请求" if ok else "该运行已结束，不能再取消")


@router.get("/comparisons", summary="参数对照实验列表")
def list_comparisons(
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    rows = (
        db.query(AiLabComparison)
        .filter(AiLabComparison.user_id == current_user.id)
        .order_by(AiLabComparison.id.desc())
        .limit(limit)
        .all()
    )
    out = []
    for c in rows:
        runs = (
            db.query(AiLabRun)
            .filter(AiLabRun.group_key == c.group_key, AiLabRun.user_id == current_user.id)
            .order_by(AiLabRun.id.asc())
            .all()
        )
        out.append({"comparison": ai_lab.compare_dict(c), "runs": [ai_lab.run_dict(r) for r in runs]})
    return success_response({"items": out})


@router.post("/comparisons", summary="发起受控参数对照（2–5 组，顺序执行）")
def create_comparison(
    payload: Dict[str, Any] = Body(...),
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    gw = _gateway_ready(db)
    if not gw.get("online"):
        return fail_response(_offline_message(gw), 5030)
    try:
        c, runs = ai_lab.create_comparison(db, current_user, payload, ai_lab.allowed_parameter_keys(db))
    except ValueError as exc:
        db.rollback()
        return _bad(exc)
    if background_tasks is not None:
        background_tasks.add_task(ai_lab.execute_comparison_job, c.group_key)
    return success_response({"comparison": ai_lab.compare_dict(c), "runs": [ai_lab.run_dict(r) for r in runs]}, "参数对照已排队")


@router.get("/comparisons/{group_key}", summary="参数对照实验详情")
def get_comparison(
    group_key: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    c = (
        db.query(AiLabComparison)
        .filter(AiLabComparison.group_key == group_key, AiLabComparison.user_id == current_user.id)
        .first()
    )
    if not c:
        return _not_found("对照实验不存在")
    runs = (
        db.query(AiLabRun)
        .filter(AiLabRun.group_key == group_key, AiLabRun.user_id == current_user.id)
        .order_by(AiLabRun.id.asc())
        .all()
    )
    return success_response({"comparison": ai_lab.compare_dict(c), "runs": [ai_lab.run_dict(r) for r in runs]})


@router.post("/comparisons/{group_key}/cancel", summary="取消对照实验及其排队运行")
def cancel_comparison(
    group_key: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    try:
        ok = ai_lab.cancel_comparison(db, current_user, group_key)
    except ValueError as exc:
        return _not_found(str(exc))
    c = db.query(AiLabComparison).filter(AiLabComparison.group_key == group_key).first()
    return success_response({"cancelled": bool(ok), "comparison": ai_lab.compare_dict(c) if c else None}, "已记录取消请求")


@router.post("/comparisons/{group_key}/winner", summary="把对照赢家保存为可复用预设")
def winner_to_preset(
    group_key: str,
    payload: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    run_id = payload.get("runId")
    if not isinstance(run_id, int):
        return _bad(ValueError("runId 必须是整数"))
    try:
        p = ai_lab.set_winner(db, current_user, group_key, run_id, payload.get("name"))
    except ValueError as exc:
        return _bad(exc)
    return success_response(ai_lab.preset_dict(p), "已保存赢家预设")


@router.get("/datasets", summary="AI Lab 数据集与版本")
def list_datasets(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    rows = (
        db.query(AiLabDataset)
        .filter(AiLabDataset.user_id == current_user.id)
        .order_by(AiLabDataset.id.desc())
        .all()
    )
    items = []
    for d in rows:
        v = _dataset_version(db, d.id, d.latest_version)
        items.append({"dataset": ai_lab.dataset_dict(d), "latest": ai_lab.dataset_version_dict(v) if v else None})
    return success_response({"items": items, "trainer": ai_lab.trainer_state()})


@router.post("/datasets", summary="创建带不可变版本的 AI Lab 数据集")
def create_dataset(
    payload: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    try:
        d = ai_lab.create_dataset(db, current_user, payload)
    except ValueError as exc:
        db.rollback()
        return _bad(exc)
    v = _dataset_version(db, d.id, d.latest_version)
    return success_response({"dataset": ai_lab.dataset_dict(d), "version": ai_lab.dataset_version_dict(v, include_items=30) if v else None})


@router.get("/datasets/{dataset_id}", summary="数据集详情及版本预览")
def get_dataset(
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    d = _dataset_owned(db, current_user, dataset_id)
    if not d:
        return _not_found("数据集不存在")
    rows = (
        db.query(AiLabDatasetVersion)
        .filter(AiLabDatasetVersion.dataset_id == d.id)
        .order_by(AiLabDatasetVersion.version.desc())
        .all()
    )
    latest = _dataset_version(db, d.id, d.latest_version)
    return success_response({
        "dataset": ai_lab.dataset_dict(d),
        "versions": [ai_lab.dataset_version_dict(x) for x in rows],
        "latest": ai_lab.dataset_version_dict(latest, include_items=30) if latest else None,
    })


@router.post("/datasets/{dataset_id}/versions", summary="追加数据集的新不可变版本")
def add_dataset_version(
    dataset_id: int,
    payload: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    d = _dataset_owned(db, current_user, dataset_id)
    if not d:
        return _not_found("数据集不存在")
    try:
        v = ai_lab.add_dataset_version(db, d, payload.get("content") or "")
    except ValueError as exc:
        db.rollback()
        return _bad(exc)
    return success_response({"dataset": ai_lab.dataset_dict(d), "version": ai_lab.dataset_version_dict(v, include_items=30)})


@router.delete("/datasets/{dataset_id}", summary="删除未被训练配方引用的数据集")
def delete_dataset(
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    d = _dataset_owned(db, current_user, dataset_id)
    if not d:
        return _not_found("数据集不存在")
    ref = db.query(AiLabTrainingRecipe).filter(AiLabTrainingRecipe.dataset_id == d.id).first()
    if ref:
        return fail_response("有训练配方引用该数据集，不能删除", 4009)
    db.query(AiLabDatasetVersion).filter(AiLabDatasetVersion.dataset_id == d.id).delete(synchronize_session=False)
    db.delete(d)
    db.commit()
    return success_response({"deleted": dataset_id})


@router.get("/training", summary="训练配方、任务与适配器（真实 trainer 门禁）")
def training_overview(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    ai_lab.reconcile_training_jobs(db, current_user.id)
    recipes = db.query(AiLabTrainingRecipe).filter(AiLabTrainingRecipe.user_id == current_user.id).order_by(AiLabTrainingRecipe.id.desc()).all()
    jobs = db.query(AiLabTrainingJob).filter(AiLabTrainingJob.user_id == current_user.id).order_by(AiLabTrainingJob.id.desc()).limit(100).all()
    adapters = db.query(AiLabAdapter).filter(AiLabAdapter.user_id == current_user.id).order_by(AiLabAdapter.id.desc()).all()
    return success_response({"recipes": [ai_lab.recipe_dict(x) for x in recipes], "jobs": [ai_lab.job_dict(x) for x in jobs], "adapters": [ai_lab.adapter_dict(x) for x in adapters], "trainer": ai_lab.trainer_state()})


@router.post("/training/recipes", summary="保存 LoRA / QLoRA 训练配方草稿")
def create_recipe(
    payload: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    try:
        r = ai_lab.create_recipe(db, current_user, payload)
    except ValueError as exc:
        db.rollback()
        return _bad(exc)
    return success_response(ai_lab.recipe_dict(r))


@router.post("/training/recipes/{recipe_id}/jobs", summary="提交训练任务（无 trainer 时只记录 blocked）")
def create_training_job(
    recipe_id: int,
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    try:
        j = ai_lab.create_training_job(db, current_user, recipe_id)
    except ValueError as exc:
        return _bad(exc)
    if j.status == "queued" and background_tasks is not None:
        background_tasks.add_task(ai_lab.run_controlled_training_job, j.id)
    msg = "训练器不可用，任务已记录为 blocked，未伪造成运行中" if j.status == "blocked" else "训练任务已排队（受控测试 trainer，非真实 GPU 训练）"
    return success_response(ai_lab.job_dict(j), msg)


@router.get("/training/jobs/{job_id}", summary="训练任务详情（日志、指标、变更历史）")
def get_training_job(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    ai_lab.reconcile_training_jobs(db, current_user.id)
    j = _job_owned(db, current_user, job_id)
    if not j:
        return _not_found("训练任务不存在")
    return success_response(ai_lab.job_dict(j))


@router.post("/training/jobs/{job_id}/cancel", summary="取消排队或运行的训练任务")
def cancel_training_job(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    j = _job_owned(db, current_user, job_id)
    if not j:
        return _not_found("训练任务不存在")
    if j.status not in ("queued", "running"):
        return success_response({"cancelled": False, "job": ai_lab.job_dict(j)}, "任务不在可取消状态")
    j.cancel_requested = True
    j.status = "cancelled"
    j.logs_json = list(j.logs_json or []) + [{"at": ai_lab.iso(ai_lab._now()), "stage": "cancel", "level": "warning", "message": "用户取消训练任务；不自动重试"}]
    db.commit()
    db.refresh(j)
    return success_response({"cancelled": True, "job": ai_lab.job_dict(j)}, "已记录取消请求")


@router.post("/training/jobs/{job_id}/retry", summary="重试失败/取消/中断的受控测试训练任务")
def retry_training_job(
    job_id: int,
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    try:
        j = ai_lab.retry_training_job(db, current_user, job_id)
    except LookupError as exc:
        return _not_found(str(exc))
    except ValueError as exc:
        return _bad(exc)
    if background_tasks is not None:
        background_tasks.add_task(ai_lab.run_controlled_training_job, j.id)
    return success_response(ai_lab.job_dict(j), "训练任务已重新排队（受控测试 trainer）")


@router.post("/training/jobs/{job_id}/publish", summary="用户确认后发布受控测试适配器到 AI Lab 注册表")
def publish_training_adapter(
    job_id: int,
    payload: Optional[Dict[str, Any]] = Body(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    try:
        a = ai_lab.publish_training_adapter(db, current_user, job_id, (payload or {}).get("name"))
    except LookupError as exc:
        return _not_found(str(exc))
    except ValueError as exc:
        db.rollback()
        return _bad(exc)
    return success_response(ai_lab.adapter_dict(a), "已发布受控测试适配器（仅 AI Lab 注册表，不会更改真实模型）")


@router.post("/training/adapters/{adapter_id}/rollback", summary="一键回滚已发布的受控测试适配器")
def rollback_training_adapter(
    adapter_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_local_ai_admin),
):
    try:
        a = ai_lab.rollback_training_adapter(db, current_user, adapter_id)
    except LookupError as exc:
        return _not_found(str(exc))
    except ValueError as exc:
        return _bad(exc)
    return success_response(ai_lab.adapter_dict(a), "已回滚发布：适配器不再启用（未更改真实网关模型）")
