import { expect, test, type Page } from "@playwright/test";

// Offline HTTP contract fixtures. No SDK, model, or real case database is used.
async function fixture(
  page: Page,
  options: { run?: Record<string, unknown>; resumeError?: boolean } = {},
) {
  const calls: { path: string; body: unknown; csrf?: string }[] = [];
  let run = {
    id: "resume-fixture",
    case_id: "fixture-case",
    sdk_run_id: "fixture-attempt-1",
    status: "failed",
    execution_active: false,
    mode: "flow",
    source_label: "离线续跑契约样例",
    created_at: "2026-12-22T10:00:00Z",
    updated_at: "2026-12-22T10:01:00Z",
    queue_position: null,
    tokens_in: 0,
    tokens_out: 0,
    model_executed: false,
    execution: "test_injected",
    message: "测试运行已停止，已保存部分字段",
    ...options.run,
  };
  const events = [
    { kind: "document_started", data: { doc_id: "D01", member_name: "doc_clerk" } },
    { kind: "flow_node_started", data: { task_id: "docs", member_name: "doc_clerk" } },
    { kind: "tool_call", data: { tool_name: "mcp_lr_fields_submit", ok: false, code: "E_TOOL_JSON" } },
    { kind: "flow_node_finished", data: { task_id: "docs", member_name: "doc_clerk", status: "completed" } },
    { kind: "flow_resumed", data: { attempt: 2 } },
    { kind: "resume_requested", data: {} },
    { kind: "future_event", data: {} },
  ].map((event, index) => ({
    ...event,
    id: index + 1,
    at: run.created_at,
    role: "member_name" in event.data ? event.data.member_name : null,
    title: event.kind === "future_event" ? "保留服务端自定义标题" : event.kind,
  }));
  await page.route("**/api/v2/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace("/api/v2", "");
    const respond = (json: unknown, status = 200) => route.fulfill({ json, status });
    if (request.method() === "POST") {
      calls.push({ path, body: request.postDataJSON(), csrf: request.headers()["x-csrf-token"] });
    }
    if (path === "/health") return respond({ status: "ok", models_configured: true, access_configured: true, max_concurrency: 2, runtime: "fixture", limitations: [] });
    if (path === "/session") return respond({ session_id: "fixture-owner", csrf_token: "resume-fixture-csrf", expires_at: "2099-01-01T00:00:00Z" });
    if (path.endsWith("/resume")) {
      if (options.resumeError) return respond({ detail: { code: "RESUME_UNAVAILABLE", message: "保存的材料已变化，不能续跑" } }, 409);
      run = { ...run, status: "running", execution_active: true, sdk_run_id: "fixture-attempt-2", resume_available: false, message: "正在继续已有案件" };
      return respond(run, 202);
    }
    if (path.endsWith("/retry")) return respond({ ...run, id: "fresh-fixture", case_id: null, status: "queued", execution_active: true, resume_available: false }, 202);
    if (path === "/runs/resume-fixture" || path === "/runs/fresh-fixture") {
      return respond({ run, case: {}, confirmations: [], events_cursor: events.length });
    }
    if (path.endsWith("/events")) return route.fulfill({ contentType: "text/event-stream", body: events.map(event => `id: ${event.id}\nevent: update\ndata: ${JSON.stringify(event)}\n\n`).join("") });
    if (path.endsWith("/replay")) return respond({ run, events, readonly: true, recorded_at: run.updated_at });
    if (path.endsWith("/documents") || path.endsWith("/findings")) return respond({ items: [], count: 0 });
    return respond({ items: [], count: 0 });
  });
  return calls;
}

