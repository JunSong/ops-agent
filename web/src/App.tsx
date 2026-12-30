import { useEffect, useState } from "react";
import { request, session } from "./api";
import { ROLE, TENANT } from "./labels";
import { AuditPage } from "./pages/AuditPage";
import { LoginPage } from "./pages/LoginPage";
import { ReleasePage } from "./pages/ReleasePage";
import { StatsPage } from "./pages/StatsPage";
import { TaskPage } from "./pages/TaskPage";
import { TasksPage } from "./pages/TasksPage";
import type { Me } from "./types";

const NAV = [
  { path: "tasks", label: "故障工单", permission: "task:read" },
  { path: "stats", label: "运行统计", permission: "task:read" },
  { path: "audit", label: "审计日志", permission: "audit:read" },
  { path: "releases", label: "发布控制", permission: "release:read" },
];

function useRoute() {
  const read = () => location.hash.replace(/^#\/?/, "").split("/");
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const update = () => setRoute(read());
    addEventListener("hashchange", update);
    return () => removeEventListener("hashchange", update);
  }, []);
  return route;
}

export function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [checking, setChecking] = useState(Boolean(session.get()));
  const [page = "", id] = useRoute();

  const login = async (token: string) => {
    session.set(token);
    try {
      setMe(await request<Me>("/api/me"));
    } catch (error) {
      session.clear();
      throw error;
    } finally {
      setChecking(false);
    }
  };
  const logout = () => {
    session.clear();
    setMe(null);
    location.hash = "";
  };

  useEffect(() => {
    if (session.get()) login(session.get()).catch(() => undefined);
  }, []);

  if (checking) return null;
  if (!me) return <LoginPage onLogin={login} />;

  const nav = NAV.filter((item) => me.permissions.includes(item.permission));
  const current = nav.find((item) => item.path === page) ?? nav[0]!;

  return (
    <div className="shell">
      <aside>
        <a className="brand" href="#/">Ops<b>Agent</b></a>
        <nav>
          {nav.map((item) => (
            <a key={item.path} href={`#/${item.path}`}
               aria-current={item === current ? "page" : undefined}>{item.label}</a>
          ))}
        </nav>
        <div className="who">
          <strong>{me.name.split("（")[0]}</strong>
          <span>{TENANT[me.tenant] ?? me.tenant} · {ROLE[me.role] ?? me.role}</span>
          <span>模型 {me.model}{me.provider === "mock" && "（规则模拟，不具备推理能力）"}</span>
          <button className="link" onClick={logout}>切换身份</button>
        </div>
      </aside>
      <main>
        {current.path === "tasks" && (id ? <TaskPage key={id} id={id} /> : <TasksPage me={me} />)}
        {current.path === "stats" && <StatsPage />}
        {current.path === "audit" && <AuditPage />}
        {current.path === "releases" && <ReleasePage />}
      </main>
    </div>
  );
}
