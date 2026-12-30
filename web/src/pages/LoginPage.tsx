import { useState, type FormEvent } from "react";
import { useAction, useResource } from "../api";
import { Notice } from "../components/ui";
import { ROLE } from "../labels";
import type { DemoIdentity } from "../types";

export function LoginPage({ onLogin }: { onLogin: (token: string) => Promise<void> }) {
  // 生产模式下该接口返回 404，页面只保留令牌登录
  const { data: identities } = useResource<DemoIdentity[]>("/api/demo-identities", null);
  const [token, setToken] = useState("");
  const { busy, error, run } = useAction();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(() => onLogin(token.trim()));
  };

  return (
    <div className="login">
      <div>
        <h1>Ops<b>Agent</b></h1>
        <p>提交故障工单，得到一份每条事实都能查到出处的分析报告。系统只读，结论须经值班负责人审核。</p>
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
      {identities && (
        <section>
          <h2>选择演示身份</h2>
          <ul className="identities">
            {identities.map((item) => (
              <li key={item.user_id}>
                <button disabled={busy} onClick={() => void run(() => onLogin(item.token))}>
                  <strong>{item.name}</strong><span>{ROLE[item.role]}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      <form onSubmit={submit}>
        <label>访问令牌
          <input type="password" value={token} autoComplete="off" required
                 onChange={(e) => setToken(e.target.value)} />
        </label>
        <button className="primary" disabled={busy}>登录</button>
      </form>
    </div>
  );
}
