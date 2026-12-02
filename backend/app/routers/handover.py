"""租约交接 HTTP 路由：把 HandoverHub 的领域动作暴露成接口，并支持剧本复演。

接口前缀 /api/handover，与通用资源路由 /api/{module} 不冲突（路径段更多）。
会话保存在进程内存里，用 session_id 区分；每个会话一个独立 HandoverHub。
"""
from __future__ import annotations

from dataclasses import asdict
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.handover.errors import HandoverError
from app.handover.hub import HandoverHub
from app.handover.model import Clock
from app.handover.view import handover_view
from app.scenarios import (
    scenario_expired,
    scenario_inflight,
    scenario_onsite,
)

router = APIRouter(prefix="/api/handover", tags=["租约交接"])

SESSIONS: dict[str, HandoverHub] = {}

REPLAYS = {
    "expired": scenario_expired.scenario_expired_then_handover,
    "onsite_with_s08": scenario_onsite.scenario_archive_with_s08,
    "onsite_without_s08": scenario_onsite.scenario_archive_without_s08,
    "inflight_accepted": scenario_inflight.scenario_a_accepted,
    "inflight_rejected": scenario_inflight.scenario_a_rejected,
}


def _hub(session_id: str) -> HandoverHub:
    hub = SESSIONS.get(session_id)
    if hub is None:
        raise HTTPException(status_code=404, detail=f"交接会话 {session_id} 不存在")
    return hub


def _enum_value(value: Any) -> Any:
    return value.value if hasattr(value, "value") else value


def _serialize(obj: Any) -> Any:
    if hasattr(obj, "__dataclass_fields__"):
        return {key: _enum_value(value) for key, value in asdict(obj).items()}
    if isinstance(obj, list):
        return [_serialize(item) for item in obj]
    return _enum_value(obj)


def _snapshot(hub: HandoverHub) -> dict[str, Any]:
    return {
        "now": hub.clock.now,
        "schedules": [_serialize(s) for s in hub.schedules.values()],
        "leases": [_serialize(l) for l in hub.leases],
        "reports": [_serialize(r) for r in hub.reports],
        "receipts": [_serialize(r) for r in hub.receipts],
        "late_materials": [_serialize(r) for r in hub.late_materials],
        "onsite_records": [_serialize(r) for r in hub.onsite_records],
        "berths": [_serialize(b) for b in hub.berths],
    }


def _run(hub: HandoverHub, action: str, func) -> dict[str, Any]:
    try:
        result = func()
    except HandoverError as exc:
        return {"ok": False, "message": str(exc), "action": action}
    payload: dict[str, Any] = {"ok": True, "message": "操作成功", "action": action}
    if result is None:
        return payload
    # SubmitResult：拆成报告条目 + 回执 + 领域消息
    if hasattr(result, "report") and hasattr(result, "receipt"):
        payload["message"] = result.message
        payload["entry"] = _serialize(result.report)
        payload["receipt"] = _serialize(result.receipt)
        return payload
    payload["entry"] = _serialize(result)
    return payload


# --------------------------------------------------------------- 请求体
class SessionCreate(BaseModel):
    start: int = 0


class ScheduleBody(BaseModel):
    session_id: str
    plan_date: str
    route_code: str
    crew: str


class ClaimBody(BaseModel):
    session_id: str
    schedule_id: int
    crew: str
    ttl: int


class ReportBody(BaseModel):
    session_id: str
    schedule_id: int
    credential_code: str
    result: str
    report_code: str


class ConfirmBody(BaseModel):
    session_id: str
    schedule_id: int
    credential_code: str
    report_id: int


class ResolveBody(BaseModel):
    session_id: str
    schedule_id: int
    report_id: int
    accepted: bool


class SignoffBody(BaseModel):
    session_id: str
    schedule_id: int
    credential_code: str
    report_id: int
    point_name: str


class ArchiveBody(BaseModel):
    session_id: str
    point_name: str
    archive_list_id: str
    listed_report_ids: list[int] = Field(default_factory=list)


class BerthBody(BaseModel):
    session_id: str
    schedule_id: int
    credential_code: str


class TickBody(BaseModel):
    session_id: str
    delta: int = 1


class ReplayBody(BaseModel):
    name: str


