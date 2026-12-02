"""租约交接全部剧本的复演入口。

运行：
    cd backend && .venv/bin/python -m app.scenarios.run

每个剧本内部带断言；任一不变量被破坏会立即 AssertionError。
"""
from __future__ import annotations

from app.scenarios.scenario_expired import scenario_expired_then_handover
from app.scenarios.scenario_inflight import scenario_a_accepted, scenario_a_rejected
from app.scenarios.scenario_onsite import (
    scenario_archive_with_s08,
    scenario_archive_without_s08,
)

SCENARIOS = [
    ("剧本一 S08断线租约到期·乙班接续·迟到确认", scenario_expired_then_handover),
    ("剧本二A 回港清单带S08·甲班现场签收成立", scenario_archive_with_s08),
    ("剧本二B 回港清单不带S08·乙班接续成立", scenario_archive_without_s08),
    ("剧本三A 甲班在途确认已受理·乙班阻断", scenario_a_accepted),
    ("剧本三B 甲班在途确认未受理·乙班接续", scenario_a_rejected),
]


def run_all() -> int:
    failures = 0
    for index, (title, func) in enumerate(SCENARIOS, start=1):
        print("=" * 78)
        print(f"{index}. {title}")
        print("-" * 78)
        try:
            for line in func():
                print(line)
            print(f"[通过] {title}")
        except AssertionError as exc:  # noqa: PERF203 - 复演脚本可读性优先
            failures += 1
            print(f"[失败] {title}：{exc}")
    print("=" * 78)
    total = len(SCENARIOS)
    if failures:
        print(f"复演结束：{total - failures}/{total} 通过，{failures} 个失败")
        return 1
    print(f"复演结束：全部 {total} 个剧本通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_all())
