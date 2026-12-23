import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Download, RefreshCw, Send, Square } from "lucide-react";
import {
  apiPath,
  encode,
  post,
  request,
  roles,
  statusLabel,
  time,
  type Confirmation,
  type Event,
  type Evidence,
  type Finding,
  type List,
  type Report,
  type Run,
  type RunDetail,
  type Session,
} from "./api";
import { Badge, Empty, ErrorNotice, Loading } from "./common";
import EvidencePanel from "./EvidencePanel";
import {
  ConfirmDialog,
  DecisionForm,
  PendingConfirmation,
} from "./ReviewPanel";
import AssetsPanel from "./AssetsPanel";
import EventDetails, { eventTitle } from "./EventDetails";

function useEvents(runId: string) {
  const [events, setEvents] = useState<Event[]>([]);
  const [connected, setConnected] = useState(false);
  const client = useQueryClient();
  useEffect(() => {
    setEvents([]);
    const stream = new EventSource(apiPath(`/runs/${encode(runId)}/events`));
    stream.onopen = () => setConnected(true);
    stream.onerror = () => setConnected(false);
    const update = (message: MessageEvent<string>) => {
      try {
        const event = JSON.parse(message.data) as Event;
        if (!Number.isInteger(event.id) || typeof event.kind !== "string")
          return;
        setEvents((current) =>
          current.some((item) => item.id === event.id)
            ? current
            : [...current, event],
        );
        void client.invalidateQueries({ queryKey: ["run-v2", runId] });
        void client.invalidateQueries({ queryKey: ["findings-v2", runId] });
      } catch {
        setConnected(false);
      }
    };
    stream.addEventListener("update", update as EventListener);
    return () => {
      stream.close();
      setConnected(false);
    };
  }, [runId, client]);
  return { events, connected };
}

