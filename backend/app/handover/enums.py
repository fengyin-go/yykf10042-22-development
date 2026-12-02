"""租约交接领域使用的状态枚举。

取值直接用中文，和既有 18 个模块的 status 字段风格保持一致；
代码内部一律走枚举，避免散落的字符串比较。
"""
from __future__ import annotations

from enum import Enum


class ChineseEnum(str, Enum):
    """str 子类：序列化时直接得到中文值。"""

    def __str__(self) -> str:  # pragma: no cover - 薄封装
        return self.value


class LeaseStatus(ChineseEnum):
    """租约生命周期。同一排期同一时刻只允许一个「有效」租约。"""

    ACTIVE = "有效"
    EXPIRED = "已到期"
    SUPERSEDED = "已交接"


class ReportStatus(ChineseEnum):
    """巡检报告在受理链路中的状态。"""

    IN_FLIGHT = "在途"                 # 已报送，完成确认尚未回查
    ACCEPTED = "已受理"               # 完成确认受理，已产生完成回执
    PENDING_GATE = "待回查"           # 租约有效，但被交接闸门挂起
    LATE = "迟到材料"                 # 旧轮材料，保留原人/原轮次，不能充当新班组报告
    BLOCKED = "阻断"                  # 该排期已有有效完成，重复/接续报送不再受理
    ARCHIVED_SIGNOFF = "现场已签收"   # 有效租约内现场签收，待回港归档


class ScheduleStatus(ChineseEnum):
    """排期待办状态，办结结果同步回这里。"""

    OPEN = "待办"
    DONE = "已办结"


class BerthStatus(ChineseEnum):
    """船位资格。CONDITIONAL 表示可先准备，最终随结果回查落定。"""

    NOT_APPLIED = "未申请"
    CONDITIONAL = "可先准备"
    USABLE = "可使用"
    REVOKED = "已收回"


class GateType(ChineseEnum):
    """挂起乙班接续报告的闸门。"""

    PRIOR_CONFIRMATION = "等待原轮确认回查"
    ONSITE_ARCHIVE = "等待现场签收清单归档"


class S08Mode(ChineseEnum):
    """再次进入 S08 时给接续班组的判断。"""

    WAIT_LEASE = "租约未到期，须等甲班"
    CAN_PREPARE = "可先准备（可申请船位，结果待回查）"
    MUST_WAIT = "须等甲班结果回查后再领"
    SIGN_OFF_PENDING_ARCHIVE = "现场已签收，等回港归档"
    HANDOVER_OPEN = "可接续办理"
    DONE_A = "已由甲班办结"
    DONE_B = "已由乙班办结"
