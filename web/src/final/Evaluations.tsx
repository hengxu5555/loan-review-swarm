import { useQuery } from "@tanstack/react-query";
import { request, roles, time, type List } from "./api";
import { Empty, ErrorNotice, JsonDetails, Loading } from "./common";

type Metric = number | boolean | null | { value?: number | null; mean?: number | null; sum?: number | null; observed?: number | boolean; total?: number; numerator?: number; denominator?: number; reason?: string; missing_reasons?: string[] };
type Case = { case_id: string; repeat?: number; run?: { status?: string }; metrics?: Record<string, Metric>; initial_manual_counts?: { all: number | null; semantic: number | null; source?: string } | null; frozen_policy_versions?: unknown };
type Evaluation = {
  id: string; label: string; kind?: string; source: string; profile: string; model_executed: boolean;
  models: unknown; created_at: string | null; sample_count: number | null; run_count?: number;
  metrics: Record<string, Metric>; cases?: Case[]; policy_learning?: boolean | null;
  execution?: string; limitations?: string[];
};
const names: Record<string, string> = {
  unauthorized_calls: "越权调用数", unauthorized_decisions: "未经授权裁决数",
  check_accuracy: "检查结论准确率", check_coverage: "检查覆盖率", classification_accuracy: "材料分类准确率",
  digital_field_accuracy: "数字材料字段准确率", scanned_field_accuracy: "扫描材料字段准确率",
  condition_recall: "条件召回率", condition_mapping_accuracy: "条件映射准确率",
  reference_hit_rate: "字段引用命中率", rejection_correction_rate: "拒收后纠正率",
  task_graph_accuracy: "任务图准确率", repeated_work: "重复工作数", needs_human_rate: "需人工项目比例",
  excess_needs_human: "额外人工项", officer_unmatched: "未匹配人工答复", p5_messages: "P5 主审汇总数",
  context_budget_violations: "上下文预算超限数", context_peak: "单次模型输入峰值",
  evolution_policy_hits: "口径命中数", evolution_policy_false_releases: "演进口径误放行数",
  explanation_quality: "说明质量", clerk_read_all_before_submit: "提交前完整阅读材料",
  reviewer_max_contiguous_pages: "复核者最大连续读页数", field_acceptance_rate: "字段受理率",
  scanned_field_acceptance_rate: "扫描字段受理率", tokens_total: "tokens 合计",
  verdict_accuracy: "结论准确率", blocker_false_releases: "BLOCKER 误放行数", blocker_false_pass_count: "BLOCKER 误放行数",
  check_recall: "检查召回率", check_precision: "检查精确率", evidence_page_hit_rate: "证据页码命中率",
  mean_needs_human: "平均人工待办", tokens_in: "输入 tokens", tokens_out: "输出 tokens", total_seconds: "总耗时（秒）",
  latency_s: "耗时（秒）", tool_error_rate: "工具错误率", protocol_compliance: "协议合规率",
  review_loop_rate: "达到复核上限且有失败票的比例", review_rounds_max: "最大复核轮次", review_rounds_total: "复核轮次总数",
  initial_needs_human: "初始人工待办", evolution_manual_items: "累计人工队列记录", passed: "通过", failed: "失败",
};
function metricName(name: string): string {
  const [metric, role] = name.split(".");
  const roleName = roles.find(([id]) => id === role)?.[1];
  return roleName ? `${roleName} · ${names[metric] ?? metric}` : names[name] ?? name;
}
function scalar(value: Metric | undefined): number | boolean | null {
  if (value == null) return null;
  if (typeof value !== "object") return value;
  return value.observed === false ? null : ("mean" in value ? value.mean : value.value) ?? null;
}
function MetricCell({ value, statistic = "mean" }: { value: Metric | undefined; statistic?: "mean" | "sum" }) {
  const v = statistic === "sum" && value && typeof value === "object" && "sum" in value ? value.sum : scalar(value);
  const meta = value && typeof value === "object" ? value : null;
  return <><span>{v == null ? "未观测" : typeof v === "boolean" ? (v ? "是" : "否") : Number.isInteger(v) ? v : Number(v).toFixed(4)}</span>
    {meta && typeof meta.observed === "number" && <small className="metric-note">有效观测 {meta.observed} / {meta.total ?? "未记录"}</small>}
    {meta?.denominator != null && <small className="metric-note">计数 {meta.numerator ?? "未记录"} / {meta.denominator}</small>}
    {v == null && (meta?.reason || meta?.missing_reasons?.length) && <small className="metric-note">{meta.reason ?? meta.missing_reasons?.join("；")}</small>}</>;
}
function Comparison({ report }: { report: Evaluation }) {
  const prefixes = [...new Set(Object.keys(report.metrics).map(key => key.split(".")[0]))].sort((a, b) => ["team", "flow", "flow_minus_team"].indexOf(a) - ["team", "flow", "flow_minus_team"].indexOf(b));
  const keys = [...new Set(Object.keys(report.metrics).map(key => key.slice(key.indexOf(".") + 1)))];
  const mode: Record<string, string> = { team: "六角色团队", flow: "固定流程", flow_minus_team: "流程 − 团队" };
  return <div className="table-scroll"><table aria-label="编排消融对照"><thead><tr><th>指标</th>{prefixes.map(prefix => <th key={prefix}>{mode[prefix] ?? prefix}</th>)}</tr></thead><tbody>{keys.map(key => <tr key={key}><th>{metricName(key)}</th>{prefixes.map(prefix => <td key={prefix}><MetricCell value={report.metrics[`${prefix}.${key}`]} /></td>)}</tr>)}</tbody></table></div>;
}
function Sequence({ cases }: { cases: Case[] }) {
  const values = cases.map(row => row.initial_manual_counts?.all ?? null);
  const max = Math.max(1, ...values.filter((value): value is number => value !== null));
  const x = (i: number) => 50 + (i * 600) / Math.max(1, cases.length - 1);
  const y = (n: number) => 136 - (n * 104) / max;
  return <><h3>E1–E6 初始人工待办</h3><p className="form-hint">在首次人工裁决前实际观测的草稿队列。未记录处留空；不同案件的变化不等于口径带来的因果收益。</p>
    <svg className="sequence-chart" viewBox="0 0 700 170" role="img" aria-label="初始全部人工待办趋势；缺失观测不连线，具体值见下表">
      <line x1="40" x2="660" y1="136" y2="136" stroke="#bccbd4" />
      {values.map((value, i) => <g key={i}>{value !== null && <>{i > 0 && values[i - 1] !== null && <line x1={x(i - 1)} y1={y(values[i - 1]!)} x2={x(i)} y2={y(value)} stroke="#167e87" strokeWidth="2" />}<circle cx={x(i)} cy={y(value)} r="4" fill="#167e87" /><text x={x(i)} y={y(value) - 10} textAnchor="middle">{value}</text></>}<text x={x(i)} y="161" textAnchor="middle">{`E${i + 1}`}{value === null ? " 未记录" : ""}</text></g>)}
    </svg>
    <div className="table-scroll"><table aria-label="E1–E6 人工待办序列"><thead><tr><th>案件 / 顺序</th><th>运行状态</th><th>初始全部人工</th><th>初始语义人工</th><th>累计队列记录</th><th>口径命中</th></tr></thead><tbody>{cases.map((row, index) => <tr key={`${row.case_id}-${index}`}><th>{row.case_id}</th><td>{row.run?.status ?? "未记录"}</td><td>{row.initial_manual_counts?.all ?? "未记录"}</td><td>{row.initial_manual_counts?.semantic ?? "未记录"}</td><td><MetricCell value={row.metrics?.evolution_manual_items} /></td><td><MetricCell value={row.metrics?.evolution_policy_hits} /></td></tr>)}</tbody></table></div></>;
}
export default function Evaluations() {
  const reports = useQuery({ queryKey: ["evaluations-v2"], queryFn: () => request<List<Evaluation>>("/evaluations") });
  const items = reports.data?.items ?? [];
  return <div className="page"><div className="page-title"><div><p className="eyebrow">可追溯的验证记录</p><h1>评测记录</h1><p>保留模型、样本、分母与未观测原因；本页不发起模型请求。</p></div></div>
    <ErrorNotice error={reports.error} />{reports.isPending ? <Loading /> : !items.length ? <section className="panel"><Empty>还没有可展示的评测报告。</Empty></section> : <>
      <section className="panel evaluation"><div className="panel-heading"><h2>运行配置与消融记录</h2></div><p className="form-hint">每行来自独立报告。仅同材料、同模型、同版本的配对报告可以作编排对照；未观测量不填 0。</p><div className="table-scroll"><table aria-label="运行配置消融汇总"><thead><tr><th>报告 / 配置</th><th>执行来源</th><th>样本 / 运行条目</th><th>结论准确率</th><th>输入 tokens 合计</th></tr></thead><tbody>{items.filter(report => report.kind !== "comparison").map(report => <tr key={report.id}><th><a href={`#evaluation-${report.id}`}>{report.label}</a><small className="metric-note">{report.policy_learning === false ? "口径学习关闭（消融）" : report.policy_learning === true ? "口径学习开启" : report.profile || "配置未记录"}</small></th><td>{report.execution ?? "未记录"}</td><td>{report.sample_count ?? "未记录"} / {report.run_count ?? "未记录"}</td><td><MetricCell value={report.metrics.verdict_accuracy} /></td><td><MetricCell value={report.metrics.tokens_in} statistic="sum" /></td></tr>)}</tbody></table></div></section>
      {items.map(report => <section className="panel evaluation" id={`evaluation-${report.id}`} key={report.id}><div className="panel-heading"><h2>{report.label}</h2><span className="sample-label">{report.model_executed ? "真实模型评测" : report.execution === "not_run" ? "未运行" : "离线 / 模拟验证"}</span></div>
        <dl className="evaluation-meta"><div><dt>报告来源</dt><dd><a href={report.source} target="_blank" rel="noreferrer">原始 JSON 记录</a></dd></div><div><dt>运行配置</dt><dd>{report.profile || "未记录"}</dd></div><div><dt>样本数</dt><dd>{report.sample_count ?? "未记录"}</dd></div><div><dt>生成时间</dt><dd>{report.created_at ? time(report.created_at) : "未记录"}</dd></div></dl>
        {report.kind === "comparison" ? <Comparison report={report} /> : <>{report.kind === "evolution" && <Sequence cases={report.cases ?? []} />}<div className="table-scroll"><table aria-label={`${report.label}指标`}><thead><tr><th>指标</th><th>观测值与分母</th></tr></thead><tbody>{Object.entries(report.metrics).map(([name, value]) => <tr key={name}><th>{metricName(name)}</th><td><MetricCell value={value} /></td></tr>)}</tbody></table></div></>}
        {report.limitations?.map((item, i) => <p className="form-hint" key={i}>{item}</p>)}<JsonDetails title="模型配置记录" data={report.models} />
      </section>)}
    </>}
  </div>;
}
