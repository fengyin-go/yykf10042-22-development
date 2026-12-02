"""租约交接领域的数据模型与确定性时钟。

全部用 dataclass 表达，id 由 Hub 内的计数器分配，
保证同一剧本每次复演拿到完全一致的编号与凭据。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from app.handover.enums import (
    BerthStatus,
    GateType,
    LeaseStatus,
    ReportStatus,
    ScheduleStatus,
)


class Clock:
    """模拟时间：整数时刻，advance 前所有操作共用同一当前时刻。"""

    def __init__(self, start: int = 0) -> None:
        self.now = start

    def tick(self, delta: int = 1) -> int:
        if delta <= 0:
            raise ValueError("时钟只能向前推进")
        self.now += delta
        return self.now


@dataclass
class Schedule:
    """巡检排期：日期、路线（如 S08）、班组只是登记信息，交接能力挂在租约上。"""

    id: int
    plan_date: str
    route_code: str
    crew: str
    status: ScheduleStatus = ScheduleStatus.OPEN
    completed_round: Optional[int] = None
    completed_crew: Optional[str] = None
    completed_report_id: Optional[int] = None

    @property
    def is_done(self) -> bool:
        return self.status == ScheduleStatus.DONE


@dataclass
class ScheduleLease:
    """可到期的巡检排期租约；credential_code 即交接凭据编号。"""

    id: int
    schedule_id: int
    round_no: int
    crew: str
    claimed_at: int
    expires_at: int
    status: LeaseStatus = LeaseStatus.ACTIVE
    credential_code: str = ""

    def is_active_at(self, moment: int) -> bool:
        return self.status == LeaseStatus.ACTIVE and moment < self.expires_at


@dataclass
class CompletionReceipt:
    """完成回执：同一报告重复提交只保留同一份回执。"""

    code: str
    report_id: int
    schedule_id: int
    round_no: int
    crew: str
    issued_at: int


@dataclass
class InspectionReport:
    """巡检报告。late 材料保留 original_crew / original_round / original_sent_at。"""

    id: int
    schedule_id: int
    round_no: int
    crew: str
    credential_code: str
    result: str
    sent_at: int
    status: ReportStatus
    # 迟到材料的原归属（晚到材料保留原人和原轮次）
    original_crew: Optional[str] = None
    original_round: Optional[int] = None
    original_sent_at: Optional[int] = None
    gate: Optional[GateType] = None
    receipt_code: Optional[str] = None
    report_code: str = ""
    onsite_signed: bool = False
    onsite_point: Optional[str] = None
    onsite_signed_at: Optional[int] = None
    archive_list_id: Optional[str] = None


@dataclass
class LateMaterial:
    """旧轮迟到材料的独立留痕：永远不充当新班组报告。"""

    report_id: int
    schedule_id: int
    crew: str
    round_no: int
    original_sent_at: int
    received_at: int
    note: str


@dataclass
class OnsiteRecord:
    """现场验收点的签收登记；清单回港前 archived=False。"""

    id: int
    point_name: str
    schedule_id: int
    report_id: int
    route_code: str
    crew: str
    round_no: int
    signed_at: int
    lease_was_active: bool
    archived: bool = False
    archive_list_id: Optional[str] = None


@dataclass
class BerthApplication:
    """向码头申请的船位资格。"""

    id: int
    schedule_id: int
    crew: str
    round_no: int
    applied_at: int
    status: BerthStatus = BerthStatus.CONDITIONAL
    decided_at: Optional[int] = None
    note: str = ""
