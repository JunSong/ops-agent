import { useState } from "react";
import { request, useAction, useResource } from "../api";
import { Conversation } from "../components/Conversation";
import { EvidenceList } from "../components/EvidenceList";
import { InvestigationSteps } from "../components/InvestigationSteps";
import { ReportView } from "../components/ReportView";
import { ReviewPanel } from "../components/ReviewPanel";
import { TraceView } from "../components/TraceView";
import { Loading, Notice, Section, StateBadge } from "../components/ui";
import { STATE, clock, duration, failReason, isActive } from "../labels";
import type { TaskDetail } from "../types";

const CANCELLABLE = ["QUEUED", "COLLECTING", "DRAFTING", "NEEDS_INFO"];

export function TaskPage({ id }: { id: string }) {
  const url = `/api/tasks/${id}`;
  const [settled, setSettled] = useState(false);
  const { data: task, error, reload, replace } = useResource<TaskDetail>(url, settled ? 10000 : 1000);
  const [focus, setFocus] = useState("");
  const cancel = useAction();

  if (!task) return <Loading error={error} />;
  const active = isActive(task.state);
  if (settled === active) setSettled(!active); // 运行中每秒刷新，结束后放慢

  const showEvidence = (ref: string) => {
    setFocus(ref);
    document.getElementById(`evidence-${ref}`)?.scrollIntoView({ block: "center" });
  };

  return (
    <>
      <a href="#/tasks">返回工单列表</a>
      <div className="title">
        <h1>{task.ticket_id}</h1><StateBadge state={task.state} />
        {task.is_owner && CANCELLABLE.includes(task.state) && (
          <button disabled={cancel.busy} onClick={() => void cancel.run(async () => {
            replace(await request<TaskDetail>(`${url}/cancel`, {}));
          })}>取消任务</button>
        )}
      </div>
      <p className="lead"><span className="mono">{task.service}</span> {task.description}</p>
      <p className="muted mono">
        执行 {duration(task.run_ms)} · 版本 {task.release_id} · 领取 {task.attempts} 次
      </p>
      {(error || cancel.error) && <Notice tone="bad">{error || cancel.error}</Notice>}

      <ol className="timeline">
        <li><b>已提交</b><time>{clock(task.created_at)}</time></li>
        {task.history.map((item) => (
          <li key={item.created_at + item.event} className={STATE[item.new_state].tone}>
            <b>{STATE[item.new_state].label}</b><time>{clock(item.created_at)}</time>
          </li>
        ))}
      </ol>

      {task.reason && !task.report && (
        <Notice tone={STATE[task.state].tone}>{failReason(task.reason)}</Notice>
      )}
      <div className="columns">
        <div>
          {task.report && <ReportView report={task.report} onRef={showEvidence} />}
          {(task.report || task.state === "NEEDS_INFO") && (
            <Conversation task={task} onRef={showEvidence} onSent={replace} />
          )}
          <Section title="取证过程" hint="由模型决定查什么，由程序决定能不能查">
            <InvestigationSteps steps={task.steps} active={active} onRef={showEvidence} />
          </Section>
        </div>
        <div>
          <ReviewPanel task={task} onDone={replace} onConflict={reload} />
          <Section title="证据" hint="点击报告中的编号可定位到这里">
            <EvidenceList items={task.report?.evidence ?? task.evidence} focus={focus} />
          </Section>
        </div>
      </div>
      {!active && <TraceView url={`${url}/trace`} version={task.updated_at} />}
    </>
  );
}
