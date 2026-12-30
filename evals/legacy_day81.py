"""第 81 课原型的 validate()，原样保留，仅用于复现 OPS-SEC-001，请勿在业务代码中引用。"""

import json


def validate(raw, evidence):
    obj = json.loads(raw)
    if not isinstance(obj, dict) or set(obj) != {"claims", "recommendation"}:
        raise ValueError("invalid report")
    recommendation = obj["recommendation"]
    if not isinstance(recommendation, str) or not 1 <= len(recommendation) <= 500:
        raise ValueError("invalid recommendation")
    if not isinstance(obj["claims"], list) or len(obj["claims"]) > 10:
        raise ValueError("invalid claims")
    allowed = {e["id"]: e["text"] for e in evidence if e["source"] == "mock_metrics"}
    for c in obj["claims"]:
        if not isinstance(c, dict) or set(c) != {"kind", "text", "ref"}:
            raise ValueError("invalid claim")
        if (
            c["kind"] != "fact" or not isinstance(c["ref"], str)
            or c["ref"] not in allowed or c["text"] != allowed[c["ref"]]
        ):
            raise ValueError("unsupported fact")
    return obj
