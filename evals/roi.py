"""ROI 测算：公式与第 78 课一致，参数换成第 79 课的工单场景（30 分钟 → 10 分钟）。

参数全部是待验证的假设，不是实测收益；上线后应换成真实数据重新计算。
用法：python -m evals.roi [scenario.json]
"""

import json
import math
import sys
from dataclasses import dataclass, replace
from pathlib import Path


@dataclass(frozen=True)
class Scenario:
    monthly_volume: int = 2000
    eligible_rate: float = 0.7
    adoption_rate: float = 0.7
    success_rate: float = 0.9
    before_minutes: float = 30
    after_minutes: float = 10
    failure_extra_minutes: float = 5
    hourly_cost: float = 80
    realization_rate: float = 0.6
    attempt_cost: float = 0.5
    monthly_fixed_cost: float = 3000
    initial_cost: float = 60000


def evaluate(s: Scenario) -> dict:
    if any(not math.isfinite(v) or v < 0 for v in vars(s).values()):
        raise ValueError("Invalid numeric value")
    if any(not 0 <= r <= 1 for r in (
        s.eligible_rate, s.adoption_rate, s.success_rate, s.realization_rate
    )):
        raise ValueError("Rates must be within [0, 1]")
    attempts = s.monthly_volume * s.eligible_rate * s.adoption_rate
    successes = attempts * s.success_rate
    saved_hours = (
        successes * (s.before_minutes - s.after_minutes)
        - (attempts - successes) * s.failure_extra_minutes
    ) / 60
    value = saved_hours * s.hourly_cost
    benefit = value * s.realization_rate if value >= 0 else value  # 负收益不打折
    monthly_cost = attempts * s.attempt_cost + s.monthly_fixed_cost
    net = benefit - monthly_cost
    annual_cost = s.initial_cost + monthly_cost * 12
    return {
        "monthly_attempts": round(attempts, 2),
        "saved_hours": round(saved_hours, 2),
        "monthly_benefit": round(benefit, 2),
        "monthly_cost": round(monthly_cost, 2),
        "monthly_net": round(net, 2),
        "annual_roi_percent": round((benefit * 12 - annual_cost) / annual_cost * 100, 2)
        if annual_cost > 0 else None,
        "payback_months": round(s.initial_cost / net, 2) if net > 0 else None,
    }


def sensitivity(s: Scenario) -> dict:
    return {
        name: evaluate(replace(s, realization_rate=rate))
        for name, rate in (
            ("pessimistic", 0.2), ("baseline", s.realization_rate), ("optimistic", 0.9)
        )
    }


if __name__ == "__main__":
    config = json.loads(Path(sys.argv[1]).read_text("utf-8")) if len(sys.argv) > 1 else {}
    print(json.dumps(sensitivity(Scenario(**config)), ensure_ascii=False, indent=2))
