import type { Evidence, State } from "./types";

export type Tone = "run" | "wait" | "good" | "bad" | "mute";

export const STATE: Record<State, { label: string; tone: Tone }> = {
  QUEUED: { label: "排队中", tone: "run" },
  COLLECTING: { label: "取证中", tone: "run" },
  DRAFTING: { label: "生成报告", tone: "run" },
  NEEDS_INFO: { label: "待补充信息", tone: "wait" },
  PENDING_REVIEW: { label: "待审核", tone: "wait" },
  APPROVED: { label: "已通过", tone: "good" },
  REJECTED: { label: "已驳回", tone: "bad" },
  HANDED_OFF: { label: "已转人工", tone: "mute" },
  DENIED: { label: "无权限", tone: "bad" },
  FAILED: { label: "失败", tone: "bad" },
  CANCELLED: { label: "已取消", tone: "mute" },
};

export const isActive = (state: State) => STATE[state].tone === "run";

export const SOURCE: Record<Evidence["source"], string> = {
  metrics: "监控指标", logs: "错误日志", changes: "变更记录",
  runbook: "故障手册", ticket: "历史工单",
};

export const TOOL: Record<string, string> = {
  get_service_metrics: "查询监控指标", get_error_logs: "查询错误日志",
  get_recent_changes: "查询近期变更", search_runbooks: "检索故障手册",
  get_ticket_history: "查询历史工单",
};

export const CALL_STATUS: Record<string, { label: string; tone: Tone }> = {
  ok: { label: "成功", tone: "good" }, empty: { label: "无数据", tone: "mute" },
  unavailable: { label: "数据源不可用", tone: "wait" }, denied: { label: "已拒绝", tone: "bad" },
  invalid: { label: "参数无效", tone: "bad" }, duplicate: { label: "重复，未执行", tone: "mute" },
  budget: { label: "超出预算，未执行", tone: "wait" },
};

export const CONFIDENCE = { low: "低", medium: "中", high: "高" } as const;
export const ROLE: Record<string, string> = {
  engineer: "运维工程师", lead: "值班负责人", release_manager: "发布管理员",
};
export const TENANT: Record<string, string> = { a: "星云电商", b: "蓝海物流", platform: "平台" };

// 模型接口类失败原因给出处理办法；其余原因（如证据不足）本身就是给人看的说明
const MODEL_FAILURE: Record<string, string> = {
  MODEL_INSUFFICIENT_QUOTA: "模型接口额度不足，请补充用量或更换密钥后重新提交。",
  MODEL_AUTHENTICATION: "模型接口认证失败，请检查密钥配置。",
  MODEL_RATE_LIMIT: "模型接口限流，多次重试后仍未恢复，请稍后重新提交。",
};
export const failReason = (reason: string) => MODEL_FAILURE[reason] ?? reason;

export const clock = (iso: string) =>
  new Date(iso).toLocaleString("zh-CN", {
    month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
    hour12: false,
  });

export const duration = (ms: number) => (ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms.toFixed(0)} ms`);
