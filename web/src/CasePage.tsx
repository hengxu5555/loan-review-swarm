import {
  lazy,
  Suspense,
  useEffect,
  useMemo,
  useState,
  type FormEvent,
} from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import {
  ArrowDownToLine,
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCheck,
  ChevronDown,
  FileCheck2,
  FileText,
  Link2,
  ListChecks,
  MessageSquareText,
  Play,
  Radio,
  ShieldCheck,
  SquareArrowOutUpRight,
  Users,
  Workflow,
} from "lucide-react";
import {
  key,
  label,
  money,
  post,
  request,
  time,
  type CaseDetail,
  type DecisionRequest,
  type Finding,
  type Health,
  type List,
  type ReviewReport,
  type UiEvent,
  type CheckSpec,
  type Document,
} from "./api";
import { Badge, Empty, ErrorNotice, Loading, Modal } from "./components/common";
const PdfPreview = lazy(() => import("./components/PdfPreview"));
import { useWorkspace } from "./store";

export default function CasePage({
  capabilities,
  capabilityNotes,
}: {
  capabilities?: Health["capabilities"];
  capabilityNotes?: Health["capability_notes"];
}) {
  const { caseId = "" } = useParams();
  const client = useQueryClient();
  const [mode, setMode] = useState<"pipeline" | "swarm">("pipeline");
  const [liveEvents, setLiveEvents] = useState<UiEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const [decision, setDecision] = useState<Finding | null>(null);
  const [finalizing, setFinalizing] = useState(false);
  const [reportOpen, setReportOpen] = useState(true);
  const {
    evidence,
    documentId,
    selectionVersion,
    selectEvidence,
    filter,
    setFilter,
  } = useWorkspace();
  const detail = useQuery({
    queryKey: ["case", caseId],
    queryFn: () => request<CaseDetail>(`/cases/${key(caseId)}`),
    refetchInterval: 10000,
  });
  const findings = useQuery({
    queryKey: ["findings", caseId],
    queryFn: () =>
      request<List<Finding>>(`/cases/${key(caseId)}/findings?current=true`),
    refetchInterval: 10000,
  });
  const caseData = detail.data?.case;
  const report = useQuery({
    queryKey: ["report", caseId],
    queryFn: () => request<ReviewReport>(`/cases/${key(caseId)}/report`),
    enabled:
      !!caseData &&
      ["awaiting_human", "drafted", "decided"].includes(caseData.status),
    retry: false,
  });
  function refresh() {
    void client.invalidateQueries({ queryKey: ["case", caseId] });
    void client.invalidateQueries({ queryKey: ["findings", caseId] });
    void client.invalidateQueries({ queryKey: ["report", caseId] });
    void client.invalidateQueries({ queryKey: ["cases"] });
  }
  useEffect(() => {
    selectEvidence(null);
    setFilter("all");
    setLiveEvents([]);
    const source = new EventSource(`/api/cases/${key(caseId)}/events`);
    source.onopen = () => setConnected(true);
    source.onerror = () => setConnected(false);
    const receive = (event: MessageEvent<string>) => {
      try {
        const item = JSON.parse(event.data) as UiEvent;
        if (!item.id || item.case_id !== caseId) return;
        setLiveEvents((events) =>
          events.some((existing) => existing.id === item.id)
            ? events
            : [...events, item].slice(-200),
        );
        void client.invalidateQueries({ queryKey: ["case", caseId] });
        void client.invalidateQueries({ queryKey: ["findings", caseId] });
        void client.invalidateQueries({ queryKey: ["report", caseId] });
      } catch {
        /* Heartbeat events have no domain payload. */
      }
    };
    source.onmessage = receive;
    source.addEventListener("event", receive as EventListener);
    return () => source.close();
  }, [caseId, client, selectEvidence, setFilter]);
  const run = useMutation({
    mutationFn: () => post(`/cases/${key(caseId)}/review`, { mode }),
    onSuccess: refresh,
  });
  const complete = useMutation({
    mutationFn: () => post(`/cases/${key(caseId)}/adjudication-complete`),
    onSuccess: refresh,
  });
  const finalize = useMutation({
    mutationFn: () => post(`/cases/${key(caseId)}/finalize`),
    onSuccess: () => {
      setFinalizing(false);
      refresh();
    },
  });
  const events = useMemo(() => {
    const merged = new Map<number, UiEvent>();
    for (const event of [...(detail.data?.events ?? []), ...liveEvents])
      merged.set(event.id, event);
    return [...merged.values()].sort((a, b) => a.id - b.id);
  }, [detail.data?.events, liveEvents]);
  const items = findings.data?.items ?? [];
  const specs = detail.data?.checks ?? [];
  const checkMap = new Map(specs.map((spec) => [spec.check_id, spec]));
  const filtered = items.filter(
    (item) => filter === "all" || item.status === filter,
  );
  const completedChecks = new Set(items.map((item) => item.check_id)).size;
  const needsHuman = items.filter(
    (item) => item.status === "needs_human",
  ).length;
  const failed = items.filter((item) => item.status === "fail").length;
  const passed = items.filter((item) => item.status === "pass").length;
  if (detail.isPending)
    return (
      <div className="page">
        <Loading text="正在载入案件…" />
      </div>
    );
  if (detail.isError || !detail.data || !caseData)
    return (
      <div className="page">
        <Link to="/" className="back-link">
          <ArrowLeft size={14} />
          返回案件列表
        </Link>
        <ErrorNotice error={detail.error} retry={() => void detail.refetch()} />
      </div>
    );
  const canRun = ["extracted", "failed"].includes(caseData.status);
  return (
    <div className="page detail-page">
      <Link to="/" className="back-link">
        <ArrowLeft size={14} />
        案件工作台
      </Link>
      <div className="detail-heading">
        <div>
          <div className="case-heading-line">
            <h1>{caseData.borrower || "未识别借款人"}</h1>
            <Badge value={caseData.status} />
          </div>
          <div className="case-meta">
            <span className="mono">{caseData.case_id}</span>
            <span>
              提款金额 <strong>{money(caseData.amount)}</strong>
            </span>
            <span>审核基准日 {caseData.review_date}</span>
          </div>
        </div>
        <div className="actions">
          <label className="sr-only" htmlFor="review-mode">
            审核模式
          </label>
          <select
            id="review-mode"
            className="mode-select"
            aria-describedby="mode-explanation"
            value={mode}
            onChange={(event) =>
              setMode(event.target.value as "pipeline" | "swarm")
            }
            disabled={!canRun}
          >
            <option value="pipeline">确定性基线</option>
            <option value="swarm" disabled={!capabilities?.swarm}>
              {capabilities?.swarm ? "蜂群协作" : "蜂群协作（当前未启用）"}
            </option>
          </select>
          <button
            className="button primary"
            disabled={!canRun || run.isPending}
            onClick={() => run.mutate()}
          >
            <Play size={15} />
            {caseData.status === "reviewing"
              ? "正在审核…"
              : run.isPending
                ? "正在启动…"
                : "启动审核"}
          </button>
        </div>
      </div>
      <ErrorNotice error={run.error} />
      <div className="mode-notice" id="mode-explanation">
        <Workflow size={15} />
        <span>
          {capabilities?.swarm
            ? "蜂群已具备启动条件，实际能力与质量以运行和评测结果为准。"
            : capabilityNotes?.swarm ||
              "蜂群当前未启用，需要配置模型及运行服务。确定性基线可继续审核，未解决的语义与视觉项交由人工处理。"}
        </span>
      </div>
      {caseData.status === "awaiting_human" && (
        <div className="adjudication-banner">
          <div>
            <Users size={18} />
            <span>
              {needsHuman > 0
                ? `有 ${needsHuman} 项需要你的判断，点击右侧“人工裁决”处理。`
                : "全部人工项已处理，可继续生成审核意见。"}
            </span>
          </div>
          <button
            className="button secondary"
            disabled={needsHuman > 0 || complete.isPending}
            onClick={() => complete.mutate()}
          >
            {complete.isPending ? "正在汇总…" : "裁决完成"}
            <ArrowRight size={15} />
          </button>
        </div>
      )}
      <ErrorNotice error={complete.error} />
      <div className="review-summary">
        <span>
          <ListChecks size={17} />
          <strong>{completedChecks}</strong> / {specs.length} 个检查项
        </span>
        <span className="summary-pass">
          <span className="status-dot" />
          {passed} 通过
        </span>
        <span className="summary-fail">
          <span className="status-dot" />
          {failed} 不符
        </span>
        <span className="summary-pending">
          <span className="status-dot" />
          {needsHuman} 待裁决
        </span>
        <span className="summary-stream">
          <Radio size={13} />
          {connected ? "实时事件已连接" : "连接恢复中 · 自动重试"}
        </span>
      </div>
      <div className="review-grid">
        <TaskBoard events={events} checks={specs} findings={items} />
        <Suspense
          fallback={
            <div className="document-panel panel">
              <Loading text="正在加载材料预览…" />
            </div>
          }
        >
          <PdfPreview
            selectionVersion={selectionVersion}
            selectedDocumentId={documentId}
            caseId={caseId}
            documents={detail.data.documents}
            evidence={evidence}
          />
        </Suspense>
        <section className="findings-panel panel">
          <div className="panel-title">
            <div>
              <ListChecks size={17} />
              <h2>检查结论</h2>
              <span className="count">{items.length}</span>
            </div>
            <select
              aria-label="筛选检查结论"
              value={filter}
              onChange={(event) => setFilter(event.target.value)}
            >
              <option value="all">全部结果</option>
              <option value="needs_human">待裁决</option>
              <option value="fail">不符</option>
              <option value="warn">提示</option>
              <option value="pass">通过</option>
            </select>
          </div>
          <ErrorNotice error={findings.error} />
          <div className="findings-scroll">
            {findings.isPending ? (
              <Loading />
            ) : !filtered.length ? (
              <Empty
                title={items.length ? "没有符合条件的结论" : "等待审核结果"}
                icon={<ListChecks size={28} />}
              >
                {items.length
                  ? "调整筛选查看其他结论。"
                  : "启动审核后，检查结果和证据将在此逐项显示。"}
              </Empty>
            ) : (
              [
                "G1_approval",
                "G2_completeness",
                "G3_contract",
                "G4_payment",
                "G5_dates",
                "other",
              ].map((group) => {
                const groupItems = filtered.filter(
                  (item) =>
                    (checkMap.get(item.check_id)?.group ?? "other") === group,
                );
                return groupItems.length ? (
                  <div className="finding-group" key={group}>
                    <h3>
                      <span>
                        {group === "other" ? "其他检查" : label(group)}
                      </span>
                      <small>{groupItems.length} 项</small>
                    </h3>
                    {[...new Set(groupItems.map((item) => item.check_id))].map(
                      (checkId) => (
                        <FindingCheck
                          documents={detail.data!.documents}
                          title={checkMap.get(checkId)?.name}
                          key={checkId}
                          items={groupItems.filter(
                            (item) => item.check_id === checkId,
                          )}
                          onDecision={setDecision}
                          canDecide={caseData.status === "awaiting_human"}
                        />
                      ),
                    )}
                  </div>
                ) : null;
              })
            )}
          </div>
        </section>
      </div>
      <section className="panel report-panel">
        <button
          className="report-toggle"
          onClick={() => setReportOpen(!reportOpen)}
          aria-expanded={reportOpen}
        >
          <div>
            <FileCheck2 size={18} />
            <h2>放款审核意见书</h2>
            {report.data && <Badge value={report.data.verdict} />}
          </div>
          <ChevronDown size={18} className={reportOpen ? "rotated" : ""} />
        </button>
        {reportOpen && (
          <div className="report-content">
            {report.data ? (
              <>
                <div className="report-summary">
                  <div>
                    <span className="section-label">审核摘要</span>
                    <p>{report.data.summary}</p>
                  </div>
                  <div className="report-actions">
                    <button
                      className="button secondary"
                      onClick={() => downloadReport(report.data!)}
                    >
                      <ArrowDownToLine size={15} />
                      导出意见书
                    </button>
                    <button
                      className="button primary"
                      disabled={caseData.status !== "drafted" || needsHuman > 0}
                      onClick={() => setFinalizing(true)}
                    >
                      <CheckCheck size={16} />
                      {caseData.status === "decided"
                        ? "已确认定稿"
                        : "确认定稿"}
                    </button>
                  </div>
                </div>
                <div className="report-detail-grid">
                  <div>
                    <h3>问题清单</h3>
                    {report.data.findings.filter((item) =>
                      ["fail", "warn", "needs_human"].includes(item.status),
                    ).length ? (
                      <ul>
                        {report.data.findings
                          .filter((item) =>
                            ["fail", "warn", "needs_human"].includes(
                              item.status,
                            ),
                          )
                          .map((item) => (
                            <li key={item.finding_id}>
                              <Badge value={item.status} />
                              <span>
                                {item.title}：{item.message}
                              </span>
                            </li>
                          ))}
                      </ul>
                    ) : (
                      <p className="muted">当前结论没有待处理问题。</p>
                    )}
                  </div>
                  <div>
                    <h3>待补材料</h3>
                    {report.data.missing_docs.length ? (
                      <ul>
                        {report.data.missing_docs.map((item, index) => (
                          <li key={`${item.check_id}-${index}`}>
                            <FileText size={14} />
                            <span>
                              {label(item.doc_type)} · {item.reason}
                            </span>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="muted">当前意见书未列出待补材料。</p>
                    )}
                    <p className="report-footnote">
                      {label(report.data.orchestration)} · 生成于{" "}
                      {time(report.data.generated_at)}
                    </p>
                  </div>
                </div>
              </>
            ) : report.isPending && caseData.status !== "extracted" ? (
              <Loading text="正在汇总意见书…" />
            ) : (
              <Empty title="审核完成后生成意见书">
                最终结论依据规则结果和人工裁决推导。
              </Empty>
            )}
            {["drafted", "decided"].includes(caseData.status) && (
              <ErrorNotice error={report.error} />
            )}
          </div>
        )}
      </section>
      {decision && (
        <DecisionModal
          finding={decision}
          document={detail.data.documents.find((doc) =>
            decision.subject_key.startsWith(doc.doc_id + ":"),
          )}
          spec={checkMap.get(decision.check_id)}
          onClose={() => setDecision(null)}
          onSuccess={() => {
            setDecision(null);
            refresh();
            void client.invalidateQueries({ queryKey: ["policies"] });
          }}
        />
      )}
      {finalizing && (
        <Modal title="确认审核意见书定稿" onClose={() => setFinalizing(false)}>
          <div className="form">
            <p className="form-intro">
              案件 <strong>{caseData.case_id}</strong> 的最终意见为{" "}
              <strong>{report.data ? label(report.data.verdict) : "—"}</strong>
              。确认后将归档审核结论，并登记本笔业务引用的发票。
            </p>
            <ErrorNotice error={finalize.error} />
            <div className="modal-actions">
              <button
                className="button secondary"
                onClick={() => setFinalizing(false)}
              >
                返回检查
              </button>
              <button
                className="button primary"
                disabled={finalize.isPending}
                onClick={() => finalize.mutate()}
              >
                <ShieldCheck size={16} />
                {finalize.isPending ? "正在定稿…" : "确认定稿"}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
function TaskBoard({
  events,
  checks,
  findings,
}: {
  events: UiEvent[];
  checks: CheckSpec[];
  findings: Finding[];
}) {
  const groups = [
    "G1_approval",
    "G2_completeness",
    "G3_contract",
    "G4_payment",
    "G5_dates",
  ];
  return (
    <aside className="task-panel panel">
      <div className="panel-title">
        <div>
          <Workflow size={17} />
          <h2>审核进程</h2>
        </div>
        <span className="live-label">
          <span className="connection-dot" />
          实况
        </span>
      </div>
      <div className="task-list">
        {groups.map((group, index) => {
          const ids = checks
            .filter((check) => check.group === group)
            .map((check) => check.check_id);
          const done = ids.filter((id) =>
            findings.some((item) => item.check_id === id),
          ).length;
          const full = done === ids.length && ids.length > 0;
          return (
            <div className={`task-card ${full ? "complete" : ""}`} key={group}>
              <span className="task-number">
                {full ? (
                  <Check size={13} />
                ) : (
                  String(index + 1).padStart(2, "0")
                )}
              </span>
              <div>
                <strong>{label(group)}</strong>
                <p>
                  {full ? "核验完成" : done ? "核验中" : "等待核验"}
                  <span>
                    {done}/{ids.length}
                  </span>
                </p>
              </div>
            </div>
          );
        })}
      </div>
      <div className="event-title">
        <MessageSquareText size={15} />
        <h3>协作事件</h3>
        <span>{events.length}</span>
      </div>
      <div className="event-list" aria-live="polite">
        {events.length ? (
          [...events].reverse().map((event) => (
            <article className={`event event-${event.severity}`} key={event.id}>
              <span className="event-dot" />
              <div>
                <time>
                  {new Date(event.ts).toLocaleTimeString("zh-CN", {
                    hour: "2-digit",
                    minute: "2-digit",
                    second: "2-digit",
                    hour12: false,
                  })}
                </time>
                <p>{displayTitle(event.title)}</p>
                <small>{event.member ? label(event.member) : "审核引擎"}</small>
              </div>
            </article>
          ))
        ) : (
          <div className="event-empty">启动审核后，显示实际执行事件。</div>
        )}
      </div>
    </aside>
  );
}
function FindingCheck({
  items,
  onDecision,
  canDecide,
  documents,
  title,
}: {
  items: Finding[];
  onDecision: (finding: Finding) => void;
  canDecide: boolean;
  documents: Document[];
  title?: string;
}) {
  const evidence = useWorkspace((state) => state.evidence);
  const cards = items.map((item) => (
    <FindingCard
      document={documents.find((doc) =>
        item.subject_key.startsWith(doc.doc_id + ":"),
      )}
      key={item.finding_id}
      finding={item}
      active={
        !!evidence &&
        item.evidence.some(
          (point) =>
            point.doc_id === evidence.doc_id &&
            point.page === evidence.page &&
            point.text === evidence.text,
        )
      }
      onDecision={() => onDecision(item)}
      canDecide={canDecide}
    />
  ));
  if (items.length === 1) return cards[0];
  const urgent = items.filter((item) => item.status === "needs_human").length;
  const failures = items.filter((item) => item.status === "fail").length;
  return (
    <details className="check-bundle">
      <summary>
        <div>
          <span className="mono">{items[0].check_id}</span>
          <strong>{title ?? displayTitle(items[0].title)}</strong>
        </div>
        <span>
          {urgent
            ? `${urgent} 待裁决`
            : failures
              ? `${failures} 不符`
              : `${items.length} 条结果`}
        </span>
        <ChevronDown size={13} />
      </summary>
      <div className="check-bundle-content">{cards}</div>
    </details>
  );
}
function FindingCard({
  finding,
  active,
  onDecision,
  canDecide,
  document,
}: {
  finding: Finding;
  active: boolean;
  onDecision: () => void;
  canDecide: boolean;
  document?: Document;
}) {
  const select = useWorkspace((state) => state.selectEvidence);
  const selectDocument = useWorkspace((state) => state.selectDocument);
  return (
    <article className={`finding-card ${active ? "selected" : ""}`}>
      <div className="finding-top">
        <Badge value={finding.status} />
        <span className={`severity severity-${finding.severity}`}>
          {label(finding.severity)}
        </span>
        <span className="check-id">{finding.check_id}</span>
      </div>
      <h4>{displayTitle(finding.title)}</h4>
      {document && (
        <button
          className="material-context"
          onClick={() => selectDocument(document.doc_id)}
        >
          <FileText size={12} />
          {label(document.doc_type)} · 查看待核材料
        </button>
      )}
      <p>{finding.message}</p>
      {finding.expected && (
        <div className="finding-expected">
          <span>应有</span>
          {finding.expected}
        </div>
      )}
      {finding.actual && finding.actual !== "None" && (
        <div className="finding-expected">
          <span>实际</span>
          {finding.actual}
        </div>
      )}
      {finding.evidence.length > 0 && (
        <div className="evidence-links">
          {finding.evidence.map((point, index) => (
            <button
              key={`${point.doc_id}-${point.page}-${index}`}
              onClick={() => select(point)}
              title={point.text}
            >
              <Link2 size={12} />
              证据 {index + 1} · 第 {point.page} 页
              <SquareArrowOutUpRight size={11} />
            </button>
          ))}
        </div>
      )}
      {finding.annotations.length > 0 && (
        <details className="annotations">
          <summary>调查说明（{finding.annotations.length}）</summary>
          {finding.annotations.map((note, index) => (
            <p key={index}>
              <strong>{note.author}</strong> {note.text}
            </p>
          ))}
        </details>
      )}
      {finding.policy_refs.length > 0 && (
        <div className="policy-refs">
          {finding.policy_refs.map((ref) => (
            <Link to="/policies" key={ref}>
              <ShieldCheck size={11} />
              {ref}
            </Link>
          ))}
        </div>
      )}
      <div className="finding-footer">
        <span>
          {label(finding.producer.kind)}
          {finding.confidence != null &&
            ` · 置信度 ${Math.round(finding.confidence * 100)}%`}
        </span>
        {finding.status === "needs_human" && canDecide && (
          <button onClick={onDecision}>
            人工裁决
            <ArrowRight size={12} />
          </button>
        )}
      </div>
    </article>
  );
}
function DecisionModal({
  finding,
  spec,
  onClose,
  onSuccess,
  document,
}: {
  finding: Finding;
  spec?: CheckSpec;
  onClose: () => void;
  onSuccess: () => void;
  document?: Document;
}) {
  const [action, setAction] =
    useState<DecisionRequest["action"]>("OVERRIDE_FAIL");
  const [comment, setComment] = useState("");
  const [reviewer, setReviewer] = useState("演示审核员");
  const [promote, setPromote] = useState(false);
  const mutation = useMutation({
    mutationFn: () =>
      post(`/findings/${key(finding.finding_id)}/decisions`, {
        reviewer: reviewer.trim(),
        action,
        comment: comment.trim(),
        promote_to_policy: promote && !!spec?.policy_eligible,
      } satisfies DecisionRequest),
    onSuccess,
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    mutation.mutate();
  }
  return (
    <Modal title="人工裁决" onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <div className="decision-context">
          <Badge value={finding.status} />
          <span className="mono">{finding.check_id}</span>
          <h3>{displayTitle(finding.title)}</h3>
          {document && (
            <p>
              关联材料：{label(document.doc_type)} · {document.file_name}
            </p>
          )}
          <p>{finding.message}</p>
        </div>
        <label>
          裁决动作
          <select
            value={action}
            onChange={(event) =>
              setAction(event.target.value as DecisionRequest["action"])
            }
          >
            <option value="OVERRIDE_FAIL">判定不符</option>
            <option value="OVERRIDE_PASS">判定通过</option>
            <option value="REQUEST_DOCS">要求补充材料</option>
          </select>
        </label>
        <label>
          裁决理由 <span className="required">*</span>
          <textarea
            autoFocus
            required
            minLength={2}
            maxLength={2000}
            rows={4}
            placeholder="请说明判断依据，以及核验过的原文证据。"
            value={comment}
            onChange={(event) => setComment(event.target.value)}
          />
        </label>
        <label>
          审核员
          <input
            required
            value={reviewer}
            onChange={(event) => setReviewer(event.target.value)}
          />
        </label>
        <label className="checkbox-label">
          <input
            type="checkbox"
            checked={promote}
            disabled={!spec?.policy_eligible}
            onChange={(event) => setPromote(event.target.checked)}
          />
          <span>
            沉淀为审核口径草案
            <small>
              {spec?.policy_eligible
                ? "草案经干跑验证与人工审批后生效。"
                : "此检查项不允许通过审核口径放宽。"}
            </small>
          </span>
        </label>
        <ErrorNotice error={mutation.error} />
        <div className="modal-actions">
          <button type="button" className="button secondary" onClick={onClose}>
            取消
          </button>
          <button
            className="button primary"
            disabled={
              mutation.isPending ||
              comment.trim().length < 2 ||
              !reviewer.trim()
            }
          >
            {mutation.isPending ? "正在提交…" : "提交裁决"}
            <ArrowRight size={15} />
          </button>
        </div>
      </form>
    </Modal>
  );
}
function downloadReport(report: ReviewReport) {
  const blob = new Blob([report.markdown || JSON.stringify(report, null, 2)], {
    type: "text/markdown;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const element = document.createElement("a");
  element.href = url;
  element.download = `${report.case_id}-审核意见书.md`;
  element.click();
  URL.revokeObjectURL(url);
}

function displayTitle(title: string) {
  return title
    .replaceAll("borrower_seal", "借款人公章")
    .replaceAll("legal_rep_signature", "法定代表人签名")
    .replaceAll("counterparty_seal", "对方签章");
}
