"""复演剧本三：甲班首份确认未返回时乙班接续并申请船位。

覆盖规则：
- 甲班确认在途且租约到期，乙班可先申请船位（可先准备）并试办报告；
- 船位资格不替代租约凭据：乙班报送仍走凭据受理，先挂「待回查」；
- 甲班「已受理 / 未受理」分别复演：
  - 已受理：完成归甲班，乙班报告阻断，乙班船位收回；
  - 未受理：甲班材料按迟到保留原时间原归属，乙班接续受理，船位转可使用；
- 两种复演刷新后都只有一份有效完成结果。
"""
from __future__ import annotations

from app.handover import (
    BerthStatus,
    Clock,
    HandoverHub,
    ReportStatus,
    S08Mode,
    ScheduleStatus,
)
from app.handover.view import handover_view

TEAM_A = "甲班"
TEAM_B = "乙班"


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _build_preface() -> tuple[HandoverHub, object, object, object, object]:
    clock = Clock(start=300)
    hub = HandoverHub(clock)
    schedule = hub.register_schedule("2026-12-02", "S08", TEAM_A)
    lease_a = hub.claim_lease(schedule.id, TEAM_A, ttl=10)
    a_first = hub.submit_report(schedule.id, lease_a.credential_code, "S08 甲班首报", "R-A-F")
    _check(a_first.report.status == ReportStatus.IN_FLIGHT, "甲班首报在途，确认尚未返回")
    a_sent_time = a_first.report.sent_at
    clock.tick(12)  # 租约到期
    hub.sweep_all_expirations()
    lease_b = hub.claim_lease(schedule.id, TEAM_B, ttl=10)

    # 乙班先申请船位
    berth = hub.apply_berth(schedule.id, lease_b.credential_code)
    _check(berth.status == BerthStatus.CONDITIONAL, "回查前船位=可先准备")

    # 船位不替代凭据：乙班仍凭新租约凭据试办报告，被挂起而非直接受理
    b_report = hub.submit_report(schedule.id, lease_b.credential_code, "S08 乙班试办", "R-B-F")
    _check(b_report.report.status == ReportStatus.PENDING_GATE, "乙班试办报告挂起待回查")
    _check(b_report.report.credential_code == lease_b.credential_code, "乙班报告绑定乙班凭据")
    return hub, schedule, lease_a, lease_b, (a_first.report, b_report.report, berth, a_sent_time)


def scenario_a_accepted() -> list[str]:
    """甲班在途确认最终受理：完成归甲班，乙班阻断、船位收回。"""
    log: list[str] = []
    hub, schedule, lease_a, lease_b, ctx = _build_preface()
    a_first, b_report, berth, a_sent_time = ctx
    log.append(f"[甲班已受理] t={hub.clock.now} 甲班在途确认回查=受理")

    hub.resolve_confirmation(schedule.id, a_first.id, accepted=True)
    a_now = next(r for r in hub.reports if r.id == a_first.id)
    b_now = next(r for r in hub.reports if r.id == b_report.id)
    _check(a_now.status == ReportStatus.ACCEPTED, "甲班报告受理")
    _check(b_now.status == ReportStatus.BLOCKED, "乙班试办报告被阻断")
    _check(len(hub.receipts_of(schedule.id)) == 1, "只有一份完成回执（甲班）")
    done = hub.get_schedule(schedule.id)
    _check(done.status == ScheduleStatus.DONE and done.completed_crew == TEAM_A, "排期归甲班办结")
    berth_now = next(b for b in hub.berths if b.id == berth.id)
    _check(berth_now.status == BerthStatus.REVOKED, "乙班先准备资格收回")
    view = handover_view(hub, schedule.id)
    _check(view.mode == S08Mode.DONE_A.value, "视图=甲班办结")
    log.append(f"  甲班={a_now.status}（{a_now.receipt_code}），乙班={b_now.status}，"
               f"船位={berth_now.status}，视图={view.mode}")

    # 乙班重复试办仍阻断，不产生第二份完成
    again = hub.submit_report(schedule.id, lease_b.credential_code, "S08 乙班再办", "R-B-F2")
    _check(again.report.status == ReportStatus.BLOCKED, "乙班再办仍阻断")
    _check(len(hub.receipts_of(schedule.id)) == 1, "回执仍只有一份")
    hub.assert_invariants()
    return log


def scenario_a_rejected() -> list[str]:
    """甲班在途确认未受理：材料迟到留痕，乙班接续受理，船位转可使用。"""
    log: list[str] = []
    hub, schedule, lease_a, lease_b, ctx = _build_preface()
    a_first, b_report, berth, a_sent_time = ctx
    log.append(f"[甲班未受理] t={hub.clock.now} 甲班在途确认回查=未受理")

    hub.resolve_confirmation(schedule.id, a_first.id, accepted=False)
    a_now = next(r for r in hub.reports if r.id == a_first.id)
    b_now = next(r for r in hub.reports if r.id == b_report.id)
    _check(a_now.status == ReportStatus.LATE, "甲班首报转迟到材料")
    _check(a_now.original_crew == TEAM_A, "迟到材料保留甲班归属")
    _check(a_now.original_round == lease_a.round_no, "迟到材料保留原轮次")
    _check(a_now.original_sent_at == a_sent_time, "迟到材料保留甲班原报送时间")
    _check(b_now.status == ReportStatus.ACCEPTED, "乙班接续报告受理")
    _check(len(hub.receipts_of(schedule.id)) == 1, "只有一份完成回执（乙班）")
    done = hub.get_schedule(schedule.id)
    _check(done.status == ScheduleStatus.DONE and done.completed_crew == TEAM_B, "排期归乙班办结")
    berth_now = next(b for b in hub.berths if b.id == berth.id)
    _check(berth_now.status == BerthStatus.USABLE, "乙班船位转可使用")
    view = handover_view(hub, schedule.id)
    _check(view.mode == S08Mode.DONE_B.value, "视图=乙班办结")
    log.append(f"  甲班={a_now.status}（原时间 t={a_now.original_sent_at}，归属={a_now.original_crew}），"
               f"乙班={b_now.status}（{b_now.receipt_code}），船位={berth_now.status}，视图={view.mode}")

    # 已受理的乙班报告重复提交：同一份回执
    dup = hub.submit_report(schedule.id, lease_b.credential_code, "S08 乙班试办", "R-B-F")
    _check(dup.report.id == b_report.id and dup.receipt.code == b_now.receipt_code,
           "重复提交沿用同一完成回执")
    _check(len(hub.receipts_of(schedule.id)) == 1, "回执不增加")
    hub.assert_invariants()
    return log
