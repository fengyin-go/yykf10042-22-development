"""复演剧本二：甲班在租约到期前已交现场验收点签收，清单回港才归档。

覆盖规则：
- 有效租约内现场签收的报告仍归甲班，乙班不能再办出一份有效完成；
- 没有有效现场签收时，原轮过期后由乙班接续；
- 归档前从乙班实际尝试报送（挂起）；
- 归档后用「带 S08」与「不带 S08」两份清单分别复演，
  核对同一乙班接续在两份清单下的不同去向。
"""
from __future__ import annotations

from app.handover import (
    BerthStatus,
    Clock,
    GateType,
    HandoverHub,
    ReportStatus,
    S08Mode,
    ScheduleStatus,
)
from app.handover.view import handover_view

TEAM_A = "甲班"
TEAM_B = "乙班"
POINT = "现场验收点#3"


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _build_preface() -> tuple[HandoverHub, object, object, object, object]:
    """构造共同前置：甲班有效租约内报送并现场签收，随后租约到期、乙班接续。"""
    clock = Clock(start=200)
    hub = HandoverHub(clock)
    schedule = hub.register_schedule("2026-12-02", "S08", TEAM_A)
    lease_a = hub.claim_lease(schedule.id, TEAM_A, ttl=10)
    sent = hub.submit_report(schedule.id, lease_a.credential_code, "S08 甲班现场验收稿", "R-A-S")
    record = hub.onsite_signoff(schedule.id, lease_a.credential_code, sent.report.id, POINT)
    _check(record.lease_was_active is True, "签收发生在有效租约内")
    _check(sent.report.status == ReportStatus.ARCHIVED_SIGNOFF, "现场签收后等待回港归档")
    clock.tick(12)  # 回港前租约已到期
    hub.sweep_all_expirations()
    lease_b = hub.claim_lease(schedule.id, TEAM_B, ttl=10)
    # 乙班此刻提出接续和船位申请：回查前只能先准备
    berth = hub.apply_berth(schedule.id, lease_b.credential_code)
    _check(berth.status == BerthStatus.CONDITIONAL, "归档前乙班船位=可先准备")
    # 归档前乙班实际尝试报送：应被「等现场清单归档」闸门挂起
    b_attempt = hub.submit_report(schedule.id, lease_b.credential_code, "S08 乙班接续稿", "R-B-S")
    _check(b_attempt.report.status == ReportStatus.PENDING_GATE, "归档前乙班报送应挂起")
    _check(b_attempt.report.gate == GateType.ONSITE_ARCHIVE, "闸门应为等待现场清单归档")
    view = handover_view(hub, schedule.id)
    _check(view.mode == S08Mode.SIGN_OFF_PENDING_ARCHIVE.value, "视图应显示等回港归档")
    return hub, schedule, lease_a, lease_b, sent, berth


def scenario_archive_with_s08() -> list[str]:
    """清单带 S08：甲班签收成立，乙班接续被阻断，完成归甲班。"""
    log: list[str] = []
    hub, schedule, lease_a, lease_b, sent, berth = _build_preface()
    log.append(f"[带S08清单] t={hub.clock.now} 回港归档，清单包含报告#{sent.report.id}")

    result = hub.archive_onsite_list(POINT, "LIST-WITH-S08", [sent.report.id])
    log.append(f"  归档结果：命中报告 {result['matched_report_ids']}")

    report_a = next(r for r in hub.reports if r.id == sent.report.id)
    _check(report_a.status == ReportStatus.ACCEPTED, "清单含S08：甲班报告应受理")
    _check(report_a.crew == TEAM_A, "完成仍归甲班")
    report_b = next(r for r in hub.reports if r.report_code == "R-B-S")
    _check(report_b.status == ReportStatus.BLOCKED, "乙班接续不能再办出有效完成")
    schedule = hub.get_schedule(schedule.id)
    _check(schedule.status == ScheduleStatus.DONE and schedule.completed_crew == TEAM_A,
           "排期由甲班办结")
    _check(len(hub.receipts_of(schedule.id)) == 1, "只有一份回执，归甲班")
    berth = next(b for b in hub.berths if b.id == berth.id)
    _check(berth.status == BerthStatus.REVOKED, "甲班办结后乙班先准备资格收回")
    view = handover_view(hub, schedule.id)
    _check(view.mode == S08Mode.DONE_A.value, "视图显示甲班办结")
    log.append(f"  甲班={report_a.status}（回执 {report_a.receipt_code}），乙班={report_b.status}，"
               f"船位={berth.status}，视图={view.mode}")
    hub.assert_invariants()
    return log


def scenario_archive_without_s08() -> list[str]:
    """清单不带 S08：甲班签收不成立转迟到，原轮过期后乙班接续生效。"""
    log: list[str] = []
    hub, schedule, lease_a, lease_b, sent, berth = _build_preface()
    log.append(f"[无S08清单] t={hub.clock.now} 回港归档，清单不含报告#{sent.report.id}")

    result = hub.archive_onsite_list(POINT, "LIST-WITHOUT-S08", [])
    log.append(f"  归档结果：命中报告 {result['matched_report_ids']}（应为空）")
    _check(result["matched_report_ids"] == [], "清单不含S08时没有命中签收")

    report_a = next(r for r in hub.reports if r.id == sent.report.id)
    _check(report_a.status == ReportStatus.LATE, "未进清单的签收不成立，甲班材料转迟到")
    _check(report_a.original_crew == TEAM_A and report_a.original_round == lease_a.round_no,
           "迟到材料保留甲班原人原轮次与原签收时间")
    report_b = next(r for r in hub.reports if r.report_code == "R-B-S")
    _check(report_b.status == ReportStatus.ACCEPTED, "无有效现场签收时乙班接续成立")
    _check(report_b.crew == TEAM_B, "完成归乙班")
    schedule = hub.get_schedule(schedule.id)
    _check(schedule.status == ScheduleStatus.DONE and schedule.completed_crew == TEAM_B,
           "排期由乙班办结")
    _check(len(hub.receipts_of(schedule.id)) == 1, "仍然只有一份回执，归乙班")
    berth = next(b for b in hub.berths if b.id == berth.id)
    _check(berth.status == BerthStatus.USABLE, "乙班接续成立后船位转可使用")
    view = handover_view(hub, schedule.id)
    _check(view.mode == S08Mode.DONE_B.value, "视图显示乙班办结")
    log.append(f"  甲班={report_a.status}（原时间 t={report_a.original_sent_at}），"
               f"乙班={report_b.status}（回执 {report_b.receipt_code}），视图={view.mode}")
    hub.assert_invariants()
    return log
