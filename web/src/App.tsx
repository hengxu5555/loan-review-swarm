import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { NavLink, Route, Routes, Link, useNavigate } from "react-router-dom";
import {
  ArrowDownToLine,
  ArrowRight,
  BookOpen,
  Boxes,
  ChevronRight,
  CircleHelp,
  FileCheck2,
  Files,
  FlaskConical,
  Layers3,
  Plus,
  Search,
  ShieldCheck,
  Upload,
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
  type CaseSummary,
  type Health,
  type List,
  type Sample,
  type EvalReport,
} from "./api";
import { Badge, Empty, ErrorNotice, Loading, Modal } from "./components/common";
import CasePage from "./CasePage";
import PoliciesPage from "./PoliciesPage";
import SkillsPage from "./SkillsPage";
import Capabilities from "./components/Capabilities";

export default function App() {
  const [capabilitiesOpen, setCapabilitiesOpen] = useState(false);
  const health = useQuery({
    queryKey: ["health"],
    queryFn: () => request<Health>("/health"),
    refetchInterval: 30000,
  });
  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        跳至主要内容
      </a>
      {capabilitiesOpen && (
        <Modal
          title="运行能力与实测边界"
          onClose={() => setCapabilitiesOpen(false)}
        >
          <Capabilities />
        </Modal>
      )}
      <aside className="sidebar">
        <Link to="/" className="brand" aria-label="放款审核蜂群首页">
          <span className="brand-mark">
            <Layers3 size={26} strokeWidth={1.6} />
          </span>
          <span>
            放款审核蜂群<small>LOAN REVIEW SWARM</small>
          </span>
        </Link>
        <div className="workspace-label">审核工作空间</div>
        <nav aria-label="主导航">
          <NavLink to="/" end aria-label="案件工作台" title="案件工作台">
            <Files size={19} />
            <span>案件工作台</span>
          </NavLink>
          <NavLink to="/policies" aria-label="审核口径库" title="审核口径库">
            <ShieldCheck size={19} />
            <span>审核口径库</span>
          </NavLink>
          <NavLink to="/skills" aria-label="协作方法库" title="协作方法库">
            <BookOpen size={19} />
            <span>协作方法库</span>
          </NavLink>
          <NavLink to="/evals" aria-label="评测看板" title="评测看板">
            <FlaskConical size={19} />
            <span>评测看板</span>
          </NavLink>
        </nav>
        <div className="sidebar-note">
          <Workflow size={20} />
          <strong>规则判 · 模型查 · 人裁决</strong>
          <p>每个结论，都有原文依据。</p>
        </div>
        <div className="sidebar-bottom">
          <span
            className={`connection-dot ${health.isError ? "offline" : ""}`}
          />
          <span>
            {health.isError
              ? "本地服务未连接"
              : health.isPending
                ? "正在连接服务"
                : "本地演示环境"}
            <small>仅使用合成业务数据</small>
          </span>
          <span className="version">v0.1</span>
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar">
          <div>
            <span className="topbar-product">对公信贷 / 放款审核</span>
            <ChevronRight size={14} />
            <span>审核工作台</span>
          </div>
          <div className="topbar-meta">
            <button
              className="capability-trigger"
              onClick={() => setCapabilitiesOpen(true)}
            >
              <CircleHelp size={15} />
              运行能力
            </button>
            <span className="demo-tag">模拟数据</span>
            <span className="local-tag">
              <span className="connection-dot" />
              本地运行
            </span>
            <span className="user-avatar">审</span>
            <span>演示审核员</span>
          </div>
        </header>
        <main id="main-content">
          <Routes>
            <Route path="/" element={<CasesPage />} />
            <Route
              path="/cases/:caseId"
              element={
                <CasePage
                  capabilities={health.data?.capabilities}
                  capabilityNotes={health.data?.capability_notes}
                />
              }
            />
            <Route path="/policies" element={<PoliciesPage />} />
            <Route path="/skills" element={<SkillsPage />} />
            <Route path="/evals" element={<EvalsPage />} />
            <Route
              path="*"
              element={
                <Empty title="页面不存在">
                  <Link to="/">返回案件工作台</Link>
                </Empty>
              }
            />
          </Routes>
        </main>
        <footer className="app-footer">
          <ShieldCheck size={13} />
          <span>所有审核结论均应由审核员确认 · 本系统为合成数据演示</span>
          <span>证据可追溯 · 决策可审计</span>
        </footer>
      </div>
    </div>
  );
}
function CasesPage() {
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("all");
  const [create, setCreate] = useState<"sample" | "upload" | null>(null);
  const cases = useQuery({
    queryKey: ["cases"],
    queryFn: () => request<List<CaseSummary>>("/cases"),
    refetchInterval: 10000,
  });
  const items = cases.data?.items ?? [];
  const filtered = items.filter(
    (item) =>
      (status === "all" ||
        (status === "pending"
          ? item.pending_count > 0
          : item.status === status)) &&
      `${item.case_id} ${item.borrower}`
        .toLowerCase()
        .includes(query.toLowerCase()),
  );
  const pending = items.reduce((total, item) => total + item.pending_count, 0);
  const awaiting = items.filter((item) => item.status === "drafted").length;
  const done = items.filter((item) => item.status === "decided").length;
  return (
    <div className="page">
      <div className="page-heading">
        <div>
          <div className="eyebrow">REVIEW WORKBENCH</div>
          <h1>案件工作台</h1>
          <p>从材料核验到人工裁决，掌握每一笔放款审核。</p>
        </div>
        <div className="actions">
          <button
            className="button secondary"
            onClick={() => setCreate("sample")}
          >
            <Boxes size={16} />
            载入样例
          </button>
          <button
            className="button primary"
            onClick={() => setCreate("upload")}
          >
            <Plus size={17} />
            新建审核
          </button>
        </div>
      </div>
      <div className="stat-grid">
        <Stat
          label="全部案件"
          value={items.length}
          suffix="笔"
          icon={<Files size={20} />}
          note="已导入的审核案件"
        />
        <Stat
          label="待人工裁决"
          value={pending}
          suffix="项"
          icon={<CircleHelp size={20} />}
          note="需要审核员补充判断"
          tone="amber"
        />
        <Stat
          label="待确认定稿"
          value={awaiting}
          suffix="笔"
          icon={<FileCheck2 size={20} />}
          note="意见书已生成"
          tone="teal"
        />
        <Stat
          label="已完成审核"
          value={done}
          suffix="笔"
          icon={<ShieldCheck size={20} />}
          note="已确认最终意见"
        />
      </div>
      <section className="panel cases-panel">
        <div className="list-toolbar">
          <div className="tabs" aria-label="案件筛选">
            {[
              ["all", "全部案件"],
              ["pending", "待裁决"],
              ["drafted", "待定稿"],
              ["decided", "已定稿"],
            ].map(([value, text]) => (
              <button
                key={value}
                className={status === value ? "active" : ""}
                onClick={() => setStatus(value)}
                aria-pressed={status === value}
              >
                {text}
                {value === "all" && <span>{items.length}</span>}
              </button>
            ))}
          </div>
          <label className="search-box">
            <Search size={16} />
            <span className="sr-only">搜索案件号或借款人</span>
            <input
              placeholder="搜索案件号 / 借款人"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
        </div>
        <ErrorNotice error={cases.error} retry={() => void cases.refetch()} />
        {cases.isPending ? (
          <Loading />
        ) : filtered.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>案件 / 借款人</th>
                  <th>提款金额</th>
                  <th>审核状态</th>
                  <th>审核意见</th>
                  <th>待裁决</th>
                  <th>导入时间</th>
                  <th>
                    <span className="sr-only">操作</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((item) => (
                  <tr key={item.case_id}>
                    <td>
                      <Link
                        to={`/cases/${key(item.case_id)}`}
                        className="case-link"
                      >
                        {item.borrower || "未识别借款人"}
                      </Link>
                      <small className="mono">{item.case_id}</small>
                    </td>
                    <td className="amount">{money(item.amount)}</td>
                    <td>
                      <Badge value={item.status} />
                    </td>
                    <td>
                      {item.verdict ? (
                        <span
                          className={`verdict-text verdict-${item.verdict}`}
                        >
                          {label(item.verdict)}
                        </span>
                      ) : (
                        <span className="muted">尚未生成</span>
                      )}
                    </td>
                    <td>
                      {item.pending_count ? (
                        <span className="pending-number">
                          {item.pending_count} 项
                        </span>
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </td>
                    <td className="muted">{time(item.created_at)}</td>
                    <td>
                      <Link
                        className="table-action"
                        to={`/cases/${key(item.case_id)}`}
                      >
                        查看
                        <ArrowRight size={15} />
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty
            title={
              query || status !== "all"
                ? "没有符合条件的案件"
                : "开始第一笔放款审核"
            }
            icon={<Files size={35} />}
          >
            <span>
              {query || status !== "all"
                ? "调整筛选条件后重试。"
                : "载入一笔合成样例，或上传包含 PDF 的材料包。"}
            </span>
            {!query && status === "all" && (
              <button
                className="button primary"
                onClick={() => setCreate("sample")}
              >
                载入样例
                <ArrowRight size={15} />
              </button>
            )}
          </Empty>
        )}
        <div className="table-footer">
          共 {filtered.length} 笔案件<span>金额单位：人民币元</span>
        </div>
      </section>
      <div className="workflow-strip">
        <span className="workflow-icon">
          <Workflow size={20} />
        </span>
        <div>
          <strong>审核过程有据可查</strong>
          <p>
            材料导入 <ChevronRight size={12} /> 规则核验{" "}
            <ChevronRight size={12} /> 证据定位 <ChevronRight size={12} />{" "}
            人工裁决 <ChevronRight size={12} /> 意见书定稿
          </p>
        </div>
        <span className="pill">全程留痕</span>
      </div>
      {create && <CreateCase mode={create} onClose={() => setCreate(null)} />}
    </div>
  );
}
function Stat({
  label: caption,
  value,
  suffix,
  icon,
  note,
  tone = "blue",
}: {
  label: string;
  value: number;
  suffix: string;
  icon: React.ReactNode;
  note: string;
  tone?: string;
}) {
  return (
    <div className={`stat-card stat-${tone}`}>
      <div>
        <span>{caption}</span>
        <div className="stat-value">
          {value}
          <small>{suffix}</small>
        </div>
        <p>{note}</p>
      </div>
      <span className="stat-icon">{icon}</span>
    </div>
  );
}
function CreateCase({
  mode,
  onClose,
}: {
  mode: "sample" | "upload";
  onClose: () => void;
}) {
  const samples = useQuery({
    queryKey: ["samples"],
    queryFn: () => request<List<Sample>>("/samples"),
    enabled: mode === "sample",
  });
  const [sample, setSample] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [date, setDate] = useState(
    new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Shanghai",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date()),
  );
  const navigate = useNavigate();
  const client = useQueryClient();
  const mutation = useMutation({
    mutationFn: (submittedDate: string) => {
      if (mode === "sample")
        return post<CaseDetail>("/cases", {
          sample: sample || samples.data?.items[0]?.id,
        });
      const form = new FormData();
      if (file) form.append("file", file);
      form.append("review_date", submittedDate || date);
      return request<CaseDetail>("/cases", { method: "POST", body: form });
    },
    onSuccess: (detail) => {
      void client.invalidateQueries({ queryKey: ["cases"] });
      onClose();
      navigate(`/cases/${key(detail.case.case_id)}`);
    },
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    mutation.mutate(
      String(new FormData(event.currentTarget).get("review_date") || date),
    );
  }
  return (
    <Modal
      title={mode === "sample" ? "载入合成样例" : "新建放款审核"}
      onClose={onClose}
    >
      <form onSubmit={submit} className="form">
        <p className="form-intro">
          {mode === "sample"
            ? "选择一笔合成案件，检查材料与审核发现。"
            : "上传一笔业务的 ZIP 材料包；请仅使用自行生成的模拟数据。"}
        </p>
        {mode === "sample" ? (
          <>
            <label>
              样例案件
              <select
                value={sample || samples.data?.items[0]?.id || ""}
                onChange={(event) => setSample(event.target.value)}
              >
                {samples.data?.items.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.id} · {item.label}
                  </option>
                ))}
              </select>
            </label>
            <p className="field-hint">
              {
                samples.data?.items.find(
                  (item) => item.id === (sample || samples.data.items[0]?.id),
                )?.description
              }
            </p>
            {samples.isPending && <Loading />}
            <ErrorNotice error={samples.error} />
          </>
        ) : (
          <>
            <label className={`upload-zone ${file ? "has-file" : ""}`}>
              <Upload size={30} />
              <strong>{file ? file.name : "选择 ZIP 材料包"}</strong>
              <span>
                {file
                  ? `${(file.size / 1024 / 1024).toFixed(2)} MB · 点击重新选择`
                  : "包内支持 PDF 单据"}
              </span>
              <input
                type="file"
                accept=".zip,application/zip"
                required
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
            </label>
            <label>
              审核基准日
              <input
                type="date"
                name="review_date"
                onInput={(event) => setDate(event.currentTarget.value)}
                value={date}
                required
                onChange={(event) => setDate(event.target.value)}
              />
            </label>
            <p className="field-hint">有效期和时效检查均使用此日期。</p>
          </>
        )}
        <ErrorNotice error={mutation.error} />
        <div className="modal-actions">
          <button type="button" className="button secondary" onClick={onClose}>
            取消
          </button>
          <button
            className="button primary"
            disabled={
              mutation.isPending ||
              (mode === "sample" ? !samples.data?.items.length : !file)
            }
          >
            {mutation.isPending
              ? "正在导入…"
              : mode === "sample"
                ? "载入并查看"
                : "上传并解析"}
            <ArrowRight size={15} />
          </button>
        </div>
      </form>
    </Modal>
  );
}
function EvalsPage() {
  const data = useQuery({
    queryKey: ["evals"],
    queryFn: () => request<List<EvalReport>>("/evals/reports"),
  });
  const items = data.data?.items ?? [];
  const latest = items.filter(
    (item, index) =>
      items.findIndex(
        (candidate) =>
          candidate.split === item.split &&
          candidate.mode === item.mode &&
          candidate.profile === item.profile,
      ) === index,
  );
  const history = items.filter(
    (item) => !latest.some((current) => current.id === item.id),
  );
  return (
    <div className="page">
      <PageTitle
        eyebrow="QUALITY & EVALUATION"
        title="评测看板"
        subtitle="以真实评测结果检查规则质量和审核边界。"
      />
      <div className="info-banner">
        <FlaskConical size={18} />
        <span>
          仅展示已执行的评测报告；未运行的模式和数据集不显示推测结果。
        </span>
      </div>
      <ErrorNotice error={data.error} retry={() => void data.refetch()} />
      {data.isPending ? (
        <Loading />
      ) : !items.length ? (
        <section className="panel">
          <Empty title="尚未运行评测" icon={<FlaskConical size={34} />}>
            生成开发集并运行评测后，结果会显示在此处。
          </Empty>
        </section>
      ) : (
        latest.map((item) => <EvalCard item={item} key={item.id} />)
      )}
      {history.length > 0 && (
        <details className="panel eval-history">
          <summary>
            历史评测记录 <span>{history.length} 份</span>
          </summary>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>评测时间</th>
                  <th>数据集 / 模式</th>
                  <th>案件数</th>
                  <th>结论准确率</th>
                  <th>报告</th>
                </tr>
              </thead>
              <tbody>
                {history.map((item) => (
                  <tr key={item.id}>
                    <td>{time(item.created_at)}</td>
                    <td>
                      {item.split.toUpperCase()} · {label(item.mode)}
                      {item.profile && ` · ${profileLabel(item.profile)}`}
                    </td>
                    <td>{item.cases}</td>
                    <td>
                      {metricValue(
                        "verdict_accuracy",
                        item.metrics.verdict_accuracy ?? null,
                      )}
                    </td>
                    <td>
                      <a
                        className="table-action"
                        href={`/api/evals/reports/${key(item.id)}`}
                        target="_blank"
                        rel="noreferrer"
                      >
                        查看报告
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </div>
  );
}
function EvalCard({ item }: { item: EvalReport }) {
  const isEvolution = item.metrics.baseline_needs_human_semantic != null;
  const preferred = isEvolution
    ? [
        "semantic_manual_reduction",
        "policy_hit_count",
        "simulated_human_decisions",
        "evolution_assertions_failed",
      ]
    : [
        "blocker_false_releases",
        "check_recall",
        "check_precision",
        "verdict_accuracy",
        "evidence_page_hit_rate",
        "digital_field_accuracy",
        "scanned_field_accuracy",
        item.metrics.mean_needs_human != null
          ? "mean_needs_human"
          : "mean_needs_human_checks",
      ];
  const core = preferred.filter((name) =>
    Object.prototype.hasOwnProperty.call(item.metrics, name),
  );
  const shown = core.length ? core : Object.keys(item.metrics).slice(0, 8);
  return (
    <section className="panel eval-card">
      <div className="eval-heading">
        <div>
          <h2>
            {item.split.toUpperCase()} 数据集 · {label(item.mode)}
            {item.profile && ` · ${profileLabel(item.profile)}`}
          </h2>
          <p>
            {time(item.created_at)} · {item.cases} 笔案件
          </p>
        </div>
        <a
          className="button secondary"
          href={`/api/evals/reports/${key(item.id)}`}
          target="_blank"
          rel="noreferrer"
        >
          <ArrowDownToLine size={15} />
          查看报告
        </a>
      </div>
      {shown.length ? (
        <div className="metric-grid">
          {shown.map((name) => (
            <div
              key={name}
              className={
                name === "verdict_accuracy" && item.metrics[name] === 0
                  ? "metric-attention"
                  : ""
              }
            >
              <span>{metricLabel(name)}</span>
              <strong>{metricValue(name, item.metrics[name])}</strong>
            </div>
          ))}
        </div>
      ) : (
        <p className="muted eval-missing">该报告尚未包含可展示的指标。</p>
      )}
      {isEvolution && (
        <div className="evolution-outcomes">
          <h3>同一批案件，三个阶段</h3>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>阶段</th>
                  <th>全部待人工</th>
                  <th>语义待人工</th>
                  <th>视觉待人工</th>
                </tr>
              </thead>
              <tbody>
                {(
                  [
                    ["baseline", "无口径基线"],
                    ["after_policy", "已生效口径后"],
                    ["after_human", "明确模拟人审后"],
                  ] as const
                ).map(([stage, title]) => (
                  <tr key={stage}>
                    <td>{title}</td>
                    <td>
                      {metricValue(
                        "count",
                        item.metrics[`${stage}_needs_human`],
                      )}
                    </td>
                    <td>
                      {metricValue(
                        "count",
                        item.metrics[`${stage}_needs_human_semantic`],
                      )}
                    </td>
                    <td>
                      {metricValue(
                        "count",
                        item.metrics[`${stage}_needs_human_visual`],
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            语义待办减少率按本案人审前统计。模拟人审后的零语义待办不等于自动审核通过，也不代表签章已核验。
          </p>
          <div className="evolution-verdict">
            <span>人审前最终意见准确率</span>
            <strong>
              {metricValue("verdict_accuracy", item.metrics.verdict_accuracy)}
            </strong>
            <span>按独立标准答案计分，保留尚未裁决的影响。</span>
          </div>
        </div>
      )}
      {(item.metrics.visual_fields_unmeasured ?? 0) > 0 && (
        <div className="eval-caveat">
          视觉签章字段未测：{item.metrics.visual_fields_unmeasured}{" "}
          项。当前结论准确率包含未裁决项，不代表人工裁决后的最终表现。
        </div>
      )}
      <details className="metric-details">
        <summary>查看完整指标（{Object.keys(item.metrics).length}）</summary>
        <table>
          <tbody>
            {Object.entries(item.metrics).map(([name, value]) => (
              <tr key={name}>
                <td>{metricLabel(name)}</td>
                <td>{metricValue(name, value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      {item.limitations.length > 0 && (
        <ul className="limitations">
          {item.limitations.map((note) => (
            <li key={note}>{limitationText(note)}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
function profileLabel(profile: string) {
  return profile === "synthetic_visual" ? "合成版式签章可见性" : profile;
}
function metricValue(name: string, value: number | null | undefined) {
  if (value == null) return "未测";
  if (/accuracy|recall|precision|hit_rate|human_rate|reduction|^f1$/.test(name))
    return `${(value * 100).toFixed(value === 0 || value === 1 ? 0 : 1)}%`;
  return Number.isInteger(value) ? String(value) : value.toFixed(2);
}
function metricLabel(name: string) {
  return (
    (
      {
        baseline_needs_human: "无口径：全部待人工",
        baseline_needs_human_semantic: "无口径：语义待人工",
        baseline_needs_human_visual: "无口径：视觉待人工",
        after_policy_needs_human: "口径后：全部待人工",
        after_policy_needs_human_semantic: "口径后：语义待人工",
        after_policy_needs_human_visual: "口径后：视觉待人工",
        after_human_needs_human: "明确人审后：全部待人工",
        after_human_needs_human_semantic: "明确人审后：语义待人工",
        after_human_needs_human_visual: "明确人审后：视觉待人工",
        mean_needs_human_semantic: "笔均语义待人工项数",
        mean_needs_human_visual: "笔均视觉待人工项数",
        policy_hit_count: "已记录口径命中",
        simulated_human_decisions: "明确模拟人审次数",
        active_policy_count: "生效口径数",
        semantic_manual_reduction: "口径减少语义待办",
        evolution_assertions_failed: "演进断言失败数",
        classification_accuracy: "单据分类准确率",
        digital_field_accuracy: "数字件字段准确率",
        scanned_field_accuracy: "扫描件字段准确率",
        check_recall: "检查项召回率",
        check_precision: "检查项精确率",
        blocker_false_releases: "阻断项误放行",
        evidence_page_hit_rate: "证据页码命中率",
        verdict_accuracy: "结论准确率",
        mean_needs_human: "笔均待人工项数",
        mean_needs_human_checks: "笔均待人工检查项",
        visual_fields_unmeasured: "未测视觉字段数",
        total_seconds: "总耗时（秒）",
        blocker_false_pass: "阻断项误放行",
        blocker_false_pass_count: "阻断项误放行数",
        recall: "召回率",
        precision: "精确率",
        f1: "F1",
        accuracy: "准确率",
        human_rate: "待人工比例",
        evidence_accuracy: "证据定位准确率",
        duration_seconds: "耗时（秒）",
        cases: "案件数",
        total_cases: "案件总数",
        total_documents: "单据总数",
        total_fields: "字段总数",
        unmeasured_fields: "未测字段数",
        matched_fields: "准确字段数",
        classified_documents: "分类单据数",
        digital_fields: "数字件字段数",
        scanned_fields: "扫描件字段数",
        true_positives: "正确发现数",
        false_positives: "误报数",
        false_negatives: "漏报数",
        verdict_correct: "正确结论数",
        needs_human_checks: "待人工检查项数",
        evidence_count: "证据数",
        evidence_page_hits: "证据页码命中数",
        blocker_count: "阻断项数",
        case_count: "案件数",
        classification_total: "分类单据数",
        classification_correct: "正确分类单据数",
        digital_field_total: "数字件字段数",
        digital_field_correct: "正确抽取字段数",
        expected_failure_checks: "标准答案异常检查数",
        detected_failure_checks: "已检出异常检查数",
        predicted_failure_checks: "判为不符的检查数",
        evidence_trials: "证据定位验证数",
        evidence_hits: "证据定位命中数",
        uncovered_expected_checks: "未覆盖的预期检查数",
        tokens_in: "输入 Token",
        tokens_out: "输出 Token",
      } as Record<string, string>
    )[name] ?? name
  );
}
function limitationText(note: string) {
  if (note.startsWith("Synthetic fixtures and explicitly"))
    return "材料、审核员与审批员均为明确标记的模拟演示，不是真实银行审批。";
  if (note.startsWith("No LLM is configured. E5"))
    return "E5 设备陷阱未命中钢材口径；未配置模型时先保留待人工，再由模拟审核员明确判为不符。";
  if (note.startsWith("Default visual profile"))
    return "默认保守视觉配置保留所有签章待办，零语义待办不等于整案零人工，也不能直接定稿。";
  if (note.startsWith("P1's hot/cold-rolled"))
    return "P1 从热轧卷板扩展至冷轧板，经过单独保存的人工编辑和审批，没有自动泛化。";
  if (note.startsWith("Metrics score findings after"))
    return "标准指标取已生效口径后、本案人审前的结果，独立标准答案未被改写。";
  if (note.startsWith("Six digital synthetic cases"))
    return "六个数字件合成案例用于验证工作流，不代表生产准确率或监管标准，最终 test 集未打开。";
  if (note.startsWith("All fixture pages are digital PDF"))
    return "当前材料均为数字 PDF，OCR / 扫描件准确率未测。";
  if (note.startsWith("Visual seals and unresolved semantics"))
    return "视觉签章与未解决的语义问题需要人工裁决；结论准确率按原始标准答案如实统计。";
  if (note.startsWith("Two synthetic layouts"))
    return "样例仅覆盖两种合成版式，每份单据一页，不代表生产环境准确率。";
  if (note.startsWith("Evolution fixtures exist"))
    return "已生成演进样例，口径学习与改善幅度尚未评测。";
  return note;
}
export function PageTitle({
  eyebrow,
  title,
  subtitle,
}: {
  eyebrow: string;
  title: string;
  subtitle: string;
}) {
  return (
    <div className="page-heading">
      <div>
        <div className="eyebrow">{eyebrow}</div>
        <h1>{title}</h1>
        <p>{subtitle}</p>
      </div>
    </div>
  );
}
