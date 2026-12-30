import { useState } from "react";
import { ApiError, request, useAction } from "../api";
import type { TaskDetail } from "../types";
import { Notice, Section } from "./ui";

interface Props {
  task: TaskDetail; onDone: (task: TaskDetail) => void; onConflict: () => Promise<void>;
}

export function ReviewPanel({ task, onDone, onConflict }: Props) {
  const [comment, setComment] = useState("");
  const { busy, error, run } = useAction();

  if (task.reviewer) {
    return (
      <Section title="审核结果">
        <Notice tone={task.state === "APPROVED" ? "good" : "bad"}>
          <b>{task.reviewer} {task.state === "APPROVED" ? "已通过" : "已驳回"}：</b>{task.review_comment}
        </Notice>
      </Section>
    );
  }
  if (task.state !== "PENDING_REVIEW") return null;
  if (!task.can_review) {
    return (
      <Section title="人工审核">
        <p className="muted">
          {task.is_owner ? "报告需要由值班负责人审核，提交人不能审核自己的任务。" : "你没有审核权限。"}
        </p>
      </Section>
    );
  }

  const decide = (decision: "approve" | "reject") => void run(async () => {
    try {
      onDone(await request<TaskDetail>(`/api/tasks/${task.id}/review`, {
        decision, report_hash: task.report_hash, comment: comment.trim(),
      }));
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 409) await onConflict();
      throw reason;
    }
  });

  return (
    <Section title="人工审核" hint="请核对事实与引用是否一致，再作决定">
      <label>审核意见
        <textarea rows={3} maxLength={500} value={comment}
                  onChange={(e) => setComment(e.target.value)} />
      </label>
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="buttons">
        <button className="primary" disabled={busy || !comment.trim()} onClick={() => decide("approve")}>通过报告</button>
        <button className="danger" disabled={busy || !comment.trim()} onClick={() => decide("reject")}>驳回报告</button>
      </div>
      <p className="muted mono">报告摘要 {task.report_hash?.slice(0, 12)}</p>
    </Section>
  );
}
