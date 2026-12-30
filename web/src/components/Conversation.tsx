import { useState, type FormEvent } from "react";
import { request, useAction } from "../api";
import type { TaskDetail } from "../types";
import { Refs } from "./ReportView";
import { Notice, Section } from "./ui";

interface Props {
  task: TaskDetail; onRef: (id: string) => void; onSent: (task: TaskDetail) => void;
}

export function Conversation({ task, onRef, onSent }: Props) {
  const [text, setText] = useState("");
  const { busy, error, run } = useAction();
  const supplement = task.state === "NEEDS_INFO";
  const allowed = !supplement || task.is_owner;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      onSent(await request<TaskDetail>(`/api/tasks/${task.id}/messages`, { content: text.trim() }));
      setText("");
    });
  };

  return (
    <Section title={supplement ? "补充信息" : "追问"}
             hint={supplement ? "补充后会重新取证" : "只根据已有证据回答，不会改动报告"}>
      <ul className="chat" aria-live="polite">
        {task.messages.map((item) => (
          <li key={item.id} className={item.role}>
            {item.content}<Refs ids={item.refs} onRef={onRef} />
          </li>
        ))}
      </ul>
      {error && <Notice tone="bad">{error}</Notice>}
      {allowed ? (
        <form className="ask" onSubmit={submit}>
          <input value={text} required maxLength={500} aria-label={supplement ? "补充内容" : "问题"}
                 placeholder={supplement ? "故障时间、影响范围或具体报错" : "例如：当前连接池使用率是多少？"}
                 onChange={(e) => setText(e.target.value)} />
          <button disabled={busy}>{busy ? "处理中…" : supplement ? "提交补充" : "提问"}</button>
        </form>
      ) : <p className="muted">等待提交人补充信息。</p>}
    </Section>
  );
}
