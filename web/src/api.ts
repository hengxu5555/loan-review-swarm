import type { components } from "./generated";
// Response models serialize Pydantic defaults; their OpenAPI input fields can be optional.
type Output<T> = T extends (infer Item)[]
  ? Output<Item>[]
  : T extends object
    ? { [K in keyof T]-?: Output<T[K]> }
    : T;
export type CaseSummary = Output<components["schemas"]["CaseSummary"]>;
export type CaseDetail = Output<components["schemas"]["CaseDetail"]>;
export type Document = Output<components["schemas"]["Document"]>;
export type Finding = Output<components["schemas"]["Finding"]>;
export type Evidence = Output<components["schemas"]["Evidence"]>;
export type CheckSpec = Output<components["schemas"]["CheckSpec"]>;
export type ReviewReport = Output<components["schemas"]["ReviewReport"]>;
export type Policy = Output<components["schemas"]["Policy"]>;
export type UiEvent = Output<components["schemas"]["UiEvent"]>;
export type Health = Output<components["schemas"]["HealthResponse"]>;
export type Sample = Output<components["schemas"]["Sample"]>;
export type DecisionRequest = components["schemas"]["DecisionRequest"];
export type EvalReport = Output<components["schemas"]["EvalReport"]>;
export type SkillDetail = Output<components["schemas"]["SkillDetail"]>;
export type Skill = Output<components["schemas"]["Skill"]>;
export type SkillExperience = Output<components["schemas"]["SkillExperience"]>;
export type SkillDecisionSource = Output<
  components["schemas"]["SkillDecisionSource"]
>;
export type DryRun = Output<components["schemas"]["DryRunList"]>;
export type List<T> = { items: T[]; count: number };
export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData
        ? {}
        : { "Content-Type": "application/json" }),
      ...init?.headers,
    },
  });
  if (!response.ok) {
    let message = `请求失败（${response.status}）`;
    try {
      const body: unknown = await response.json();
      if (body && typeof body === "object" && "detail" in body) {
        const detail = body.detail;
        message = typeof detail === "string" ? detail : JSON.stringify(detail);
      }
    } catch {
      /* The HTTP status remains available if the server did not return JSON. */
    }
    throw new Error(message);
  }
  return response.json() as Promise<T>;
}
export function post<T>(path: string, body?: unknown) {
  return request<T>(path, {
    method: "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}
export const key = (value: string) => encodeURIComponent(value);
export const documentUrl = (caseId: string, docId: string) =>
  `/api/cases/${key(caseId)}/documents/${key(docId)}/file`;
export const labels: Record<string, string> = {
  chief_reviewer: "主审核员",
  condition_analyst: "批复条件解析员",
  completeness_reviewer: "材料齐全审查员",
  contract_reviewer: "合同一致性审查员",
  payment_reviewer: "用途与支付审查员",
  verifier: "复核员",
  leader: "主审",
  received: "待导入",
  ingested: "已导入",
  extracted: "待审核",
  reviewing: "审核中",
  awaiting_human: "待人工裁决",
  drafted: "待定稿",
  decided: "已定稿",
  failed: "运行失败",
  pass: "通过",
  fail: "不符",
  warn: "提示",
  needs_human: "待裁决",
  not_applicable: "不适用",
  blocker: "阻断",
  major: "重要",
  minor: "一般",
  info: "信息",
  approve: "建议放款",
  approve_after_docs: "补件后放款",
  reject: "不予放款",
  escalate: "提交人工",
  pipeline: "确定性基线",
  swarm: "蜂群协作",
  credit_approval: "授信批复",
  loan_contract: "借款合同",
  guarantee_contract: "保证合同",
  mortgage_contract: "抵押合同",
  drawdown_application: "提款申请书",
  entrusted_payment_application: "受托支付申请书",
  trade_contract: "交易合同",
  invoice: "发票",
  payee_account: "收款人账户",
  payee_license: "营业执照",
  board_resolution: "股东会决议",
  other: "其他材料",
  G1_approval: "批复条件",
  G2_completeness: "材料齐全",
  G3_contract: "合同一致性",
  G4_payment: "用途与支付",
  G5_dates: "时效与日期",
  PROPOSED: "待审批",
  ACTIVE: "已生效",
  RETIRED: "已停用",
  rule: "确定性规则",
  semantic: "语义判断",
  human: "人工裁决",
  policy: "审核口径",
  agent: "协作成员",
  completed: "已完成",
  running: "进行中",
  pending: "待处理",
  created: "已创建",
  started: "进行中",
  verified: "复核通过",
  rework: "待返工",
};
export const label = (value: string) => labels[value] ?? value;
export const money = (value: string | null | undefined) =>
  value == null
    ? "—"
    : new Intl.NumberFormat("zh-CN", {
        style: "currency",
        currency: "CNY",
        minimumFractionDigits: 2,
      }).format(Number(value));
export const time = (value: string) =>
  !value || Number.isNaN(Date.parse(value))
    ? "时间未记录"
    : new Date(value).toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      });
