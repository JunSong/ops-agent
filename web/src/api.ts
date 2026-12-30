import { useCallback, useEffect, useRef, useState } from "react";

const TOKEN_KEY = "opsagent.token";

export const session = {
  get: () => sessionStorage.getItem(TOKEN_KEY) ?? "",
  set: (token: string) => sessionStorage.setItem(TOKEN_KEY, token),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
};

const MESSAGES: Record<string, string> = {
  UNAUTHENTICATED: "登录已失效，请重新选择身份",
  TASK_NOT_FOUND: "任务不存在，或你没有查看权限",
  SELF_REVIEW_FORBIDDEN: "不能审核自己提交的任务",
  NOT_TASK_OWNER: "只有提交人可以执行该操作",
  "FORBIDDEN: service": "你没有该服务的权限",
  COST_LIMIT: "已达到成本上限",
  TIME_LIMIT: "处理超时，请稍后重试",
};

export class ApiError extends Error {
  constructor(readonly status: number, code: string) {
    super(MESSAGES[code] ?? code);
  }
}

export async function request<T>(path: string, body?: unknown, key?: string): Promise<T> {
  const headers: Record<string, string> = { Authorization: `Bearer ${session.get()}` };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (key) headers["Idempotency-Key"] = key;
  let response: Response;
  try {
    response = await fetch(path, {
      method: body === undefined ? "GET" : "POST",
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "无法连接服务，请确认后端已启动");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(
      response.status,
      data?.code ?? (response.status === 422 ? "填写内容不符合要求，请检查后重试" : "请求失败"),
    );
  }
  return data as T;
}

/** 读取数据并按间隔轮询；interval 为 null 时只读取一次。 */
export function useResource<T>(path: string, interval: number | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [denied, setDenied] = useState(false);
  const latest = useRef(0);

  const reload = useCallback(async () => {
    const ticket = ++latest.current;
    try {
      const value = await request<T>(path);
      if (ticket !== latest.current) return; // 丢弃过期响应
      setData(value);
      setError("");
    } catch (reason) {
      if (ticket !== latest.current) return;
      setError((reason as Error).message);
      // 登录失效、无权限或不存在时，重试不会有不同结果，停止轮询
      if (reason instanceof ApiError && [401, 403, 404].includes(reason.status)) setDenied(true);
    }
  }, [path]);

  useEffect(() => {
    void reload();
    return () => { latest.current++; };
  }, [reload]);

  useEffect(() => {
    if (interval === null || denied) return;
    const timer = setInterval(() => void reload(), interval);
    return () => clearInterval(timer);
  }, [reload, interval, denied]);

  const replace = useCallback((value: T) => {
    latest.current++;
    setData(value);
  }, []);
  return { data, error, reload, replace };
}

/** 包装一次提交：统一处理忙碌状态与错误提示。 */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run };
}
