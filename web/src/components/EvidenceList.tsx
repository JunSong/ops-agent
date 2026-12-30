import { SOURCE, clock } from "../labels";
import type { Evidence } from "../types";

export function EvidenceList({ items, focus }: { items: Evidence[]; focus: string }) {
  if (items.length === 0) return <p className="muted">还没有取得证据。</p>;
  return (
    <ul className="evidence">
      {items.map((item) => (
        <li key={item.id} id={`evidence-${item.id}`}
            className={`${item.signal} ${item.id === focus ? "focus" : ""}`}>
          <span className="mono id">{item.id}</span>
          <div>
            <p>{item.text}</p>
            <small>
              {SOURCE[item.source]} · {item.service} · {item.origin} · {clock(item.observed_at)}
              {item.signal === "abnormal" && !item.stale && <b> 异常</b>}
              {item.stale && <b> 已过期</b>}
              {item.signal === "reference" && " · 仅供参考，不代表当前事实"}
            </small>
          </div>
        </li>
      ))}
    </ul>
  );
}
