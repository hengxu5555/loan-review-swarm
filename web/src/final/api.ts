export type Session = {
  session_id: string;
  csrf_token: string;
  expires_at: string;
};
export type Health = {
  status: string;
  models_configured: boolean;
  access_configured: boolean;
  tool_models_enabled: boolean;
  max_concurrency: number;
  runtime: string;
  limitations: string[];
};
export type Sample = {
  id: string;
  label: string;
  description: string;
  split: string;
  review_date: string | null;
  problem_types: string[];
};
export type Run = {
  execution_active?: boolean;
  resume_available?: boolean;
  resume_reason?: string;
  finished_at?: string;
  usage_status?: string;
  id: string;
  case_id: string | null;
  sdk_run_id: string | null;
  status:
    | "queued"
    | "running"
    | "awaiting_human"
    | "completed"
    | "failed"
    | "cancelled";
  mode: "team" | "flow";
  source_label: string;
  created_at: string;
  updated_at: string;
  queue_position: number | null;
  tokens_in: number;
  tokens_out: number;
  model_executed: boolean;
  execution: "real_sdk" | "test_injected";
  message: string;
};
export type Confirmation = {
  id: string;
  interaction_id: string;
  tool_call_id: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  args_sha: string;
  resource_version: string;
  created_at: string;
  source: "sdk" | "web";
};
export type RunDetail = {
  run: Run;
  case: unknown;
  confirmations: Confirmation[];
  events_cursor: number;
};
export type Event = {
  id: number;
  at: string;
  kind: string;
  role: string | null;
  title: string;
  data: Record<string, unknown>;
};
export type Box = { x0: number; y0: number; x1: number; y1: number };
export type Evidence = {
  doc_id: string;
  page: number;
  line?: number;
  ref?: string;
  text?: string;
  bbox?: Box;
  quote?: string;
};
export type Finding = {
  finding_id: string;
  check_id: string;
  title: string;
  status: string;
  severity: string;
  message: string;
  expected: string | null;
  actual: string | null;
  evidence: Evidence[];
  policy_refs: string[];
  annotations: { author: string; text: string }[];
};
export type Document = {
  source_pages?: number[];
  id: string;
  doc_id: string;
  file_name: string;
  doc_type: string;
  pages: number;
  version_label: string;
};
export type PageEvidence = {
  warning?: string | null;
  doc_id: string;
  page: number;
  width: number;
  height: number;
  lines: { ref: string; text: string; bbox: Box | null }[];
  image_url: string;
};
export type Report = {
  revision?: string | null;
  available: boolean;
  status: string;
  report: {
    verdict: string;
    summary: string;
    markdown: string;
    missing_docs: { doc_type: string; reason: string }[];
  } | null;
  html_url: string | null;
  markdown_url: string | null;
};
export type List<T> = { items: T[]; count: number };

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code = "",
  ) {
    super(message);
  }
}

export const apiPath = (path: string) => `/api/v2${path}`;
export const encode = encodeURIComponent;
export async function request<T>(
  path: string,
  options: RequestInit = {},
  session?: Session,
): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !(options.body instanceof FormData))
    headers.set("Content-Type", "application/json");
  if (session && options.method && options.method !== "GET")
    headers.set("X-CSRF-Token", session.csrf_token);
  const response = await fetch(apiPath(path), {
    credentials: "same-origin",
    ...options,
    headers,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && path !== "/session")
      window.dispatchEvent(new window.Event("session-expired"));
    const detail = data?.detail ?? data?.error;
    const message = typeof detail === "string" ? detail : detail?.message;
    throw new ApiError(
      message ?? `请求失败（${response.status}）`,
      response.status,
      detail?.code ?? "",
    );
  }
  return data as T;
}

export function post<T>(
  path: string,
  value: unknown,
  session: Session,
): Promise<T> {
  return request<T>(
    path,
    { method: "POST", body: JSON.stringify(value) },
    session,
  );
}

export const statusLabel: Record<string, string> = {
  queued: "排队中",
  running: "审核中",
  awaiting_human: "等待人工",
  completed: "运行结束",
  failed: "运行失败",
  cancelled: "已取消",
  pass: "通过",
  fail: "不符",
  warn: "提示",
  needs_human: "待人工",
  not_applicable: "不适用",
  approve: "建议放款",
  approve_after_docs: "补件后放款",
  reject: "不予放款",
  escalate: "提交人工",
  draft: "草稿",
  proposed: "待审批",
  active: "已生效",
  retired: "已退役",
  pending: "待审批",
  approved: "已批准",
  rejected: "已驳回",
  finalized: "已定稿",
};
export const roles = [
  ["chief_reviewer", "主审"],
  ["doc_clerk", "单据录入员"],
  ["condition_analyst", "条件解析员"],
  ["completeness_reviewer", "材料审查员"],
  ["contract_reviewer", "合同审查员"],
  ["payment_reviewer", "支付审查员"],
] as const;
export function time(value: string) {
  return new Date(value).toLocaleString("zh-CN", { hour12: false });
}
