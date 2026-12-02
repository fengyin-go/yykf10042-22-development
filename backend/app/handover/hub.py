"""租约交接领域服务：全部业务规则的唯一落点。

不变量（每个写操作后都应成立）：

1. 同一巡检排期同时只允许一个「有效」租约；
2. 同一排期刷新后只有一份有效完成结果（一个完成回执）；
3. 巡检报告必须凭排期租约交接凭据受理完成确认；
4. 晚到材料保留原人和原轮次，不能充当新班组的报告；
5. 办结结果同步到排期待办。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.handover.enums import BerthStatus, GateType, LeaseStatus, ReportStatus, ScheduleStatus
from app.handover.errors import HandoverError
from app.handover.model import (
    BerthApplication,
    Clock,
    CompletionReceipt,
    InspectionReport,
    LateMaterial,
    OnsiteRecord,
    Schedule,
    ScheduleLease,
)


@dataclass
class SubmitResult:
    """报送/确认的结果，复演脚本直接据此断言。"""

    report: InspectionReport
    receipt: Optional[CompletionReceipt]
    message: str


class HandoverHub:
    def __init__(self, clock: Optional[Clock] = None) -> None:
        self.clock = clock or Clock()
        self.schedules: dict[int, Schedule] = {}
        self.leases: list[ScheduleLease] = []
        self.reports: list[InspectionReport] = []
        self.receipts: list[CompletionReceipt] = []
        self.late_materials: list[LateMaterial] = []
        self.onsite_records: list[OnsiteRecord] = []
        self.berths: list[BerthApplication] = []
        self._id = {"schedule": 0, "lease": 0, "report": 0, "onsite": 0, "berth": 0}

    # ------------------------------------------------------------------ 排期
    def register_schedule(self, plan_date: str, route_code: str, crew: str) -> Schedule:
        """登记巡检排期（日期、路线、班组），交接能力通过租约追加。"""
        self._id["schedule"] += 1
        schedule = Schedule(
            id=self._id["schedule"], plan_date=plan_date,
            route_code=route_code, crew=crew,
        )
        self.schedules[schedule.id] = schedule
        return schedule

    def get_schedule(self, schedule_id: int) -> Schedule:
        schedule = self.schedules.get(schedule_id)
        if schedule is None:
            raise HandoverError(f"巡检排期 {schedule_id} 不存在")
        return schedule

    # ------------------------------------------------------------------ 租约
    def _sweep_expired(self, schedule_id: int) -> None:
        """到期租约落为「已到期」，腾出有效租约名额。"""
        moment = self.clock.now
        for lease in self.leases:
            if (lease.schedule_id == schedule_id and lease.status == LeaseStatus.ACTIVE
                    and moment >= lease.expires_at):
                lease.status = LeaseStatus.EXPIRED

    def sweep_all_expirations(self) -> list[ScheduleLease]:
        """推进时间后统一清扫：把所有到期未处理的有效租约落为已到期。"""
        swept: list[ScheduleLease] = []
        for schedule_id in self.schedules:
            before = {lease.id: lease.status for lease in self.leases}
            self._sweep_expired(schedule_id)
            swept.extend(
                lease for lease in self.leases
                if before.get(lease.id) == LeaseStatus.ACTIVE and lease.status == LeaseStatus.EXPIRED
            )
        return swept

    def active_lease(self, schedule_id: int) -> Optional[ScheduleLease]:
        self._sweep_expired(schedule_id)
        return next(
            (lease for lease in self.leases
             if lease.schedule_id == schedule_id and lease.status == LeaseStatus.ACTIVE),
            None,
        )

    def claim_lease(self, schedule_id: int, crew: str, ttl: int) -> ScheduleLease:
        """领取可到期租约，返回带交接凭据的租约。同一排期同时只允许一个有效租约。"""
        if ttl <= 0:
            raise HandoverError("租约时长必须为正")
        schedule = self.get_schedule(schedule_id)
        active = self.active_lease(schedule_id)
        if active is not None:
            raise HandoverError(
                f"排期 {schedule.route_code} 已存在有效租约（{active.crew} 第{active.round_no}轮，"
                f"凭据 {active.credential_code}），同一排期不能重复领取"
            )
        round_no = 1 + max(
            (lease.round_no for lease in self.leases if lease.schedule_id == schedule_id),
            default=0,
        )
        self._id["lease"] += 1
        lease = ScheduleLease(
            id=self._id["lease"], schedule_id=schedule_id, round_no=round_no, crew=crew,
            claimed_at=self.clock.now, expires_at=self.clock.now + ttl,
        )
        lease.credential_code = f"HND-{schedule.route_code}-R{round_no:02d}-L{lease.id:03d}"
        self.leases.append(lease)
        return lease

    def _lease_by_credential(self, credential_code: str) -> Optional[ScheduleLease]:
        return next(
            (lease for lease in self.leases if lease.credential_code == credential_code),
            None,
        )

    # ------------------------------------------------------------------ 报告
    def _find_report_code(self, schedule_id: int, report_code: str) -> Optional[InspectionReport]:
        return next(
            (report for report in self.reports
             if report.schedule_id == schedule_id and report.report_code == report_code),
            None,
        )

    def _valid_completion(self, schedule_id: int) -> Optional[InspectionReport]:
        """该排期当前唯一的有效完成报告。

        只有「已受理」是落定的有效完成；「现场已签收」在回港归档前只是临时归属，
        不能提前阻断乙班接续（乙班报送走待回查闸门）。
        """
        return next(
            (report for report in self.reports
             if report.schedule_id == schedule_id and report.status == ReportStatus.ACCEPTED),
            None,
        )

    def _prior_in_flight(self, schedule_id: int, round_no: int) -> list[InspectionReport]:
        """更早轮次仍在途、尚未回查的报告。"""
        return [
            report for report in self.reports
            if report.schedule_id == schedule_id and report.round_no < round_no
            and report.status == ReportStatus.IN_FLIGHT
        ]

    def _unarchived_onsite(self, schedule_id: int) -> Optional[OnsiteRecord]:
        return next(
            (record for record in self.onsite_records
             if record.schedule_id == schedule_id and not record.archived),
            None,
        )

    def _issue_receipt(self, report: InspectionReport) -> CompletionReceipt:
        receipt = CompletionReceipt(
            code=f"RCPT-{report.id:04d}", report_id=report.id,
            schedule_id=report.schedule_id, round_no=report.round_no,
            crew=report.crew, issued_at=self.clock.now,
        )
        self.receipts.append(receipt)
        report.receipt_code = receipt.code
        return receipt

    def _mark_schedule_done(self, report: InspectionReport) -> None:
        schedule = self.get_schedule(report.schedule_id)
        schedule.status = ScheduleStatus.DONE
        schedule.completed_round = report.round_no
        schedule.completed_crew = report.crew
        schedule.completed_report_id = report.id

    def submit_report(
        self,
        schedule_id: int,
        credential_code: str,
        result: str,
        report_code: str,
        *,
        sent_at: Optional[int] = None,
    ) -> SubmitResult:
        """巡检报告凭租约交接凭据报送，进入「在途/待回查/迟到/阻断」。

        - 凭据必须属于本排期且在有效期内，否则按旧轮迟到材料留痕；
        - 已受理报告重复提交只返回同一份完成回执；
        - 已有有效完成时，新报送被阻断，不产生第二份完成；
        - 甲班确认在途/现场签收未归档时，乙班报告挂「待回查」；
        - 无闸门时报告进入在途，完成确认由 confirm_completion 受理。
        """
        schedule = self.get_schedule(schedule_id)
        moment = sent_at if sent_at is not None else self.clock.now
        lease = self._lease_by_credential(credential_code)

        # 1) 同一报告重复提交：已受理的只保留同一完成回执
        existing = self._find_report_code(schedule_id, report_code)
        if existing is not None:
            if existing.status in (ReportStatus.ACCEPTED, ReportStatus.ARCHIVED_SIGNOFF):
                receipt = next((r for r in self.receipts if r.report_id == existing.id), None)
                return SubmitResult(existing, receipt, "重复提交：沿用同一完成回执，不新增完成结果")
            if existing.status == ReportStatus.BLOCKED:
                return SubmitResult(existing, None, "重复提交：该材料此前已被阻断，状态不变")
            if existing.status == ReportStatus.LATE:
                return SubmitResult(existing, None, "重复提交：迟到材料维持原人原轮次留痕")
            if existing.status == ReportStatus.IN_FLIGHT:
                return SubmitResult(existing, None, "重复提交：报告仍在途，等待完成确认回查")
            if existing.status == ReportStatus.PENDING_GATE:
                return SubmitResult(existing, None, "重复提交：报告仍挂起，等待闸门解除")

        # 2) 凭据核验：不属于本排期
        if lease is None or lease.schedule_id != schedule_id:
            return self._register_late(schedule_id, credential_code, result, report_code, moment,
                                       reason="交接凭据不存在或不属于本排期")
        # 3) 旧轮/过期凭据：晚到材料保留原人和原轮次
        if not lease.is_active_at(moment):
            return self._register_late(
                schedule_id, credential_code, result, report_code, moment,
                reason=f"{lease.crew}第{lease.round_no}轮租约已到期，材料按迟到留痕",
                lease=lease,
            )

        # 凭据有效 —— 先看排期是否已有有效完成
        completed = self._valid_completion(schedule_id)
        if completed is not None:
            report = self._new_report(schedule_id, lease, result, report_code, moment,
                                      ReportStatus.BLOCKED)
            return SubmitResult(
                report, None,
                f"排期 {schedule.route_code} 已有 {completed.crew} 的有效完成，"
                "重复/接续报送阻断，不再产生第二份完成",
            )

        # 4) 现场签收清单尚未回港归档：乙班接续报告先挂起
        if self._unarchived_onsite(schedule_id) is not None:
            report = self._new_report(schedule_id, lease, result, report_code, moment,
                                      ReportStatus.PENDING_GATE, gate=GateType.ONSITE_ARCHIVE)
            return SubmitResult(report, None, "现场签收清单尚未归档，接续报告挂起待回港核实")

        # 5) 原轮确认仍在途：乙班可先报送，挂起待回查（船位可先准备）
        if self._prior_in_flight(schedule_id, lease.round_no):
            report = self._new_report(schedule_id, lease, result, report_code, moment,
                                      ReportStatus.PENDING_GATE, gate=GateType.PRIOR_CONFIRMATION)
            return SubmitResult(report, None, "甲班确认仍在途，接续报告挂起，待结果回查后落定")

        # 6) 无闸门：报告进入在途，完成确认另行受理
        report = self._new_report(schedule_id, lease, result, report_code, moment,
                                  ReportStatus.IN_FLIGHT)
        return SubmitResult(report, None, "凭据有效，报告已报送并进入在途，等待完成确认")

    def confirm_completion(
        self,
        schedule_id: int,
        credential_code: str,
        report_id: int,
    ) -> SubmitResult:
        """凭有效租约交接凭据受理完成确认，发出唯一完成回执并同步排期待办。

        - 在途报告 + 同轮有效凭据：受理出回执；
        - 挂起报告：闸门未解除不能确认；
        - 已有有效完成：阻断，不产生第二份回执；
        - 失效/旧轮凭据：不能替在途报告做确认。
        """
        report = self._require_report(schedule_id, report_id)
        lease = self._lease_by_credential(credential_code)
        if lease is None or lease.schedule_id != schedule_id:
            raise HandoverError("交接凭据无效，不能受理完成确认")
        if not lease.is_active_at(self.clock.now) or lease.round_no != report.round_no:
            raise HandoverError("租约已到期或不属于该报告轮次，完成确认不能凭旧凭据受理")

        if report.status == ReportStatus.ACCEPTED:
            receipt = next(r for r in self.receipts if r.report_id == report.id)
            return SubmitResult(report, receipt, "重复确认：沿用同一完成回执")
        completed = self._valid_completion(schedule_id)
        if completed is not None:
            report.status = ReportStatus.BLOCKED
            return SubmitResult(report, None,
                                f"已有 {completed.crew} 的有效完成，本次确认阻断")
        if report.status == ReportStatus.PENDING_GATE:
            gate = report.gate.value if report.gate else "闸门"
            raise HandoverError(f"报告挂起中（{gate}），闸门解除前不能受理完成确认")
        if report.status != ReportStatus.IN_FLIGHT:
            raise HandoverError(f"报告状态 {report.status}，不在完成确认受理范围")

        report.status = ReportStatus.ACCEPTED
        receipt = self._issue_receipt(report)
        self._mark_schedule_done(report)
        self._reevaluate_pending(schedule_id)
        self._recalc_berths(schedule_id)
        return SubmitResult(report, receipt, f"完成确认已受理，回执 {receipt.code}")

    def _new_report(
        self, schedule_id: int, lease: ScheduleLease, result: str, report_code: str,
        moment: int, status: ReportStatus, *, gate: Optional[GateType] = None,
    ) -> InspectionReport:
        self._id["report"] += 1
        report = InspectionReport(
            id=self._id["report"], schedule_id=schedule_id, round_no=lease.round_no,
            crew=lease.crew, credential_code=lease.credential_code, result=result,
            sent_at=moment, status=status, gate=gate, report_code=report_code,
        )
        self.reports.append(report)
        return report

    def _register_late(
        self, schedule_id: int, credential_code: str, result: str, report_code: str,
        moment: int, *, reason: str, lease: Optional[ScheduleLease] = None,
    ) -> SubmitResult:
        self._id["report"] += 1
        original_crew = lease.crew if lease else f"未知班组({credential_code})"
        original_round = lease.round_no if lease else None
        report = InspectionReport(
            id=self._id["report"], schedule_id=schedule_id,
            round_no=original_round or 0, crew=original_crew,
            credential_code=credential_code, result=result, sent_at=moment,
            status=ReportStatus.LATE, original_crew=original_crew,
            original_round=original_round, original_sent_at=moment, report_code=report_code,
        )
        self.reports.append(report)
        self.late_materials.append(LateMaterial(
            report_id=report.id, schedule_id=schedule_id, crew=original_crew,
            round_no=original_round or 0, original_sent_at=moment,
            received_at=self.clock.now, note=reason,
        ))
        self._reevaluate_pending(schedule_id)
        return SubmitResult(report, None, f"按迟到材料登记（{reason}），不能充当新班组报告")

    # -------------------------------------------------- 甲班在途确认的结果回查
    def resolve_confirmation(
        self, schedule_id: int, report_id: int, *, accepted: bool,
    ) -> InspectionReport:
        """甲班在途确认回查：受理则补回执并办结，否则转为迟到材料。

        回查发生在租约到期之后也没关系：受理与否取决于该确认在途中对应的事实，
        但一旦甲班未受理，乙班接续即可落定；已受理则乙班挂起报告被阻断。
        """
        report = self._require_report(schedule_id, report_id)
        if report.status != ReportStatus.IN_FLIGHT:
            raise HandoverError(f"报告 {report_id} 当前状态 {report.status}，不在在途回查范围")
        if accepted:
            report.status = ReportStatus.ACCEPTED
            self._issue_receipt(report)
            self._mark_schedule_done(report)
        else:
            report.status = ReportStatus.LATE
            report.original_crew = report.crew
            report.original_round = report.round_no
            report.original_sent_at = report.sent_at
            self.late_materials.append(LateMaterial(
                report_id=report.id, schedule_id=schedule_id, crew=report.crew,
                round_no=report.round_no, original_sent_at=report.sent_at,
                received_at=self.clock.now, note="在途确认回查未受理，按迟到材料留痕",
            ))
        self._reevaluate_pending(schedule_id)
        self._recalc_berths(schedule_id)
        return report

    def _require_report(self, schedule_id: int, report_id: int) -> InspectionReport:
        report = next(
            (r for r in self.reports if r.id == report_id and r.schedule_id == schedule_id),
            None,
        )
        if report is None:
            raise HandoverError(f"排期 {schedule_id} 下没有报告 {report_id}")
        return report

    # ------------------------------------------------------------- 现场验收点
    def onsite_signoff(
        self, schedule_id: int, credential_code: str, report_id: int, point_name: str,
    ) -> OnsiteRecord:
        """现场验收点签收。仅在租约有效窗口内的签收才有效，回港前不归档。"""
        schedule = self.get_schedule(schedule_id)
        report = self._require_report(schedule_id, report_id)
        lease = self._lease_by_credential(credential_code)
        if lease is None or lease.schedule_id != schedule_id:
            raise HandoverError("交接凭据无效，现场点不能签收")
        valid = lease.is_active_at(self.clock.now) and lease.round_no == report.round_no
        record = OnsiteRecord(
            id=len(self.onsite_records) + 1, point_name=point_name, schedule_id=schedule_id,
            report_id=report_id, route_code=schedule.route_code, crew=report.crew,
            round_no=report.round_no, signed_at=self.clock.now, lease_was_active=valid,
        )
        self.onsite_records.append(record)
        if valid:
            report.status = ReportStatus.ARCHIVED_SIGNOFF
            report.onsite_signed = True
            report.onsite_point = point_name
            report.onsite_signed_at = self.clock.now
        return record

    def archive_onsite_list(self, point_name: str, archive_list_id: str,
                            listed_report_ids: list[int]) -> dict[str, object]:
        """回港归档现场签收清单，用清单内容复演（含/不含 S08 各一份）。"""
        moment = self.clock.now
        touched: set[int] = set()
        matched: list[OnsiteRecord] = []
        for record in self.onsite_records:
            if record.point_name != point_name or record.archived:
                continue
            record.archived = True
            record.archive_list_id = archive_list_id
            touched.add(record.schedule_id)
            in_list = record.report_id in listed_report_ids
            if in_list and record.lease_was_active:
                matched.append(record)

        # 清单中且有效租约内签收：仍归原班组，补回执并办结
        for record in matched:
            report = self._require_report(record.schedule_id, record.report_id)
            report.archive_list_id = archive_list_id
            if report.status != ReportStatus.ACCEPTED:
                report.status = ReportStatus.ACCEPTED
                self._issue_receipt(report)
            self._mark_schedule_done(report)

        # 清单里没有、或签收时租约已失效：现场签收不成立，材料转迟到
        for record in self.onsite_records:
            if record.point_name != point_name or record.archive_list_id != archive_list_id:
                continue
            if record in matched:
                continue
            report = self._require_report(record.schedule_id, record.report_id)
            report.archive_list_id = archive_list_id
            if report.status == ReportStatus.ARCHIVED_SIGNOFF:
                report.status = ReportStatus.LATE
                report.original_crew = report.crew
                report.original_round = report.round_no
                report.original_sent_at = report.onsite_signed_at or report.sent_at
                self.late_materials.append(LateMaterial(
                    report_id=report.id, schedule_id=report.schedule_id, crew=report.crew,
                    round_no=report.round_no,
                    original_sent_at=report.original_sent_at or report.sent_at,
                    received_at=moment, note="现场签收未进归档清单或租约已失效，按迟到留痕",
                ))
            touched.add(record.schedule_id)

        for schedule_id in touched:
            self._reevaluate_pending(schedule_id)
            self._recalc_berths(schedule_id)
        return {
            "archive_list_id": archive_list_id,
            "point_name": point_name,
            "archived_schedules": sorted(touched),
            "matched_report_ids": [record.report_id for record in matched],
        }

    # ------------------------------------------------------------- 挂起报告回评
    def _reevaluate_pending(self, schedule_id: int) -> None:
        """事实落定后重评乙班的待回查报告，并同步排期/船位。"""
        completed = self._valid_completion(schedule_id)
        for report in self.reports:
            if (report.schedule_id != schedule_id
                    or report.status != ReportStatus.PENDING_GATE):
                continue
            if completed is not None:
                report.status = ReportStatus.BLOCKED
                report.gate = None
                continue
            # 闸门是否仍存在
            onsite_pending = self._unarchived_onsite(schedule_id) is not None
            prior_pending = bool(self._prior_in_flight(schedule_id, report.round_no))
            if onsite_pending:
                report.gate = GateType.ONSITE_ARCHIVE
            elif prior_pending:
                report.gate = GateType.PRIOR_CONFIRMATION
            else:
                # 闸门解除且无有效完成：乙班接续成立
                report.status = ReportStatus.ACCEPTED
                report.gate = None
                self._issue_receipt(report)
                self._mark_schedule_done(report)
        self._recalc_berths(schedule_id)

    # ------------------------------------------------------------------ 船位
    def apply_berth(self, schedule_id: int, credential_code: str) -> BerthApplication:
        """向码头申请船位。须持有有效租约且排期未办结；接续轮先给「可先准备」资格。"""
        schedule = self.get_schedule(schedule_id)
        if schedule.is_done:
            raise HandoverError("排期已办结，不能再申请船位")
        lease = self._lease_by_credential(credential_code)
        if lease is None or lease.schedule_id != schedule_id:
            raise HandoverError("交接凭据无效，不能申请船位")
        if not lease.is_active_at(self.clock.now):
            raise HandoverError("租约已到期，不能凭失效凭据申请船位")
        existing = next(
            (b for b in self.berths
             if b.schedule_id == schedule_id and b.crew == lease.crew
             and b.status in (BerthStatus.CONDITIONAL, BerthStatus.USABLE)),
            None,
        )
        if existing is not None:
            return existing
        self._id["berth"] += 1
        berth = BerthApplication(
            id=self._id["berth"], schedule_id=schedule_id, crew=lease.crew,
            round_no=lease.round_no, applied_at=self.clock.now,
            note="接续班组先申请，资格随结果回查落定",
        )
        self.berths.append(berth)
        self._recalc_berths(schedule_id)
        return berth

    def _recalc_berths(self, schedule_id: int) -> None:
        """完成事实落定后重算船位：有效完成者可使用，其余接续资格收回。"""
        completed = self._valid_completion(schedule_id)
        for berth in self.berths:
            if berth.schedule_id != schedule_id or berth.status == BerthStatus.NOT_APPLIED:
                continue
            if completed is not None and berth.crew == completed.crew:
                berth.status = BerthStatus.USABLE
                berth.decided_at = self.clock.now
                berth.note = "结果回查确认由该班组办结，船位转为可使用"
            elif completed is not None:
                berth.status = BerthStatus.REVOKED
                berth.decided_at = self.clock.now
                berth.note = "有效完成归属其他班组，先准备资格收回"
            else:
                berth.status = BerthStatus.CONDITIONAL

    # ------------------------------------------------------------------ 查询
    def receipts_of(self, schedule_id: int) -> list[CompletionReceipt]:
        return [r for r in self.receipts if r.schedule_id == schedule_id]

    def assert_invariants(self) -> None:
        """供复演脚本每一步调用：违反核心不变量立即失败。"""
        for schedule_id in self.schedules:
            active = [lease for lease in self.leases
                      if lease.schedule_id == schedule_id
                      and lease.is_active_at(self.clock.now)]
            assert len(active) <= 1, f"排期 {schedule_id} 同时存在多个有效租约"
            completions = [
                report for report in self.reports
                if report.schedule_id == schedule_id
                and report.status in (ReportStatus.ACCEPTED, ReportStatus.ARCHIVED_SIGNOFF)
            ]
            assert len(completions) <= 1, f"排期 {schedule_id} 出现多份有效完成/现场签收"
            done = [r for r in self.receipts if r.schedule_id == schedule_id]
            assert len(done) <= 1, f"排期 {schedule_id} 出现多个完成回执"
