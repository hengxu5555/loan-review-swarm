import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, NavLink, Route, Routes } from "react-router-dom";
import {
  ArrowRight,
  BarChart3,
  FileSearch,
  LogOut,
  ShieldCheck,
  Workflow,
} from "lucide-react";
import { ApiError, request, type Health, type Session } from "./api";
import { ErrorNotice, Loading } from "./common";
import Home from "./Home";
import RunPage from "./RunPage";
import Evaluations from "./Evaluations";
import ReplayPage from "./ReplayPage";

export default function App() {
  const client = useQueryClient();
  const health = useQuery({
    queryKey: ["health-v2"],
    queryFn: () => request<Health>("/health"),
    refetchInterval: 15_000,
  });
  const session = useQuery({
    queryKey: ["session-v2"],
    queryFn: () => request<Session | null>("/session"),
    retry: false,
  });
  const [logoutError, setLogoutError] = useState<unknown>();
  useEffect(() => {
    const expire = () => {
      client.clear();
      client.setQueryData(["session-v2"], null);
    };
    window.addEventListener("session-expired", expire);
    return () => window.removeEventListener("session-expired", expire);
  }, [client]);
  if (session.isPending || health.isPending)
    return (
      <main className="login-shell">
        <Loading />
      </main>
    );
  if (!session.data)
    return (
      <Login
        health={health.data}
        error={
          health.error ??
          (session.error instanceof ApiError && session.error.status === 401
            ? null
            : session.error)
        }
      />
    );
  async function logout() {
    try {
      await request(
        "/session",
        { method: "DELETE" },
        session.data ?? undefined,
      );
      client.clear();
      window.location.assign("/");
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        client.clear();
        window.location.assign("/");
      } else setLogoutError(error);
    }
  }
  return (
    <div className="workbench">
      <a className="skip-link" href="#content">
        跳到主内容
      </a>
      <aside className="navigation">
        <Link className="brand" to="/">
          <Workflow size={27} aria-hidden="true" />
          <span>
            放款审核蜂群<small>奔向AGI</small>
          </span>
        </Link>
        <nav aria-label="主导航">
          <NavLink to="/" end>
            <FileSearch size={19} aria-hidden="true" />
            审核工作台
          </NavLink>
          <NavLink to="/evaluations">
            <BarChart3 size={19} aria-hidden="true" />
            评测记录
          </NavLink>
        </nav>
        <div className="nav-foot">
          <ShieldCheck size={19} aria-hidden="true" />
          <p>
            基于原文证据审核
            <br />
            关键操作由审核员确认
          </p>
        </div>
      </aside>
      <div className="content-shell">
        <header className="topbar">
          <span>对公放款审核</span>
          <div>
            <span className={health.data?.runtime === "test_injected" ? "sample-label execution-marker" : "sample-label"}>{health.data?.runtime === "test_injected" ? "脚本演示 · 模型未运行" : "合成材料演示"}</span>
            <button onClick={logout}>
              <LogOut size={16} aria-hidden="true" />
              退出
            </button>
          </div>
        </header>
        <main id="content">
          <ErrorNotice error={logoutError} />
          <Routes>
            <Route
              path="/"
              element={<Home session={session.data} health={health.data} />}
            />
            <Route
              path="/runs/:runId"
              element={<RunPage session={session.data} />}
            />
            <Route path="/evaluations" element={<Evaluations />} />
            <Route path="/runs/:runId/replay" element={<ReplayPage />} />
            <Route
              path="*"
              element={
                <section className="page">
                  <h1>页面不存在</h1>
                  <Link to="/">返回审核工作台</Link>
                </section>
              }
            />
          </Routes>
        </main>
      </div>
    </div>
  );
}

function Login({ health, error }: { health?: Health; error: unknown }) {
  const [password, setPassword] = useState("");
  const client = useQueryClient();
  const login = useMutation({
    mutationFn: () =>
      request<Session>("/session", {
        method: "POST",
        body: JSON.stringify({ password }),
      }),
    onSuccess: (value) => {
      setPassword("");
      client.setQueryData(["session-v2"], value);
    },
  });
  return (
    <main className="login-shell">
      <section className="login-panel">
        <div className="login-brand">
          <Workflow size={32} aria-hidden="true" />
          <span>奔向AGI</span>
        </div>
        <h1>放款审核蜂群</h1>
        <p>查看材料依据，跟踪六角色协作，完成放款前审核。</p>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            login.mutate();
          }}
        >
          <label htmlFor="password">访问口令</label>
          <input
            id="password"
            autoComplete="current-password"
            type="password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          <ErrorNotice error={error ?? login.error} />
          {health && !health.access_configured && (
            <p className="notice">服务尚未设置访问口令，请联系演示负责人。</p>
          )}
          <button
            className="primary"
            disabled={
              !password ||
              login.isPending ||
              health?.access_configured === false
            }
          >
            {login.isPending ? "正在验证…" : "进入审核工作台"}
            <ArrowRight size={17} aria-hidden="true" />
          </button>
        </form>
        <small>演示使用合成材料。每次审核保留证据与操作记录。</small>
      </section>
    </main>
  );
}
