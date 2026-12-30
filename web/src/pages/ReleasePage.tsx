import { useState } from "react";
import { request, useAction, useResource } from "../api";
import { Badge, Loading, Notice, Section } from "../components/ui";
import { TENANT, clock, type Tone } from "../labels";
import type { Releases } from "../types";

const DECISION: Record<string, { label: string; tone: Tone }> = {
  REVIEW: { label: "门禁通过，待人工批准", tone: "good" },
  HOLD: { label: "质量或样本不足", tone: "wait" },
  BLOCK: { label: "禁止发布", tone: "bad" },
};

export function ReleasePage() {
  const { data, error, replace } = useResource<Releases>("/api/releases", 5000);
  const [reason, setReason] = useState("");
  const { busy, error: failure, run } = useAction();
  if (!data) return <Loading error={error} />;

  const act = (action: string, body: object = {}) => void run(async () => {
    replace(await request<Releases>(`/api/releases/${action}`, { ...body, reason: reason.trim() }));
    setReason("");
  });
  const candidate = data.releases.find((r) => r.release_id === data.candidate);
  const ready = busy || !reason.trim();

  return (
    <>
      <h1>发布控制</h1>
      <Section title="当前流量">
        <div className="traffic" role="img" aria-label={`候选版本承担 ${data.percent}% 的租户`}>
          <span style={{ width: `${100 - data.percent}%` }}>稳定 {data.stable}</span>
          {data.percent > 0 && <span className="canary" style={{ width: `${data.percent}%` }}>候选 {data.percent}%</span>}
        </div>
        <p className="muted">
          按租户分桶：{Object.entries(data.buckets).map(([tenant, bucket]) =>
            `${TENANT[tenant] ?? tenant} 在第 ${bucket} 桶，${bucket < data.percent ? "使用候选版本" : "使用稳定版本"}`).join("；")}
        </p>
        {data.health && (
          <p>灰度期间完成 {data.health.samples} 个任务，失败 {data.health.failed} 个，安全事件 {data.health.incidents} 起。
            样本达到 100 且失败率超过 5%，或出现任一安全事件时自动回滚。</p>
        )}
      </Section>

      <Section title="候选版本">
        {!candidate ? (
          <p className="muted">没有候选版本。用 <code>python -m opsagent.cli release propose --prompt prompt-v2</code> 登记。</p>
        ) : (
          <>
            <p><b className="mono">{candidate.release_id}</b>{" "}
              {candidate.decision
                ? <Badge tone={DECISION[candidate.decision]!.tone}>{DECISION[candidate.decision]!.label}</Badge>
                : <Badge tone="mute">尚未评测</Badge>}
              {candidate.decision_reasons.length > 0 && ` ${candidate.decision_reasons.join("、")}`}
            </p>
            <label>操作原因
              <input value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
            </label>
            {failure && <Notice tone="bad">{failure}</Notice>}
            <div className="buttons">
              {data.next_percent
                ? <button className="primary" disabled={ready || candidate.decision !== "REVIEW"}
                          onClick={() => act("promote", { percent: data.next_percent })}>放量到 {data.next_percent}%</button>
                : <button className="primary" disabled={ready} onClick={() => act("finalize")}>转为稳定版本</button>}
              <button className="danger" disabled={ready || data.percent === 0} onClick={() => act("rollback")}>立即回滚</button>
            </div>
          </>
        )}
      </Section>

      <Section title="版本清单">
        <div className="scroll">
          <table>
            <thead><tr><th>版本</th><th>代码</th><th>模型</th><th>提示词</th><th>工具</th><th>策略</th><th>知识库</th></tr></thead>
            <tbody>
              {data.releases.map((r) => (
                <tr key={r.release_id} className="mono">
                  <td>{r.release_id}{r.release_id === data.stable && "（稳定）"}</td>
                  {["code", "model", "prompt", "tools_digest", "policy_digest", "kb"].map((k) => <td key={k}>{r.manifest[k]}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>
      <Section title="操作记录">
        <div className="scroll">
          <table>
            <thead><tr><th>时间</th><th>操作</th><th>版本</th><th>比例</th><th>操作者</th><th>原因</th></tr></thead>
            <tbody>
              {data.log.map((item) => (
                <tr key={item.id}>
                  <td className="mono nowrap">{clock(item.created_at)}</td><td className="mono">{item.action}</td>
                  <td className="mono">{item.release_id}</td><td className="mono">{item.percent}%</td>
                  <td className="mono">{item.operator}</td><td className="wide">{item.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>
    </>
  );
}
