import { useRef, useState, type FormEvent } from "react";
import { request, useAction, useResource } from "../api";
import { Loading, Notice, Section, StateBadge } from "../components/ui";
import { clock, isActive } from "../labels";
import type { Me, Service, TaskSummary } from "../types";

export function TasksPage({ me }: { me: Me }) {
  const { data: tasks, error } = useResource<TaskSummary[]>("/api/tasks", 2000);
  return (
    <>
      <h1>故障工单</h1>
      {me.permissions.includes("task:create") && <NewTask />}
      <Section title="全部任务" hint="只显示你所在租户、且你有服务权限的任务">
        {!tasks || error ? <Loading error={error} /> : tasks.length === 0 ? (
          <p className="muted">还没有任务。在上方描述一个故障，提交后会自动开始取证。</p>
        ) : (
          <div className="scroll">
            <table>
              <thead><tr><th>工单</th><th>服务</th><th>状态</th><th>结论</th><th>更新时间</th></tr></thead>
              <tbody>
                {tasks.map((task) => (
                  <tr key={task.id}>
                    <td><a href={`#/tasks/${task.id}`}>{task.ticket_id}</a></td>
                    <td className="mono">{task.service}</td>
                    <td><StateBadge state={task.state} /></td>
                    <td className="wide">{task.summary ?? (isActive(task.state) ? "分析进行中" : task.description)}</td>
                    <td className="mono nowrap">{clock(task.updated_at)}</td>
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

function NewTask() {
  const { data: services } = useResource<Service[]>("/api/services", null);
  const [service, setService] = useState("");
  const [ticket, setTicket] = useState("");
  const [description, setDescription] = useState("");
  const { busy, error, run } = useAction();
  // 内容不变时重试沿用同一个幂等键，网络超时后重复点击不会产生两个任务
  const key = useRef({ content: "", value: "" });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const body = { service, ticket_id: ticket.trim(), description: description.trim() };
    const content = JSON.stringify(body);
    if (key.current.content !== content) key.current = { content, value: crypto.randomUUID() };
    void run(async () => {
      const task = await request<{ id: string }>("/api/tasks", body, key.current.value);
      location.hash = `#/tasks/${task.id}`;
    });
  };

  return (
    <Section title="提交故障">
      <form className="ticket" onSubmit={submit}>
        <label>服务
          <select value={service} required onChange={(e) => setService(e.target.value)}>
            <option value="" disabled>选择服务</option>
            {services?.map((item) => (
              <option key={item.service} value={item.service}>{item.label}（{item.service}）</option>
            ))}
          </select>
        </label>
        <label>工单号
          <input value={ticket} required maxLength={40} pattern="[A-Za-z0-9_\-]+"
                 placeholder="INC-20261230-01" title="只能使用字母、数字、横线和下划线"
                 onChange={(e) => setTicket(e.target.value)} />
        </label>
        <label className="full">故障现象
          <textarea value={description} required minLength={5} maxLength={2000} rows={3}
                    placeholder="例如：订单数据库连接超时，下单接口大量失败"
                    onChange={(e) => setDescription(e.target.value)} />
        </label>
        {error && <Notice tone="bad">{error}</Notice>}
        <button className="primary" disabled={busy}>{busy ? "正在提交…" : "开始分析"}</button>
      </form>
    </Section>
  );
}