test("timeline explains JSON rejection and translates stage events while retaining raw kinds", async ({ page }) => {
  const calls = await fixture(page);
  await page.goto("/runs/resume-fixture");
  await page.getByRole("button", { name: "协作时间线", exact: true }).click();
  const timeline = page.locator(".timeline");
  await expect(timeline).toContainText("参数不是合法的 JSON 对象");
  await expect(timeline).toContainText("本次调用未执行");
  for (const [kind, title] of [
    ["document_started", "开始录入单据"],
    ["flow_node_started", "开始执行审核阶段"],
    ["flow_node_finished", "审核阶段执行结束"],
    ["flow_resumed", "继续审核已有案件"],
    ["resume_requested", "审核员已请求分段续跑"],
  ]) {
    await expect(timeline.locator("strong").filter({ hasText: title })).toHaveCount(1);
    await expect(timeline.locator("small").filter({ hasText: kind })).toHaveCount(1);
  }
  await expect(timeline).toContainText("保留服务端自定义标题");
  await expect(timeline).toContainText("E_TOOL_JSON");
  expect(calls).toHaveLength(0);
});

for (const [name, run] of [
  ["missing", {}],
  ["false", { resume_available: false }],
  ["non-boolean", { resume_available: "true" }],
  ["active", { resume_available: true, execution_active: true }],
  ["completed", { resume_available: true, status: "completed" }],
] as const) {
  test(`resume stays hidden when capability is ${name}`, async ({ page }) => {
    const calls = await fixture(page, { run });
    await page.goto("/runs/resume-fixture");
    await expect(page.getByRole("heading", { name: "离线续跑契约样例" })).toBeVisible();
    await expect(page.getByRole("button", { name: "从已有成果续跑" })).toHaveCount(0);
    expect(calls).toHaveLength(0);
  });
}

test("explicit supported resume uses CSRF and keeps the same run and past events", async ({ page }) => {
  const calls = await fixture(page, { run: { resume_available: true } });
  await page.goto("/runs/resume-fixture");
  await expect(page.getByRole("button", { name: "新建重试" })).toBeVisible();
  await expect(page.getByRole("button", { name: "从已有成果续跑" })).toBeVisible();
  expect(calls).toHaveLength(0);
  await page.getByRole("button", { name: "从已有成果续跑" }).click();
  await expect(page.getByRole("button", { name: "停止运行" })).toBeVisible();
  await expect(page).toHaveURL("/runs/resume-fixture");
  expect(calls).toEqual([{ path: "/runs/resume-fixture/resume", body: {}, csrf: "resume-fixture-csrf" }]);
  await page.getByRole("button", { name: "协作时间线" }).click();
  await expect(page.locator(".timeline")).toContainText("E_TOOL_JSON");
  await expect(page.getByRole("button", { name: "从已有成果续跑" })).toHaveCount(0);
});

test("rejected resume stays failed without automatic retry or new-case fallback", async ({ page }) => {
  const calls = await fixture(page, { run: { resume_available: true }, resumeError: true });
  await page.goto("/runs/resume-fixture");
  await page.getByRole("button", { name: "从已有成果续跑" }).click();
  await expect(page.getByRole("alert")).toContainText("保存的材料已变化，不能续跑");
  await expect(page.getByText("运行失败", { exact: true })).toBeVisible();
  await expect(page).toHaveURL("/runs/resume-fixture");
  expect(calls.map(call => call.path)).toEqual(["/runs/resume-fixture/resume"]);
});

test("new retry remains a separate explicit action", async ({ page }) => {
  const calls = await fixture(page, { run: { resume_available: true } });
  await page.goto("/runs/resume-fixture");
  await page.getByRole("button", { name: "新建重试" }).click();
  await expect(page).toHaveURL("/runs/fresh-fixture");
  expect(calls).toEqual([{ path: "/runs/resume-fixture/retry", body: {}, csrf: "resume-fixture-csrf" }]);
});

test("replay translates events and remains read only even if the run supports resume", async ({ page }) => {
  const calls = await fixture(page, { run: { resume_available: true } });
  await page.goto("/runs/resume-fixture/replay");
  for (let index = 0; index < 7; index++) await page.getByRole("button", { name: "下一条" }).click();
  await expect(page.locator(".timeline")).toContainText("开始录入单据");
  await expect(page.locator(".timeline")).toContainText("E_TOOL_JSON");
  await expect(page.getByRole("button", { name: "从已有成果续跑" })).toHaveCount(0);
  expect(calls).toHaveLength(0);
});
