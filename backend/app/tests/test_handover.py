"""租约交接领域的细粒度回归测试（零依赖，标准库 unittest）。

运行：
    cd backend && .venv/bin/python -m unittest app.tests.test_handover -v
剧本级复演见 app.scenarios.run。
"""
from __future__ import annotations

import unittest

from app.handover import (
    BerthStatus,
    Clock,
    GateType,
    HandoverError,
    HandoverHub,
    LeaseStatus,
    ReportStatus,
)
from app.handover.view import handover_view

TEAM_A = "甲班"
TEAM_B = "乙班"


class LeaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = Clock()
        self.hub = HandoverHub(self.clock)
        self.schedule = self.hub.register_schedule("2026-12-02", "S08", TEAM_A)

    def test_only_one_active_lease_per_schedule(self) -> None:
        lease = self.hub.claim_lease(self.schedule.id, TEAM_A, ttl=5)
        with self.assertRaises(HandoverError):
            self.hub.claim_lease(self.schedule.id, TEAM_B, ttl=5)
        self.clock.tick(6)
        self.hub.sweep_all_expirations()
        self.assertEqual(lease.status, LeaseStatus.EXPIRED)
        # 到期后可接续，轮次递增，凭据不同
        second = self.hub.claim_lease(self.schedule.id, TEAM_B, ttl=5)
        self.assertEqual(second.round_no, 2)
        self.assertNotEqual(second.credential_code, lease.credential_code)
        self.assertEqual(self.hub.active_lease(self.schedule.id).id, second.id)
        self.hub.assert_invariants()

    def test_credential_must_belong_to_schedule(self) -> None:
        other = self.hub.register_schedule("2026-12-03", "S09", TEAM_A)
        lease_other = self.hub.claim_lease(other.id, TEAM_A, ttl=5)
        result = self.hub.submit_report(
            self.schedule.id, lease_other.credential_code, "串排期材料", "X1")
        self.assertEqual(result.report.status, ReportStatus.LATE)

    def test_expired_credential_becomes_late_material(self) -> None:
        lease = self.hub.claim_lease(self.schedule.id, TEAM_A, ttl=5)
        self.clock.tick(6)
        self.hub.sweep_all_expirations()
        result = self.hub.submit_report(
            self.schedule.id, lease.credential_code, "过期凭据材料", "X2")
        self.assertEqual(result.report.status, ReportStatus.LATE)
        self.assertEqual(result.report.original_crew, TEAM_A)
        self.assertEqual(result.report.original_round, 1)
        self.assertEqual(len(self.hub.late_materials), 1)


class ReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = Clock()
        self.hub = HandoverHub(self.clock)
        self.schedule = self.hub.register_schedule("2026-12-02", "S08", TEAM_A)
        self.lease_a = self.hub.claim_lease(self.schedule.id, TEAM_A, ttl=5)

    def test_two_phase_submit_then_confirm_single_receipt(self) -> None:
        sent = self.hub.submit_report(
            self.schedule.id, self.lease_a.credential_code, "首报", "R1")
        self.assertEqual(sent.report.status, ReportStatus.IN_FLIGHT)
        confirmed = self.hub.confirm_completion(
            self.schedule.id, self.lease_a.credential_code, sent.report.id)
        self.assertIsNotNone(confirmed.receipt)
        # 重复确认/重复提交：同一份回执
        again = self.hub.confirm_completion(
            self.schedule.id, self.lease_a.credential_code, sent.report.id)
        self.assertEqual(again.receipt.code, confirmed.receipt.code)
        dup = self.hub.submit_report(
            self.schedule.id, self.lease_a.credential_code, "首报", "R1")
        self.assertEqual(dup.receipt.code, confirmed.receipt.code)
        self.assertEqual(len(self.hub.receipts_of(self.schedule.id)), 1)

    def test_cannot_confirm_with_expired_credential(self) -> None:
        sent = self.hub.submit_report(
            self.schedule.id, self.lease_a.credential_code, "首报", "R2")
        self.clock.tick(6)
        self.hub.sweep_all_expirations()
        with self.assertRaises(HandoverError):
            self.hub.confirm_completion(
                self.schedule.id, self.lease_a.credential_code, sent.report.id)

    def test_pending_gate_blocks_confirmation_until_resolved(self) -> None:
        first = self.hub.submit_report(
            self.schedule.id, self.lease_a.credential_code, "甲班在途", "RA")
        self.clock.tick(6)
        self.hub.sweep_all_expirations()
        lease_b = self.hub.claim_lease(self.schedule.id, TEAM_B, ttl=5)
        second = self.hub.submit_report(
            self.schedule.id, lease_b.credential_code, "乙班接续", "RB")
        self.assertEqual(second.report.status, ReportStatus.PENDING_GATE)
        self.assertEqual(second.report.gate, GateType.PRIOR_CONFIRMATION)
        with self.assertRaises(HandoverError):
            self.hub.confirm_completion(
                self.schedule.id, lease_b.credential_code, second.report.id)
        # 甲班未受理 -> 乙班自动落定
        self.hub.resolve_confirmation(self.schedule.id, first.report.id, accepted=False)
        self.assertEqual(
            self.hub.get_schedule(self.schedule.id).completed_crew, TEAM_B)
        self.assertEqual(len(self.hub.receipts_of(self.schedule.id)), 1)


class BerthAndViewTests(unittest.TestCase):
    def test_berth_conditional_then_usable_or_revoked(self) -> None:
        clock = Clock()
        hub = HandoverHub(clock)
        schedule = hub.register_schedule("2026-12-02", "S08", TEAM_A)
        lease_a = hub.claim_lease(schedule.id, TEAM_A, ttl=5)
        hub.submit_report(schedule.id, lease_a.credential_code, "在途", "RA")
        clock.tick(6)
        hub.sweep_all_expirations()
        lease_b = hub.claim_lease(schedule.id, TEAM_B, ttl=5)
        berth = hub.apply_berth(schedule.id, lease_b.credential_code)
        self.assertEqual(berth.status, BerthStatus.CONDITIONAL)
        hub.submit_report(schedule.id, lease_b.credential_code, "乙班", "RB")

        # 甲班受理 -> 乙班船位收回
        first = next(r for r in hub.reports if r.report_code == "RA")
        hub.resolve_confirmation(schedule.id, first.id, accepted=True)
        self.assertEqual(
            next(b for b in hub.berths if b.id == berth.id).status,
            BerthStatus.REVOKED,
        )
        with self.assertRaises(HandoverError):
            hub.apply_berth(schedule.id, lease_b.credential_code)  # 已办结

    def test_view_modes_along_lifecycle(self) -> None:
        clock = Clock()
        hub = HandoverHub(clock)
        schedule = hub.register_schedule("2026-12-02", "S08", TEAM_A)
        lease_a = hub.claim_lease(schedule.id, TEAM_A, ttl=5)
        self.assertIn("须等甲班", handover_view(hub, schedule.id).mode)
        hub.submit_report(schedule.id, lease_a.credential_code, "在途", "RA")
        clock.tick(6)
        hub.sweep_all_expirations()
        self.assertIn("可先准备", handover_view(hub, schedule.id).mode)
        lease_b = hub.claim_lease(schedule.id, TEAM_B, ttl=5)
        hub.submit_report(schedule.id, lease_b.credential_code, "接续", "RB")
        self.assertIn("须等甲班结果回查", handover_view(hub, schedule.id).mode)
        hub.assert_invariants()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
