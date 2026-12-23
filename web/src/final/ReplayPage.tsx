import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { Pause, Play, RotateCcw, SkipForward } from "lucide-react";
import { encode, request, roles, time, type Event, type Run } from "./api";
import { Empty, ErrorNotice, Loading } from "./common";
import EventDetails, { eventTitle } from "./EventDetails";

type Recording = {
  run: Run;
  events: Event[];
  readonly: true;
  recorded_at: string;
};

export default function ReplayPage() {
  const { runId = "" } = useParams();
  const recording = useQuery({
    queryKey: ["replay-v2", runId],
    queryFn: () => request<Recording>(`/runs/${encode(runId)}/replay`),
  });
  const [cursor, setCursor] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const total = recording.data?.events.length ?? 0;
  useEffect(() => {
    if (!playing || cursor >= total) {
      setPlaying(false);
      return;
    }
    const timer = window.setTimeout(
      () => setCursor((value) => value + 1),
      1000 / speed,
    );
    return () => window.clearTimeout(timer);
  }, [playing, cursor, total, speed]);
  if (recording.isPending)
    return (
      <div className="page">
        <Loading />
      </div>
    );
  if (!recording.data)
    return (
      <div className="page">
        <Link to="/">返回工作台</Link>
        <ErrorNotice error={recording.error} />
      </div>
    );
  const { run, events } = recording.data;
  const origin =
    run.execution === "test_injected"
      ? "测试注入记录"
      : run.model_executed
        ? "真实运行记录"
        : "未产生模型调用的运行记录";
  const visible = events.slice(0, cursor);
  return (
    <div className="page">
      <Link className="back-link" to="/">
        返回审核工作台
      </Link>
      <div className="page-title">
        <div>
          <h1>{run.source_label} · 记录回放</h1>
          <p>只读展示保存的事件，不启动新审核。</p>
        </div>
      </div>
      <div className="replay-banner" role="status">
        回放：{time(recording.data.recorded_at)} {origin}
      </div>
      <section className="panel replay-controls" aria-label="回放控制">
        <div className="actions">
          <button
            className="primary"
            disabled={!total || cursor >= total}
            onClick={() => setPlaying(!playing)}
          >
            {playing ? (
              <Pause size={16} aria-hidden="true" />
            ) : (
              <Play size={16} aria-hidden="true" />
            )}
            {playing ? "暂停回放" : "播放记录"}
          </button>
          <button
            className="secondary"
            disabled={cursor >= total}
            onClick={() => {
              setPlaying(false);
              setCursor((value) => Math.min(total, value + 1));
            }}
          >
            <SkipForward size={16} aria-hidden="true" />
            下一条
          </button>
          <button
            className="secondary"
            onClick={() => {
              setPlaying(false);
              setCursor(0);
            }}
          >
            <RotateCcw size={16} aria-hidden="true" />
            从头查看
          </button>
          <label>
            回放速度
            <select
              value={speed}
              onChange={(event) => setSpeed(Number(event.target.value))}
            >
              <option value={0.5}>0.5 倍</option>
              <option value={1}>1 倍</option>
              <option value={2}>2 倍</option>
              <option value={5}>5 倍</option>
            </select>
          </label>
        </div>
        <label className="replay-progress">
          已播放 {cursor} / {total} 条
          <input
            type="range"
            min={0}
            max={total}
            value={cursor}
            onChange={(event) => {
              setPlaying(false);
              setCursor(Number(event.target.value));
            }}
          />
        </label>
        <small>
          以每秒一条事件作为 1 倍播放速度；事件上的时间保留原始记录。
        </small>
      </section>
      <section className="role-grid" aria-label="回放角色状态">
        {roles.map(([id, label]) => {
          const observed = visible.filter((event) => event.role === id);
          const latest = observed.at(-1);
          return (
            <article key={id}>
              <h2>{label}</h2>
              <p>{latest ? eventTitle(latest) : "尚未播放到此角色"}</p>
            </article>
          );
        })}
      </section>
      <section className="panel">
        <div className="panel-heading">
          <h2>记录中的协作事件</h2>
          <span>
            {visible.length > 300
              ? "显示最近 300 条；拖动进度可查看前序"
              : `${visible.length} 条`}
          </span>
        </div>
        {visible.length ? (
          <ol className="timeline">
            {visible.slice(-300).map((event) => (
              <li key={event.id}>
                <time>{time(event.at)}</time>
                <div>
                  <strong>{eventTitle(event)}</strong>
                  <small>
                    {roles.find(([id]) => id === event.role)?.[1] ?? "运行服务"}{" "}
                    · {event.kind}
                  </small>
                  <EventDetails event={event} />
                </div>
              </li>
            ))}
          </ol>
        ) : (
          <Empty>点击播放或下一条，查看这次运行保存的事件。</Empty>
        )}
      </section>
    </div>
  );
}
