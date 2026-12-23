import type { Event } from "./api";
import { JsonDetails } from "./common";

const codes: Record<string, string> = {
  E_TOOL_JSON: "参数不是合法的 JSON 对象，本次调用未执行。请使用双引号、英文逗号，按工具格式重新提交。",
  E_UNGROUNDED: "引用原文不能支持所填值。请重新定位原文行号并提交。",
  E_DEPENDENCY: "材料或检查依赖尚未齐备，需要补录或重新检查。",
  E_CONFLICT: "资源已有新版本，本次旧操作未被受理。",
  E_ACTOR: "当前角色无权执行此操作。",
  E_STATE: "当前状态不允许此操作，请按审核步骤处理。",
  E_INVALID: "输入格式或业务参数未通过校验。",
};
const protocols: Record<string, string> = {
  P1: "任务分派", P2: "成员结果", P3: "补录请求", P4: "补录完成", P5: "待人工裁决", P6: "裁决确认",
};
const tools: Record<string, string> = {
  doc_read: "读取原文", fields_submit: "提交字段", doc_classify: "分类单据", semantic_judge: "语义检查",
  checks_run: "规则检查", conditions_submit: "登记批复条件", report_draft: "生成意见书草稿",
  finding_annotate: "补充审核意见", finding_escalate: "转交人工", policy_activate: "批准口径",
  decision_record: "记录人工裁决", report_finalize: "确认定稿",
};
const eventTitles: Record<string, string> = {
  document_started: "开始录入单据",
  document_finished: "单据录入阶段结束",
  flow_node_started: "开始执行审核阶段",
  flow_node_finished: "审核阶段执行结束",
  flow_resumed: "继续审核已有案件",
  resume_requested: "审核员已请求分段续跑",
};

export function eventTitle(event: Event): string {
  return eventTitles[event.kind] ?? (event.title || event.kind);
}

export default function EventDetails({ event }: { event: Event }) {
  const data = event.data;
  const outcomes = Array.isArray(data.submission_outcomes) ? data.submission_outcomes as Record<string, unknown>[] : [];
  const rejected = Array.isArray(data.rejected) ? data.rejected as Record<string, unknown>[] : [];
  const acceptedCount = typeof data.accepted_count === "number" ? data.accepted_count : outcomes.filter(item => item.accepted === true).length;
  const rejectedCount = typeof data.rejected_count === "number" ? data.rejected_count : outcomes.filter(item => item.accepted === false).length;
  const reasonCodes = [...new Set([
    typeof data.code === "string" ? data.code : "",
    ...outcomes.filter(item => item.accepted === false).map(item => String(item.reason_code ?? "")),
    ...rejected.map(item => String(item.code ?? "")),
  ].filter(Boolean))];
  const tool = typeof data.tool_name === "string" ? data.tool_name.replace("mcp_lr_", "") : "";
  const submission = tool === "fields_submit" && (outcomes.length > 0 || "accepted_count" in data);
  return <div className="event-detail">
    <div className="event-tags">
      {tool && <span>{tools[tool] ?? tool}</span>}
      {data.ok === true && <span className={rejectedCount ? "event-warning" : "event-success"}>{rejectedCount ? "部分拒收" : "工具已执行"}</span>}
      {data.ok === false && <span className="event-warning">操作未执行</span>}
      {typeof data.protocol === "string" && <span>{protocols[data.protocol] ?? data.protocol}</span>}
      {typeof data.check_id === "string" && <code>{data.check_id}</code>}
      {typeof data.doc_id === "string" && <span>单据 {data.doc_id}</span>}
    </div>
    {submission && <p>受理 {acceptedCount} 项 · 拒收 {rejectedCount} 项{rejectedCount > 0 ? "，拒收值未进入审核事实。" : "。"}</p>}
    {reasonCodes.map(code => <p key={code} className="event-reason"><code>{code}</code> {codes[code] ?? "请查看工具记录与当前案件状态。"}</p>)}
    {typeof data.message === "string" && data.message && <p>{data.message}</p>}
    {typeof data.hint === "string" && data.hint && <p>{data.hint}</p>}
    {data.valid === false && <p className="event-reason">协作消息未通过协议校验，不能视为任务已完成。</p>}
    {Object.keys(data).length > 0 && <JsonDetails title="查看脱敏事件记录" data={data} />}
  </div>;
}
