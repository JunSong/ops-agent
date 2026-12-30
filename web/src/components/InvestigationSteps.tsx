import { CALL_STATUS, TOOL } from "../labels";
import type { Step } from "../types";
import { Refs } from "./ReportView";
import { Badge } from "./ui";

interface Props { steps: Step[]; active: boolean; onRef: (id: string) => void }

export function InvestigationSteps({ steps, active, onRef }: Props) {
  if (steps.length === 0) return <p className="muted">{active ? "等待开始取证…" : "没有取证记录。"}</p>;
  return (
    <ol className="steps">
      {steps.map((step) => (
        <li key={step.round}>
          <p>
            <b>第 {step.round} 轮</b> {step.reason}
            {step.origin === "program" && step.calls.length > 0 && "（程序补查必查项）"}
          </p>
          {step.calls.map((call, index) => {
            const status = CALL_STATUS[call.status] ?? { label: call.status, tone: "mute" as const };
            return (
              <div className="call" key={index}>
                <span>{TOOL[call.tool] ?? call.tool}</span>
                <span className="mono muted">{Object.values(call.arguments).join(" · ")}</span>
                <Badge tone={status.tone}>{status.label}</Badge>
                {["denied", "invalid"].includes(call.status) && <span className="mono">{call.code}</span>}
                <Refs ids={call.evidence} onRef={onRef} />
              </div>
            );
          })}
        </li>
      ))}
    </ol>
  );
}
