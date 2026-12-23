"""R6: append-only per-run trace events."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.models.ai import AiRunEvent, AiRunStep

logger = logging.getLogger(__name__)

EVENT_LABELS = {
    'run_started': '运行开始',
    'model_round_started': '模型轮次开始',
    'model_round_completed': '模型回复完成',
    'tool_call': '调用工具',
    'tool_result': '工具返回',
    'approval_required': '等待审批',
    'approval_resolved': '审批已处理',
    'question_required': '等待用户回答',
    'question_resolved': '用户已响应',
    'run_finished': '运行结束',
    'run_error': '运行错误',
}

PHASE_BY_TYPE = {
    'run_started': 'lifecycle', 'run_finished': 'lifecycle', 'run_error': 'lifecycle',
    'model_round_started': 'model', 'model_round_completed': 'model',
    'tool_call': 'tool', 'tool_result': 'tool',
    'approval_required': 'approval', 'approval_resolved': 'approval',
    'question_required': 'question', 'question_resolved': 'question',
}


def _iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat(timespec='milliseconds')


def _json_safe(value: Any) -> Any:
    if isinstance(value, datetime):
        return _iso(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def append_event(
    session_factory: Any,
    run_id: int,
    event_type: str,
    *,
    phase: Optional[str] = None,
    round_no: Optional[int] = None,
    attempt: Optional[int] = None,
    tool_call_id: Optional[str] = None,
    step_id: Optional[int] = None,
    status: Optional[str] = None,
    title: Optional[str] = None,
    detail: str = '',
    duration_ms: Optional[int] = None,
    payload: Optional[dict] = None,
    dedupe_key: Optional[str] = None,
    event_time: Optional[datetime] = None,
) -> Optional[int]:
    """Append one immutable event. Best-effort: trace loss must not break a run."""
    for _ in range(3):
        db = session_factory()
        try:
            if dedupe_key:
                found = (
                    db.query(AiRunEvent.id).filter(
                        AiRunEvent.run_id == int(run_id),
                        AiRunEvent.dedupe_key == str(dedupe_key)[:120],
                    ).first()
                )
                if found:
                    return int(found[0])
            max_seq = (
                db.query(func.max(AiRunEvent.seq)).filter(AiRunEvent.run_id == int(run_id)).scalar()
                or 0
            )
            row = AiRunEvent(
                run_id=int(run_id), seq=int(max_seq) + 1, event_type=event_type,
                phase=phase or PHASE_BY_TYPE.get(event_type),
                round_no=round_no, attempt=attempt,
                tool_call_id=(str(tool_call_id)[:80] if tool_call_id is not None else None),
                step_id=step_id, status=status,
                title=(title or EVENT_LABELS.get(event_type, event_type))[:256],
                detail=(detail or None), duration_ms=duration_ms,
                payload=_json_safe(payload) if payload is not None else None,
                dedupe_key=(str(dedupe_key)[:120] if dedupe_key else None),
                event_time=event_time or datetime.now(),
            )
            db.add(row)
            db.commit()
            return int(row.id)
        except IntegrityError:
            db.rollback()
            continue
        except Exception as exc:  # missing optional table on an old test db, etc.
            db.rollback()
            logger.debug('ai_run_event append skipped: %s', exc)
            return None
        finally:
            db.close()
    return None


def event_public(row: AiRunEvent) -> dict:
    return {
        'id': row.id,
        'seq': row.seq,
        'type': row.event_type,
        'label': EVENT_LABELS.get(row.event_type, row.event_type),
        'phase': row.phase or PHASE_BY_TYPE.get(row.event_type, 'event'),
        'time': _iso(row.event_time),
        'durationMs': row.duration_ms,
        'round': row.round_no,
        'attempt': row.attempt,
        'toolCallId': row.tool_call_id,
        'stepId': row.step_id,
        'status': row.status,
        'title': row.title,
        'detail': row.detail or '',
        'payload': row.payload or {},
    }


def events_for_run(db: Any, run_id: int, limit: int = 1000) -> list[dict]:
    rows = (
        db.query(AiRunEvent).filter(AiRunEvent.run_id == int(run_id))
        .order_by(AiRunEvent.seq.asc()).limit(int(limit)).all()
    )
    return [event_public(row) for row in rows]


def max_round_for_run(session_factory: Any, run_id: int) -> int:
    """Continue round numbering when a single AiRun is reused by report stages."""
    db = session_factory()
    try:
        value = (
            db.query(func.max(AiRunEvent.round_no))
            .filter(AiRunEvent.run_id == int(run_id)).scalar()
        )
        return int(value or 0)
    except Exception:
        return 0
    finally:
        db.close()


def trace_summary(events: list[dict], run: Any = None) -> dict:
    """Derive inspector-friendly counters from the same event list the UI renders."""
    starts = [e for e in events if e['type'] == 'run_started']
    models = [e for e in events if e['type'] in ('model_round_started', 'model_round_completed')]
    completed = [e for e in events if e['type'] == 'model_round_completed']
    tools = [e for e in events if e['type'] == 'tool_call']
    tool_results = [e for e in events if e['type'] == 'tool_result']
    approvals = [e for e in events if e['type'] == 'approval_required']
    questions = [e for e in events if e['type'] == 'question_required']
    finished = next((e for e in reversed(events) if e['type'] == 'run_finished'), None)
    budgets = (starts[0]['payload'] or {}).get('budgets') if starts else None
    usage = (finished['payload'] or {}).get('usage') if finished else None
    if usage is None and run is not None:
        usage = {}
    return {
        'hasEvents': bool(events),
        'eventCount': len(events),
        'modelRoundCount': len(completed),
        'toolCallCount': len(tools),
        'toolResultCount': len(tool_results),
        'approvalCount': len(approvals),
        'questionCount': len(questions),
        'usage': usage or None,
        'budgets': budgets,
        'finished': bool(finished),
        'finishedAt': finished.get('time') if finished else None,
        'finishedStatus': (finished.get('payload') or {}).get('status') if finished else None,
        'legacy': not any(e['type'] in ('model_round_completed', 'run_started') for e in events),
    }


def legacy_step_events_from_steps(db: Any, run_id: int) -> list[dict]:
    """Read-only view for old runs that only had AiRunStep; never invents model rounds."""
    rows = (
        db.query(AiRunStep).filter(AiRunStep.run_id == int(run_id))
        .order_by(AiRunStep.seq.asc(), AiRunStep.id.asc()).all()
    )
    out = []
    for row in rows:
        out.append({
            'stepId': row.id,
            'name': row.name,
            'title': row.title or row.name,
            'args': row.args if isinstance(row.args, dict) else {},
            'ok': bool(row.ok),
            'result': row.result or '',
            'error': row.error or '',
            'durationMs': row.duration_ms or 0,
            'seq': row.seq,
            'time': _iso(row.create_time),
        })
    return out


def attach_trace(db: Any, run: Any, base: dict) -> dict:
    events = events_for_run(db, run.id)
    base['trace'] = {
        'events': events,
        'summary': trace_summary(events, run),
        'legacySteps': legacy_step_events_from_steps(db, run.id) if not events else [],
    }
    return base
