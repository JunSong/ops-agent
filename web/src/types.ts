export type State =
  | "QUEUED" | "COLLECTING" | "DRAFTING" | "NEEDS_INFO" | "PENDING_REVIEW"
  | "APPROVED" | "REJECTED" | "HANDED_OFF" | "DENIED" | "FAILED" | "CANCELLED";

export interface DemoIdentity {
  user_id: string; tenant: string; role: string; name: string; token: string;
}

export interface Me {
  user_id: string; tenant: string; role: string; name: string;
  permissions: string[]; provider: string; model: string;
}

export interface Service { service: string; label: string; kind: string; depends_on: string[] }

export interface TaskSummary {
  id: string; ticket_id: string; service: string; description: string; state: State;
  owner: string; release_id: string; created_at: string; updated_at: string;
  run_ms: number; summary: string | null;
}

export interface Evidence {
  id: string; source: "metrics" | "logs" | "changes" | "runbook" | "ticket";
  origin: string; service: string; observed_at: string; text: string;
  signal: "abnormal" | "normal" | "neutral" | "reference"; stale: boolean;
}

export interface Hypothesis {
  cause: string; label: string; reason: string; refs: string[];
  confidence: "low" | "medium" | "high";
}

export interface Report {
  summary: string; claims: { text: string; ref: string }[]; hypotheses: Hypothesis[];
  actions: { type: string; label: string; target: string; refs: string[] }[];
  conflicts: string[]; gaps: string[]; evidence: Evidence[]; disclaimer: string;
}

export interface Step {
  round: number; action: string; origin: "model" | "program"; reason: string; plan: string[];
  calls: {
    tool: string; arguments: Record<string, unknown>; status: string; code: string;
    evidence: string[];
  }[];
}

export interface TaskDetail extends Omit<TaskSummary, "summary"> {
  trace_id: string; report: Report | null; report_hash: string | null; reason: string | null;
  reviewer: string | null; review_comment: string | null; attempts: number;
  steps: Step[]; evidence: Evidence[];
  history: { old_state: State; event: string; new_state: State; actor: string; created_at: string }[];
  messages: { id: number; role: "user" | "assistant"; content: string; refs: string[] }[];
  can_review: boolean; is_owner: boolean;
}

export interface Span {
  span_id: string; parent_id: string | null; name: string; status: string;
  error: string | null; started_at: string; duration_ms: number;
  attrs: Record<string, unknown>;
}

export interface AuditEvent {
  id: number; time: string; actor: string; action: string; resource: string;
  outcome: "allowed" | "denied" | "failed"; detail: string;
}

export interface Stats {
  task_count: number; by_state: Partial<Record<State, number>>; p50_ms: number | null;
  p95_ms: number | null; total_cost: string; cost_per_task: string | null;
  input_tokens: number; output_tokens: number; model_calls: number;
}

export interface Releases {
  stable: string; candidate: string | null; percent: number; next_percent: number | null;
  health: { samples: number; failed: number; incidents: number } | null;
  releases: {
    release_id: string; manifest: Record<string, string>; digest: string;
    decision: string | null; decision_reasons: string[]; approved_by: string | null;
  }[];
  log: {
    id: number; action: string; release_id: string; percent: number; operator: string;
    reason: string; created_at: string;
  }[];
  buckets: Record<string, number>;
}
