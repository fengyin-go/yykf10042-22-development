"""S08 交接视图：再次进入同一排期时告诉接续班组当前该怎么办。"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Optional

from app.handover.enums import BerthStatus, GateType, ReportStatus, S08Mode
from app.handover.hub import HandoverHub
from app.handover.model import Schedule, ScheduleLease


@dataclass
class HandoverView:
    schedule_id: int
    route_code: str
    mode: str
    mode_advice: str
    active_lease_crew: Optional[str]
    active_lease_round: Optional[int]
    expires_at: Optional[int]
    now: int
    completed_crew: Optional[str]
    completed_round: Optional[int]
    receipt_code: Optional[str]
    waiting_gate: Optional[str]
    berth_status: str
    can_apply_berth: bool
    can_claim_lease: bool
    active_lease_count: int

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


_ADVICE = {
    S08Mode.WAIT_LEASE: "甲班租约仍有效，乙班不能重复领取，须等租约到期或甲班办结",
    S08Mode.CAN_PREPARE: "甲班确认仍在途且租约已到期：乙班可领取新一轮租约并先申请船位，报送结果待回查",
    S08Mode.MUST_WAIT: "甲班确认仍在途，乙班已接续：先不要重复报送，须等甲班结果回查后再领下一步",
    S08Mode.SIGN_OFF_PENDING_ARCHIVE: "甲班已在有效租约内现场签收，清单等回港归档，乙班不能再办有效完成",
    S08Mode.HANDOVER_OPEN: "原轮已过期且无有效完成/在途确认，乙班可接续办理新一轮",
    S08Mode.DONE_A: "该排期已由甲班办结，乙班不得再产生有效完成",
    S08Mode.DONE_B: "该排期已由乙班（接续轮）办结",
}


def _has_valid_completion(hub: HandoverHub, schedule_id: int) -> bool:
    return hub._valid_completion(schedule_id) is not None


def handover_view(hub: HandoverHub, schedule_id: int) -> HandoverView:
    schedule: Schedule = hub.get_schedule(schedule_id)
    now = hub.clock.now
    hub.sweep_all_expirations()
    active: Optional[ScheduleLease] = hub.active_lease(schedule_id)
    active_count = sum(
        1 for lease in hub.leases
        if lease.schedule_id == schedule_id and lease.is_active_at(now)
    )

    reports = [r for r in hub.reports if r.schedule_id == schedule_id]
    onsite_pending = hub._unarchived_onsite(schedule_id) is not None
    signoff_valid = any(
        r.status == ReportStatus.ARCHIVED_SIGNOFF for r in reports
    )
    in_flight = [r for r in reports if r.status == ReportStatus.IN_FLIGHT]
    pending_gate = next(
        (r.gate.value for r in reports if r.status == ReportStatus.PENDING_GATE),
        None,
    )
    receipt = hub.receipts_of(schedule_id)
    receipt_code = receipt[0].code if receipt else None

    # 1) 已有有效完成：排期登记班组为首轮（甲班），其余为接续班组
    if _has_valid_completion(hub, schedule_id):
        if schedule.completed_crew == schedule.crew:
            mode = S08Mode.DONE_A
        else:
            mode = S08Mode.DONE_B
    # 2) 有效租约内的现场签收，等待回港归档
    elif signoff_valid or onsite_pending:
        mode = S08Mode.SIGN_OFF_PENDING_ARCHIVE
    # 3) 已有挂起报告：乙班已接续，按闸门提示下一步
    elif any(r.status == ReportStatus.PENDING_GATE for r in reports):
        gate = next(r.gate for r in reports if r.status == ReportStatus.PENDING_GATE)
        if gate == GateType.ONSITE_ARCHIVE:
            mode = S08Mode.SIGN_OFF_PENDING_ARCHIVE
        else:
            mode = S08Mode.MUST_WAIT
    # 4) 甲班租约仍有效（且尚无乙班接续挂起）：乙班须等
    elif active is not None:
        mode = S08Mode.WAIT_LEASE
    # 5) 无有效租约、无挂起：在途确认时可先准备，否则可接续
    elif in_flight:
        mode = S08Mode.CAN_PREPARE
    else:
        mode = S08Mode.HANDOVER_OPEN

    # 船位：取该排期最近一笔申请的状态
    berth = next(
        (b for b in reversed(hub.berths) if b.schedule_id == schedule_id), None
    )
    berth_status = berth.status.value if berth else BerthStatus.NOT_APPLIED.value

    can_apply_berth = active is not None and not schedule.is_done
    can_claim_lease = active is None and not schedule.is_done

    return HandoverView(
        schedule_id=schedule_id, route_code=schedule.route_code, mode=mode.value,
        mode_advice=_ADVICE[mode],
        active_lease_crew=active.crew if active else None,
        active_lease_round=active.round_no if active else None,
        expires_at=active.expires_at if active else None, now=now,
        completed_crew=schedule.completed_crew, completed_round=schedule.completed_round,
        receipt_code=receipt_code, waiting_gate=pending_gate, berth_status=berth_status,
        can_apply_berth=can_apply_berth, can_claim_lease=can_claim_lease,
        active_lease_count=active_count,
    )
