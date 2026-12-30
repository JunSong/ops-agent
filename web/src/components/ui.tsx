import type { ReactNode } from "react";
import { STATE, type Tone } from "../labels";
import type { State } from "../types";

export function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

export function StateBadge({ state }: { state: State }) {
  return <Badge tone={STATE[state].tone}>{STATE[state].label}</Badge>;
}

export function Notice({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <div className={`notice ${tone}`} role={tone === "bad" ? "alert" : undefined}>{children}</div>;
}

export function Section(props: { title: string; hint?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="section">
      <header>
        <h2>{props.title}</h2>
        {props.hint && <p>{props.hint}</p>}
        {props.action}
      </header>
      {props.children}
    </section>
  );
}

export function Loading({ error }: { error: string }) {
  return error ? <Notice tone="bad">{error}</Notice> : <p className="muted">正在读取…</p>;
}
