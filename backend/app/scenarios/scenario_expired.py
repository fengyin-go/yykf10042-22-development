"""复演剧本一：S08 甲班断线、租约到期，乙班接续；甲班原报告迟到并尝试确认。

覆盖规则：
- 同一排期同时只允许一个有效租约；
- 甲班断线后租约到期，乙班对同一排期办理新一轮接续；
- 甲班原报告迟到：保留原人/原轮次，不能充当乙班报告；
- 已经受理的报告重复提交只保留同一完成回执；
- 报告凭租约交接凭据受理，办结结果同步到排期待办；
- 甲班确认在途且租约到期时，乙班可先向码头申请船位；
- 再次进入 S08 能看清「可先准备」还是「须等结果回查后再领」。
"""
from __future__ import annotations

from app.handover import (
    BerthStatus,
    Clock,
    GateType,
    HandoverError,
    HandoverHub,
    LeaseStatus,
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


def scenario_expired_then_handover() -> list[str]:
    log: list[str] = []
    clock = Clock(start=100)
    hub = HandoverHub(clock)

    s = hub.register_schedule("2026-12-02", "S08", TEAM_A)
    log.append(f"t={clock.now} 登记排期 S08（{s.plan_date} / 路线 {s.route_code} / 班组 {s.crew}）")

    # 甲班领取首轮可到期租约
    lease_a = hub.claim_lease(s.id, TEAM_A, ttl=10)
    log.append(f"t={clock.now} 甲班领取租约 {lease_a.credential_code}，第{lease_a.round_no}轮，"
               f"到期时刻 {lease_a.expires_at}")
    hub.assert_invariants()
    view = handover_view(hub, s.id)
    _check(view.mode == S08Mode.WAIT_LEASE.value, "租约有效期间应提示等甲班")
    log.append(f"  进入S08：{view.mode} —— {view.mode_advice}")

    # 乙班在甲班有效租约内重复领取，必须被拒绝（同一排期只允许一个有效租约）
    try:
        hub.claim_lease(s.id, TEAM_B, ttl=10)
        raise AssertionError("有效租约存在时不应允许乙班再领")
    except HandoverError as exc:
        log.append(f"t={clock.now} 乙班尝试重复领取被拒：{exc}")
    _check(hub.active_lease(s.id).credential_code == lease_a.credential_code, "有效租约仍属甲班")

    # 甲班断线：首份确认尚未返回（报告报送后处于在途）
    r_a = hub.submit_report(s.id, lease_a.credential_code, "S08 巡检数据-甲班首报", "R-A-1")
    _check(r_a.report.status == ReportStatus.IN_FLIGHT, "甲班首报应处于在途")
    log.append(f"t={clock.now} 甲班报送报告#{r_a.report.id}，状态={r_a.report.status}（断线，首份确认未返回）")

    # 时间越过租约到期点
    clock.tick(12)
    hub.sweep_all_expirations()
    log.append(f"t={clock.now} 甲班租约到期（expires_at={lease_a.expires_at}）")
    _check(lease_a.status == LeaseStatus.EXPIRED, "租约应已自动到期")
    _check(hub.active_lease(s.id) is None, "到期后无有效租约")
    view = handover_view(hub, s.id)
    _check(view.mode == S08Mode.CAN_PREPARE.value, "在途确认+租约到期应是可先准备")
    log.append(f"  进入S08：{view.mode} —— {view.mode_advice}")

    # 乙班接续：领取新一轮租约
    lease_b = hub.claim_lease(s.id, TEAM_B, ttl=10)
    log.append(f"t={clock.now} 乙班接续领取 {lease_b.credential_code}，第{lease_b.round_no}轮")
    _check(lease_b.round_no == lease_a.round_no + 1, "乙班应是新一轮（轮次+1）")
    hub.assert_invariants()
    _check(hub.active_lease(s.id).credential_code == lease_b.credential_code, "有效租约转乙班")

    # 甲班确认仍在途：乙班先申请船位（可先准备），并试办一笔报告（挂起待回查）
    berth = hub.apply_berth(s.id, lease_b.credential_code)
    log.append(f"t={clock.now} 乙班申请船位：{berth.status}")
    _check(berth.status == BerthStatus.CONDITIONAL, "回查前船位只能是可先准备")
    view = handover_view(hub, s.id)
    _check(view.berth_status == BerthStatus.CONDITIONAL.value, "视图船位状态一致")

    r_b = hub.submit_report(s.id, lease_b.credential_code, "S08 巡检数据-乙班接续", "R-B-1")
    _check(r_b.report.status == ReportStatus.PENDING_GATE, "在途未回查时乙班报告应挂起")
    _check(r_b.report.gate == GateType.PRIOR_CONFIRMATION, "闸门应为等待原轮确认回查")
    log.append(f"t={clock.now} 乙班试办报告#{r_b.report.id}：{r_b.report.status}（{r_b.report.gate.value}）")
    view = handover_view(hub, s.id)
    _check(view.mode == S08Mode.MUST_WAIT.value, "乙班已接续后应提示须等回查")
    log.append(f"  进入S08：{view.mode} —— {view.mode_advice}")

    # 甲班原报告迟到并尝试用旧凭据确认 -> 迟到材料，保留原人原轮次
    late = hub.submit_report(s.id, lease_a.credential_code, "S08 巡检数据-甲班迟到确认", "R-A-2")
    _check(late.report.status == ReportStatus.LATE, "旧凭据报送应登记为迟到材料")
    _check(late.report.original_crew == TEAM_A, "迟到材料保留原人=甲班")
    _check(late.report.original_round == lease_a.round_no, "迟到材料保留原轮次")
    log.append(f"t={clock.now} 甲班迟到材料#{late.report.id}：{late.report.status}，"
               f"原人={late.report.original_crew} 原轮次={late.report.original_round}")
    _check(hub.get_schedule(s.id).status == ScheduleStatus.OPEN, "迟到材料不能办结排期")

    # 在途的甲班首报回查：未受理 -> 转迟到；乙班挂起报告自动落定
    clock.tick(1)
    resolved = hub.resolve_confirmation(s.id, r_a.report.id, accepted=False)
    _check(resolved.status == ReportStatus.LATE, "未受理的在途确认应转迟到材料")
    log.append(f"t={clock.now} 甲班在途确认回查未受理 -> {resolved.status}")
    refreshed_b = next(r for r in hub.reports if r.id == r_b.report.id)
    _check(refreshed_b.status == ReportStatus.ACCEPTED, "闸门解除后乙班接续报告应受理")
    receipt_b = hub.receipts_of(s.id)
    _check(len(receipt_b) == 1, "刷新后只有一份完成回执")
    schedule = hub.get_schedule(s.id)
    _check(schedule.status == ScheduleStatus.DONE and schedule.completed_crew == TEAM_B,
           "办结结果同步到排期待办，归属乙班")
    berth_now = next(b for b in hub.berths if b.id == berth.id)
    _check(berth_now.status == BerthStatus.USABLE, "乙班办结后船位转为可使用")
    log.append(f"t={clock.now} 乙班报告受理，回执 {receipt_b[0].code}；排期已办结；船位={berth_now.status}")

    # 已受理报告重复提交：只保留同一完成回执
    dup = hub.submit_report(s.id, lease_b.credential_code, "S08 巡检数据-乙班接续", "R-B-1")
    _check(dup.report.id == r_b.report.id, "重复提交不应新增报告")
    _check(len(hub.receipts_of(s.id)) == 1, "重复提交不产生第二份回执")
    log.append(f"t={clock.now} 乙班重复提交：{dup.message}")

    # 此时甲班再拿旧凭据尝试任何确认，仍是迟到材料，不能翻盘
    again = hub.submit_report(s.id, lease_a.credential_code, "甲班再次迟到", "R-A-3")
    _check(again.report.status == ReportStatus.LATE, "甲班旧轮材料永远是迟到材料")
    view = handover_view(hub, s.id)
    _check(view.mode == S08Mode.DONE_B.value, "最终视图应显示乙班办结")
    log.append(f"  进入S08：{view.mode}；有效完成数=1，回执数={len(hub.receipts_of(s.id))}")
    hub.assert_invariants()
    return log


if __name__ == "__main__":  # pragma: no cover
    for line in scenario_expired_then_handover():
        print(line)
