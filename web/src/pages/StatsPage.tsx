import { useResource } from "../api";
import { Loading, Section, StateBadge } from "../components/ui";
import { duration } from "../labels";
import type { State, Stats } from "../types";

export function StatsPage() {
  const { data, error } = useResource<Stats>("/api/stats", 5000);
  if (!data) return <Loading error={error} />;
  const figures: [string, string][] = [
    ["任务数", String(data.task_count)],
    ["执行时间 P50", data.p50_ms === null ? "暂无" : duration(data.p50_ms)],
    ["执行时间 P95", data.p95_ms === null ? "暂无" : duration(data.p95_ms)],
    ["模型调用", `${data.model_calls} 次`],
    ["输入 / 输出 Token", `${data.input_tokens.toLocaleString()} / ${data.output_tokens.toLocaleString()}`],
    ["累计模型费用", `¥${Number(data.total_cost).toFixed(4)}`],
    ["平均每个任务", data.cost_per_task === null ? "暂无" : `¥${Number(data.cost_per_task).toFixed(4)}`],
  ];
  const states = Object.entries(data.by_state) as [State, number][];
  return (
    <>
      <h1>运行统计</h1>
      <dl className="figures">
        {figures.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
      </dl>
      <p className="muted">执行时间不包含等待人工审核的时间。费用按 .env 中配置的单价计算。</p>
      <Section title="任务状态分布">
        {states.length === 0 ? <p className="muted">还没有任务。</p> : (
          <ul className="distribution">
            {states.map(([state, count]) => (
              <li key={state}>
                <StateBadge state={state} />
                <span className="bar"><i style={{ width: `${(count / data.task_count) * 100}%` }} /></span>
                <span className="mono">{count}</span>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </>
  );
}
