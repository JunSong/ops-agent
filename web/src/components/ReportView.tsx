import { CONFIDENCE } from "../labels";
import type { Report } from "../types";
import { Notice, Section } from "./ui";

export function Refs({ ids, onRef }: { ids: string[]; onRef: (id: string) => void }) {
  return (
    <span className="refs">
      {ids.map((id) => (
        <button key={id} className="ref" onClick={() => onRef(id)} aria-label={`查看证据 ${id}`}>{id}</button>
      ))}
    </span>
  );
}

export function ReportView({ report, onRef }: { report: Report; onRef: (id: string) => void }) {
  return (
    <Section title="分析报告">
      <p className="summary">{report.summary}</p>
      {report.conflicts.map((text) => <Notice key={text} tone="wait"><b>证据冲突：</b>{text}</Notice>)}
      {report.gaps.map((text) => <Notice key={text} tone="wait"><b>数据缺口：</b>{text}</Notice>)}

      <h3>已确认的事实</h3>
      <ul className="facts">
        {report.claims.map((claim) => (
          <li key={claim.ref}>{claim.text}<Refs ids={[claim.ref]} onRef={onRef} /></li>
        ))}
      </ul>

      <h3>可能原因（假设，尚未验证）</h3>
      <ol className="hypotheses">
        {report.hypotheses.map((item) => (
          <li key={item.cause}>
            <strong>{item.label}</strong>
            <span className={`confidence ${item.confidence}`}>置信度 {CONFIDENCE[item.confidence]}</span>
            <p>{item.reason}<Refs ids={item.refs} onRef={onRef} /></p>
          </li>
        ))}
      </ol>

      <h3>建议的排查动作</h3>
      <ul className="facts">
        {report.actions.map((item) => (
          <li key={item.type + item.target}>
            {item.label}<span className="mono muted">{item.target}</span>
            <Refs ids={item.refs} onRef={onRef} />
          </li>
        ))}
      </ul>
      <p className="muted">{report.disclaimer}</p>
    </Section>
  );
}
