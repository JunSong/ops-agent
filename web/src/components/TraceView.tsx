import { useEffect } from "react";
import { useResource } from "../api";
import { duration } from "../labels";
import type { Span } from "../types";
import { Loading, Section } from "./ui";

/** 把 Span 按父子关系排成树的先序遍历。 */
function flatten(spans: Span[]): { span: Span; depth: number }[] {
  const ids = new Set(spans.map((s) => s.span_id));
  const visit = (parent: string | null, depth: number): { span: Span; depth: number }[] =>
    spans
      .filter((s) => (parent === null ? !s.parent_id || !ids.has(s.parent_id) : s.parent_id === parent))
      .flatMap((span) => [{ span, depth }, ...visit(span.span_id, depth + 1)]);
  return visit(null, 0);
}

export function TraceView({ url, version }: { url: string; version: string }) {
  const { data: spans, error, reload } = useResource<Span[]>(url, null);
  useEffect(() => { void reload(); }, [version, reload]);
  if (!spans) return <Section title="执行轨迹"><Loading error={error} /></Section>;

  const runs = spans.filter((s) => s.name === "agent.run");
  const last = runs[runs.length - 1];
  if (!last) return null;
  // 只画最近一次执行；追问和早先的执行间隔很长，画在同一时间轴上会看不清
  const start = Date.parse(last.started_at);
  const total = Math.max(last.duration_ms, 1);
  const rows = flatten(spans.filter((s) => {
    const at = Date.parse(s.started_at);
    return at >= start && at <= start + total + 1;
  }));

  return (
    <Section title="执行轨迹" hint={`最近一次执行，共 ${duration(total)}`}>
      <div className="trace">
        {rows.map(({ span, depth }) => {
          const left = Math.min(((Date.parse(span.started_at) - start) / total) * 100, 99);
          const width = Math.max(Math.min((span.duration_ms / total) * 100, 100 - left), 0.6);
          const tokens = span.attrs.input_tokens;
          return (
            <div key={span.span_id} title={JSON.stringify(span.attrs)}>
              <span className="mono" style={{ paddingLeft: depth * 14 }}>{span.name}</span>
              <span className="bar"><i className={span.status === "ok" ? span.name.split(".")[0] : "error"}
                                       style={{ left: `${left}%`, width: `${width}%` }} /></span>
              <span className="mono">{duration(span.duration_ms)}</span>
              <span className="mono muted">
                {typeof tokens === "number" ? `${tokens} + ${String(span.attrs.output_tokens)} tokens` : ""}
              </span>
            </div>
          );
        })}
      </div>
    </Section>
  );
}
