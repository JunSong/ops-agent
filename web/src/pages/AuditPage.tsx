import { useState } from "react";
import { useResource } from "../api";
import { Badge, Loading, Notice, Section } from "../components/ui";
import { clock } from "../labels";
import type { AuditEvent } from "../types";

const OUTCOME = {
  allowed: { label: "允许", tone: "good" }, denied: { label: "拒绝", tone: "bad" },
  failed: { label: "失败", tone: "wait" },
} as const;

export function AuditPage() {
  const { data, error } = useResource<{ valid: boolean; events: AuditEvent[] }>("/api/audit", 5000);
  const [onlyDenied, setOnlyDenied] = useState(false);
  if (!data) return <Loading error={error} />;
  const events = data.events.filter((e) => !onlyDenied || e.outcome === "denied");
  return (
    <>
      <h1>审计日志</h1>
      <Notice tone={data.valid ? "good" : "bad"}>
        {data.valid ? "哈希链校验通过，记录未被改动。" : "哈希链校验失败，记录可能被改动，请立即排查。"}
      </Notice>
      <Section title="最近 200 条" hint="只包含本租户的记录" action={
        <label className="check">
          <input type="checkbox" checked={onlyDenied} onChange={(e) => setOnlyDenied(e.target.checked)} />
          只看被拒绝的操作
        </label>}>
        {events.length === 0 ? <p className="muted">没有符合条件的记录。</p> : (
          <div className="scroll">
            <table>
              <thead><tr><th>时间</th><th>操作者</th><th>操作</th><th>对象</th><th>结果</th><th>说明</th></tr></thead>
              <tbody>
                {events.map((item) => (
                  <tr key={item.id}>
                    <td className="mono nowrap">{clock(item.time)}</td>
                    <td className="mono">{item.actor}</td>
                    <td className="mono">{item.action}</td>
                    <td className="mono">{item.resource.slice(0, 20)}</td>
                    <td><Badge tone={OUTCOME[item.outcome].tone}>{OUTCOME[item.outcome].label}</Badge></td>
                    <td className="wide">{item.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
    </>
  );
}