# --------------------------------------------------------------- 接口
@router.post("/sessions")
def create_session(body: SessionCreate) -> dict[str, Any]:
    session_id = uuid4().hex[:12]
    SESSIONS[session_id] = HandoverHub(Clock(start=body.start))
    return {"ok": True, "session_id": session_id, "now": body.start}


@router.get("/sessions/{session_id}/snapshot")
def get_snapshot(session_id: str) -> dict[str, Any]:
    return _snapshot(_hub(session_id))


@router.get("/sessions/{session_id}/view")
def get_view(session_id: str, schedule_id: int) -> dict[str, Any]:
    return handover_view(_hub(session_id), schedule_id).to_dict()


@router.post("/schedules")
def register_schedule(body: ScheduleBody) -> dict[str, Any]:
    hub = _hub(body.session_id)
    return _run(hub, "登记排期",
                lambda: hub.register_schedule(body.plan_date, body.route_code, body.crew))


@router.post("/leases/claim")
def claim_lease(body: ClaimBody) -> dict[str, Any]:
    hub = _hub(body.session_id)
    return _run(hub, "领取租约",
                lambda: hub.claim_lease(body.schedule_id, body.crew, body.ttl))


@router.post("/reports/submit")
def submit_report(body: ReportBody) -> dict[str, Any]:
    hub = _hub(body.session_id)
    return _run(hub, "报送报告",
                lambda: hub.submit_report(
                    body.schedule_id, body.credential_code, body.result, body.report_code))


@router.post("/reports/confirm")
def confirm_report(body: ConfirmBody) -> dict[str, Any]:
    hub = _hub(body.session_id)
    return _run(hub, "完成确认",
                lambda: hub.confirm_completion(
                    body.schedule_id, body.credential_code, body.report_id))


@router.post("/reports/resolve")
def resolve_report(body: ResolveBody) -> dict[str, Any]:
    hub = _hub(body.session_id)
    return _run(hub, "在途回查",
                lambda: hub.resolve_confirmation(
                    body.schedule_id, body.report_id, accepted=body.accepted))


@router.post("/onsite/signoff")
def onsite_signoff(body: SignoffBody) -> dict[str, Any]:
    hub = _hub(body.session_id)
    return _run(hub, "现场签收",
                lambda: hub.onsite_signoff(
                    body.schedule_id, body.credential_code, body.report_id, body.point_name))


@router.post("/onsite/archive")
def onsite_archive(body: ArchiveBody) -> dict[str, Any]:
    hub = _hub(body.session_id)
    try:
        result = hub.archive_onsite_list(
            body.point_name, body.archive_list_id, body.listed_report_ids)
    except HandoverError as exc:
        return {"ok": False, "message": str(exc), "action": "回港归档"}
    return {"ok": True, "message": "清单已归档", "action": "回港归档", "entry": result}


@router.post("/berths/apply")
def apply_berth(body: BerthBody) -> dict[str, Any]:
    hub = _hub(body.session_id)
    return _run(hub, "申请船位",
                lambda: hub.apply_berth(body.schedule_id, body.credential_code))


@router.post("/clock/tick")
def tick_clock(body: TickBody) -> dict[str, Any]:
    hub = _hub(body.session_id)
    try:
        hub.clock.tick(body.delta)
        swept = hub.sweep_all_expirations()
    except (HandoverError, ValueError) as exc:
        return {"ok": False, "message": str(exc), "action": "推进时钟"}
    return {
        "ok": True, "message": "时钟已推进并清扫到期租约", "action": "推进时钟",
        "now": hub.clock.now,
        "expired_lease_ids": [lease.id for lease in swept],
    }


@router.post("/replays")
def run_replay(body: ReplayBody) -> dict[str, Any]:
    """用独立会话复演指定剧本，返回逐步日志。"""
    targets = REPLAYS if body.name == "all" else {body.name: REPLAYS.get(body.name)}
    if None in targets:
        raise HTTPException(status_code=404,
                            detail=f"未知剧本：{body.name}，可选 {sorted(REPLAYS)} / all")
    logs: list[str] = []
    failures: list[str] = []
    for name, func in targets.items():
        logs.append(f"### {name}")
        try:
            logs.extend(func())
            logs.append(f"[通过] {name}")
        except AssertionError as exc:
            failures.append(name)
            logs.append(f"[失败] {name}：{exc}")
    return {
        "ok": not failures, "name": body.name, "logs": logs,
        "failures": failures,
    }