export default function RunPage({ session }: { session: Session }) {
  const { runId = "" } = useParams();
  const client = useQueryClient();
  const navigate = useNavigate();
  const root = `/runs/${encode(runId)}`;
  const [tab, setTab] = useState("review");
  const [selected, setSelected] = useState<Evidence | null>(null);
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  const [message, setMessage] = useState("");
  const [timelineFilter, setTimelineFilter] = useState("all");
  const [eventLimit, setEventLimit] = useState(300);
  const detail = useQuery({
    queryKey: ["run-v2", runId],
    queryFn: () => request<RunDetail>(root),
    refetchInterval: 3000,
  });
  const findings = useQuery({
    queryKey: ["findings-v2", runId],
    queryFn: () => request<List<Finding>>(`${root}/findings`),
    refetchInterval: 5000,
  });
  const { events, connected } = useEvents(runId);
  const timelineEvents = events.filter(event => timelineFilter === "all" || (
    timelineFilter === "fields" ? String(event.data.tool_name ?? "").includes("fields_submit") :
    timelineFilter === "review" ? /confirmation|human|report/.test(event.kind + String(event.data.tool_name ?? "")) :
    /revision|review|challeng|verif|supplement/.test(event.kind) || ["P3", "P4"].includes(String(event.data.protocol))
  ));
  const cancel = useMutation({
    mutationFn: () => post(`${root}/cancel`, {}, session),
    onSuccess: () =>
      void client.invalidateQueries({ queryKey: ["run-v2", runId] }),
  });
  const retry = useMutation({
    mutationFn: () => post<Run>(`${root}/retry`, {}, session),
    onSuccess: (run) => navigate(`/runs/${run.id}`),
  });
  const resume = useMutation({
    mutationFn: () => post<Run>(`${root}/resume`, {}, session),
    retry: false,
    onSuccess: (run) => {
      client.setQueryData<RunDetail>(["run-v2", runId], (current) =>
        current ? { ...current, run } : current,
      );
      void client.invalidateQueries({ queryKey: ["run-v2", runId] });
      void client.invalidateQueries({ queryKey: ["runs-v2"] });
    },
  });
  const reply = useMutation({
    mutationFn: () => post(`${root}/messages`, { message }, session),
    onSuccess: () => setMessage(""),
  });
  const reset = useMutation({
    mutationFn: () => post(`${root}/reset`, {}, session),
    onSuccess: () => {
      client.removeQueries({ queryKey: ["run-v2", runId] });
      void client.invalidateQueries({ queryKey: ["runs-v2"] });
      navigate("/");
    },
  });
  if (detail.isPending)
    return (
      <div className="page">
        <Loading />
      </div>
    );
  if (!detail.data)
    return (
      <div className="page">
        <Link to="/">返回工作台</Link>
        <ErrorNotice error={detail.error} />
      </div>
    );
  const run = detail.data.run;
  const items = findings.data?.items ?? [];
  const active =
    run.execution_active ??
    ["queued", "running", "awaiting_human"].includes(run.status);
  const canResume =
    !active && run.status === "failed" && run.resume_available === true;
  return (
    <div className="page run-page">
      <Link className="back-link" to="/">
        <ArrowLeft size={16} aria-hidden="true" />
        审核工作台
      </Link>
      <div className="page-title">
        <div>
          <h1>{run.source_label}</h1>
          <p>
            {run.mode === "team" ? "六角色团队" : "SwarmFlow 固定编排"}{" "}
            <span className="run-identifier">
              {run.case_id ?? run.id.slice(0, 12)}
            </span>
          </p>
        </div>
        <div className="actions">
          <Badge value={run.status} />
          {!active && (
            <Link className="secondary" to={`${root}/replay`}>
              记录回放
            </Link>
          )}
          {canResume && (
            <button
              className="primary"
              disabled={resume.isPending || retry.isPending}
              onClick={() => resume.mutate()}
            >
              <RefreshCw size={16} aria-hidden="true" />
              从已有成果续跑
            </button>
          )}
          {active ? (
            <button
              className="secondary"
              disabled={cancel.isPending}
              onClick={() => cancel.mutate()}
            >
              <Square size={14} aria-hidden="true" />
              停止运行
            </button>
          ) : (
            <button
              className="secondary"
              disabled={retry.isPending || resume.isPending}
              onClick={() => retry.mutate()}
            >
              <RefreshCw size={16} aria-hidden="true" />
              新建重试
            </button>
          )}
        </div>
      </div>
      <div className="execution-strip">
        <strong>
          {run.execution === "test_injected"
            ? "测试注入运行"
            : active
              ? "实时运行"
              : "运行记录"}
        </strong>
        <span>
          {run.model_executed ? "已记录模型调用" : "尚未记录模型调用"}
        </span>
        <span>
          {run.usage_status === "unknown" ||
          (run.model_executed && run.tokens_in + run.tokens_out === 0)
            ? "token 用量未完整记录"
            : `输入 ${run.tokens_in.toLocaleString()} / 输出 ${run.tokens_out.toLocaleString()} tokens`}
        </span>
        <span className={connected ? "connected" : "disconnected"}>
          {connected ? "事件流已连接" : "正在恢复事件连接"}
        </span>
      </div>
      {run.queue_position != null && (
        <p className="notice">
          当前排队第 {run.queue_position} 位。最多同时执行 2 笔审核。
        </p>
      )}
      {run.message && (
        <p className={run.status === "failed" ? "error-notice" : "notice"}>
          {run.message}
        </p>
      )}
      {!active && run.status === "failed" && run.resume_reason && (
        <p className="notice">{run.resume_reason}</p>
      )}
      <ErrorNotice error={cancel.error ?? resume.error ?? retry.error ?? detail.error} />
      <section className="role-grid" aria-label="六角色协作状态">
        {roles.map(([id, name]) => {
          const observed = events.filter((event) => event.role === id);
          const latest = observed.at(-1);
          const calls = observed.filter(
            (event) => event.kind === "tool_call",
          ).length;
          const usage = observed.filter(event => event.kind === "model_call");
          const unique = [...new Map(usage.map(event => [String(event.data.call_id ?? event.id), event])).values()];
          const sum = (key: string) => {
            const values = unique.map(event => event.data[key]).filter((value): value is number => typeof value === "number" && Number.isFinite(value) && value >= 0);
            return values.length ? values.reduce((total, value) => total + value, 0) : null;
          };
          const input = sum("input_tokens"), output = sum("output_tokens");
          return (
            <article key={id} className={latest ? "role-active" : ""}>
              <div>
                <span className="role-dot" />
                <h2>{name}</h2>
              </div>
              <p>{latest ? eventTitle(latest) : "等待运行事件"}</p>
              <small>已接收工具调用 {calls} 次</small>
              <small>{input === null && output === null ? "角色用量未记录" : `输入 ${input ?? "未记录"} / 输出 ${output ?? "未记录"} tokens`}</small>
            </article>
          );
        })}
      </section>
      <nav className="page-tabs" aria-label="审核视图">
        {[
          ["review", "检查与证据"],
          ["timeline", "协作时间线"],
          ["report", "审核意见书"],
          ["assets", "口径与经验"],
        ].map(([id, label]) => (
          <button
            key={id}
            aria-pressed={tab === id}
            className={tab === id ? "active" : ""}
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </nav>
      {detail.data.confirmations.length > 0 && (
        <section aria-label="待确认操作" className="confirmation-list">
          {detail.data.confirmations.map((item) => (
            <PendingConfirmation
              key={item.id}
              item={item}
              onSelect={() => setConfirmation(item)}
            />
          ))}
        </section>
      )}
      {tab === "review" && (
        <div className="review-grid">
          <section className="panel finding-panel">
            <div className="panel-heading">
              <h2>检查结果</h2>
              <span>
                {new Set(items.map((item) => item.check_id)).size} / 20 项已返回
              </span>
            </div>
            <div className="finding-counts">
              {["pass", "fail", "needs_human"].map((status) => (
                <span key={status}>
                  <Badge value={status} />
                  <strong>
                    {items.filter((item) => item.status === status).length}
                  </strong>
                </span>
              ))}
            </div>
            <ErrorNotice error={findings.error} />
            {findings.isPending ? (
              <Loading />
            ) : !items.length ? (
              <Empty>智能体提交事实并执行检查后，结果会显示在这里。</Empty>
            ) : (
              <Findings
                items={items}
                runId={runId}
                session={session}
                onEvidence={setSelected}
                onConfirm={setConfirmation}
              />
            )}
          </section>
          <EvidencePanel runId={runId} selected={selected} />
        </div>
      )}
      {tab === "timeline" && (
        <section className="panel">
          <div className="panel-heading">
            <h2>实时协作时间线</h2>
            <span>显示 {Math.min(timelineEvents.length, eventLimit)} / {timelineEvents.length} 条事件</span>
          </div>
          <label className="finding-filter">时间线筛选<select value={timelineFilter} onChange={event => setTimelineFilter(event.target.value)}><option value="all">全部协作事件</option><option value="fields">字段提交与纠正</option><option value="collaboration">补录与复核</option><option value="review">人工确认与报告</option></select></label>
          {timelineEvents.length > eventLimit && <button className="text-link" onClick={() => setEventLimit(value => value + 300)}>显示更早的事件</button>}
          {timelineEvents.length ? (
            <ol className="timeline">
              {timelineEvents.slice(-eventLimit).map((event) => (
                <li key={event.id}>
                  <time>{time(event.at)}</time>
                  <div>
                    <strong>{eventTitle(event)}</strong>
                    <small>
                      {roles.find(([id]) => id === event.role)?.[1] ??
                        "运行服务"}{" "}
                      · {event.kind}
                    </small>
                    <EventDetails event={event} />
                  </div>
                </li>
              ))}
            </ol>
          ) : (
            <Empty>等待本次运行产生事件。</Empty>
          )}
        </section>
      )}
      {tab === "report" && (
        <ReportPanel
          runId={runId}
          session={session}
          onConfirm={setConfirmation}
        />
      )}
      {tab === "assets" && (
        <AssetsPanel
          runId={runId}
          session={session}
          onConfirm={setConfirmation}
        />
      )}
      {active && run.status !== "queued" && (
        <section className="panel message-panel">
          <h2>给主审的补充说明</h2>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              reply.mutate();
            }}
          >
            <label className="sr-only" htmlFor="message">
              补充说明
            </label>
            <textarea
              id="message"
              required
              maxLength={4000}
              value={message}
              placeholder="补充审核要求，或回复主审的询问…"
              onChange={(event) => setMessage(event.target.value)}
            />
            <button
              className="secondary"
              disabled={!message.trim() || reply.isPending}
            >
              <Send size={16} aria-hidden="true" />
              发送
            </button>
          </form>
          <ErrorNotice error={reply.error} />
        </section>
      )}
      <section className="reset-section">
        <ErrorNotice error={reset.error} />
        <button
          className="secondary"
          disabled={reset.isPending}
          onClick={() => {
            if (
              window.confirm(
                "清理本次演示会停止运行并删除这笔审核的材料副本、记录和意见书，无法恢复。其他审核记录不受影响。确定清理？",
              )
            )
              reset.mutate();
          }}
        >
          清理本次演示
        </button>
      </section>
      {confirmation && (
        <ConfirmDialog
          key={confirmation.id}
          request={confirmation}
          testMode={run.execution === "test_injected"}
          runId={runId}
          session={session}
          onClose={() => setConfirmation(null)}
        />
      )}
    </div>
  );
}

function Findings({
  items,
  runId,
  session,
  onEvidence,
  onConfirm,
}: {
  items: Finding[];
  runId: string;
  session: Session;
  onEvidence: (value: Evidence) => void;
  onConfirm: (value: Confirmation) => void;
}) {
  const [filter, setFilter] = useState("all");
  return (
    <>
      <label className="finding-filter">
        显示
        <select
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
        >
          <option value="all">全部结论</option>
          <option value="needs_human">待人工</option>
          <option value="fail">不符</option>
          <option value="pass">通过</option>
        </select>
      </label>
      <div className="findings">
        {items
          .filter((item) => filter === "all" || item.status === filter)
          .map((item) => (
            <article className="finding" key={item.finding_id}>
              <div className="finding-title">
                <code>{item.check_id}</code>
                <Badge value={item.status} />
              </div>
              <h3>{item.title}</h3>
              <p>{item.message}</p>
              {item.expected && (
                <p className="expected">预期 {item.expected}</p>
              )}
              <div className="evidence-links">
                {item.evidence.map((evidence, index) => (
                  <button
                    className="text-link"
                    key={`${evidence.ref ?? evidence.doc_id}-${index}`}
                    onClick={() => onEvidence(evidence)}
                  >
                    {evidence.ref ??
                      `${evidence.doc_id} 第 ${evidence.page} 页`}
                  </button>
                ))}
              </div>
              {item.policy_refs.length > 0 && (
                <p className="policy-refs">
                  适用口径 {item.policy_refs.join("、")}
                </p>
              )}
              {item.annotations.map((note, i) => (
                <p className="annotation" key={i}>
                  {note.text}
                </p>
              ))}
              {item.status !== "not_applicable" && (
                <DecisionForm
                  finding={item}
                  runId={runId}
                  session={session}
                  onPrepared={onConfirm}
                />
              )}
            </article>
          ))}
      </div>
    </>
  );
}

function ReportPanel({
  runId,
  session,
  onConfirm,
}: {
  runId: string;
  session: Session;
  onConfirm: (value: Confirmation) => void;
}) {
  const root = `/runs/${encode(runId)}`;
  const report = useQuery({
    queryKey: ["report-v2", runId],
    queryFn: () => request<Report>(`${root}/report`),
    refetchInterval: 5000,
  });
  const prepare = useMutation({
    mutationFn: () =>
      post<Confirmation>(
        `${root}/actions`,
        { tool: "report_finalize", arguments: {} },
        session,
      ),
    onSuccess: onConfirm,
  });
  const client = useQueryClient();
  const [summary, setSummary] = useState("");
  const [dirty, setDirty] = useState(false);
  const [baseRevision, setBaseRevision] = useState<string | null | undefined>();
  const [refreshStale, setRefreshStale] = useState(false);
  useEffect(() => {
    if (!dirty && report.data) {
      setSummary(report.data.report?.summary ?? "");
      setBaseRevision(report.data.revision);
    }
  }, [report.data, dirty]);
  const save = useMutation({
    mutationFn: () => post<Report>(`${root}/report`, {
      summary, ...(baseRevision ? { expected_revision: baseRevision } : {}), refresh_stale: refreshStale,
    }, session),
    onSuccess: (value) => {
      setDirty(false);
      setSummary(value.report?.summary ?? "");
      setBaseRevision(value.revision);
      client.setQueryData(["report-v2", runId], value);
      void client.invalidateQueries({ queryKey: ["run-v2", runId] });
      void client.invalidateQueries({ queryKey: ["findings-v2", runId] });
    },
  });
  const top = useRef<HTMLDivElement>(null);
  return (
    <section className="panel report-panel" ref={top}>
      <div className="panel-heading">
        <h2>审核意见书</h2>
        {report.data?.available && <Badge value={report.data.status} />}
      </div>
      <ErrorNotice error={report.error ?? prepare.error ?? save.error} />
      {!report.isPending && report.data?.status !== "finalized" && <form className="report-editor" onSubmit={event => { event.preventDefault(); save.mutate(); }}>
        <label htmlFor="report-summary">人工审核摘要</label>
        <textarea id="report-summary" maxLength={600} rows={4} value={summary} onChange={event => { setSummary(event.target.value); setDirty(true); save.reset(); }} />
        <p className="form-hint">摘要只补充审核说明；检查结论、缺件和证据由已登记事实与裁决生成。{summary.length} / 600 字</p>
        <label className="checkbox"><input type="checkbox" checked={refreshStale} onChange={event => setRefreshStale(event.target.checked)} />同时刷新受影响的检查</label>
        <p className="form-hint">材料或裁决变动后可勾选刷新。涉及语义检查时会使用已显式启用的判定模型；未启用时保留需人工项。</p>
        <div className="actions">
          <button className="secondary" disabled={save.isPending}>{save.isPending ? "正在生成草稿…" : report.data?.available ? "保存并重新生成草稿" : "生成意见书草稿"}</button>
          {dirty && <button type="button" className="text-link" onClick={() => { setDirty(false); void report.refetch(); }}>放弃编辑并载入最新版本</button>}
        </div>
        {save.isSuccess && !dirty && <p role="status" className="success-notice">草稿已保存；定稿仍需单独核对确认。</p>}
      </form>}
      {report.isPending ? (
        <Loading />
      ) : !report.data?.available ? (
        <Empty>检查覆盖齐备后可生成草稿。缺少材料或检查时，服务会明确拒绝，不会生成虚构结论。</Empty>
      ) : (
        <>
          <h3 className="report-verdict">
            {statusLabel[report.data.report?.verdict ?? ""] ??
              report.data.report?.verdict}
          </h3>
          <p>{report.data.report?.summary}</p>
          <div className="actions">
            {report.data.html_url && (
              <a
                className="secondary"
                href={report.data.html_url}
                target="_blank"
                rel="noreferrer"
              >
                <Download size={16} aria-hidden="true" />
                HTML 意见书
              </a>
            )}
            {report.data.markdown_url && (
              <a className="secondary" href={report.data.markdown_url} download>
                <Download size={16} aria-hidden="true" />
                Markdown 意见书
              </a>
            )}
            {report.data.status !== "finalized" && (
              <button
                className="primary"
                disabled={prepare.isPending || dirty || save.isPending}
                onClick={() => prepare.mutate()}
              >
                核对并确认定稿
              </button>
            )}
          </div>
          <pre className="report-body">{report.data.report?.markdown}</pre>
        </>
      )}
    </section>
  );
}
