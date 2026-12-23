import { expect, test, type Page } from "@playwright/test";

// Contract fixtures only: these tests do not demonstrate model quality or a live SDK run.
async function reviewFixture(page: Page, stale = false) {
  const calls: { path: string; body: any; csrf?: string }[] = [];
  let policyStatus = "PROPOSED";
  let experienceStatus = "proposed";
  let reportStatus = "draft";
  let action: any;
  const run = {
    id: "fixture-run",
    case_id: "fixture-case",
    sdk_run_id: "fixture-sdk",
    status: "completed",
    mode: "team",
    source_label: "交互测试样例",
    created_at: "2026-12-07T02:00:00Z",
    updated_at: "2026-12-07T02:01:00Z",
    queue_position: null,
    tokens_in: 0,
    tokens_out: 0,
    model_executed: false,
    execution: "test_injected",
    message: "",
  };
  await page.route("**/api/v2/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace("/api/v2", "");
    const respond = (json: unknown, status = 200) =>
      route.fulfill({ json, status });
    if (request.method() === "POST")
      calls.push({
        path,
        body: request.postDataJSON(),
        csrf: request.headers()["x-csrf-token"],
      });
    if (path === "/health")
      return respond({
        status: "ok",
        access_configured: true,
        models_configured: true,
        max_concurrency: 2,
        limitations: [],
        runtime: "real_sdk",
      });
    if (path === "/session")
      return respond({
        session_id: "fixture-owner",
        csrf_token: "fixture-csrf",
        expires_at: "2099-01-01T00:00:00Z",
      });
    if (path === "/samples")
      return respond({
        items: [
          {
            id: "dev-002",
            label: "下一笔样例",
            description: "合成材料",
            review_date: "2026-09-11",
            split: "dev",
            problem_types: [],
          },
        ],
        count: 1,
      });
    if (path.endsWith("/replay"))
      return respond({
        run,
        readonly: true,
        recorded_at: run.updated_at,
        events: [
          {
            id: 1,
            at: run.created_at,
            kind: "tool_call",
            role: "doc_clerk",
            title: "测试：读取原文",
            data: {},
          },
          {
            id: 2,
            at: run.updated_at,
            kind: "tool_call",
            role: "contract_reviewer",
            title: "测试：核对合同",
            data: {},
          },
        ],
      });
    if (path.endsWith("/reset")) return respond({ reset: true, id: run.id });
    if (path === "/runs")
      return request.method() === "POST"
        ? respond({ ...run, id: "next-run", source_label: "下一笔样例" }, 202)
        : respond({ items: [run], count: 1 });
    if (/^\/runs\/(fixture-run|next-run)$/.test(path))
      return respond({ run, case: {}, confirmations: [], events_cursor: 1 });
    if (path.endsWith("/events"))
      return route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body: 'id: 1\nevent: update\ndata: {"id":1,"at":"2026-12-07T02:00:00Z","kind":"tool_call","role":"contract_reviewer","title":"检查合同金额（测试事件）","data":{}}\n\n',
      });
    if (path.endsWith("/findings"))
      return respond({
        items: [
          {
            finding_id: "finding-001",
            check_id: "C01",
            title: "合同金额核对",
            status: "needs_human",
            severity: "BLOCKER",
            message: "合同约定需人工核对",
            expected: null,
            actual: null,
            evidence: [
              {
                doc_id: "D01",
                page: 1,
                ref: "D01:P1:L1",
                bbox: { x0: 20, y0: 30, x1: 180, y1: 70 },
              },
            ],
            policy_refs: [],
            annotations: [],
          },
        ],
        count: 1,
      });
    if (path.endsWith("/documents"))
      return respond({
        items: [
          {
            id: "D01",
            doc_id: "doc-long-001",
            file_name: "合成合同.pdf",
            doc_type: "loan_contract",
            pages: 1,
            version_label: "v1",
          },
        ],
        count: 1,
      });
    if (path.endsWith("/pages/1"))
      return respond({
        doc_id: "D01",
        page: 1,
        width: 400,
        height: 500,
        image_url: "/api/v2/runs/fixture-run/page-image",
        lines: [
          {
            ref: "D01:P1:L1",
            text: "合成合同金额壹佰万元",
            bbox: { x0: 20, y0: 30, x1: 180, y1: 70 },
          },
        ],
      });
    if (path.endsWith("/page-image"))
      return route.fulfill({
        contentType: "image/svg+xml",
        body: '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="500"><rect width="400" height="500" fill="white"/><text x="20" y="50">合成合同金额壹佰万元</text></svg>',
      });
    if (path.endsWith("/fields"))
      return respond({
        items: [{ name: "amount", value: "1000000", source: "D01:P1:L1" }],
        history: [{ version: 1 }],
        count: 1,
      });
    if (path.endsWith("/actions")) {
      action = request.postDataJSON();
      return respond({
        id: "confirmation-001",
        interaction_id: "interrupt-001",
        tool_call_id: "tool-001",
        tool_name: action.tool,
        arguments: action.arguments,
        args_sha: "fixture-argument-binding",
        resource_version: "fixture-version-1",
        created_at: "2026-12-07T02:00:00Z",
        source: "web",
      });
    }
    if (path.endsWith("/activate")) {
      action = {
        tool: "policy_activate",
        arguments: { policy_id: "policy-001" },
      };
      return respond({
        id: "confirmation-001",
        interaction_id: "interrupt-001",
        tool_call_id: "tool-001",
        tool_name: action.tool,
        arguments: action.arguments,
        args_sha: "fixture-argument-binding",
        resource_version: "fixture-version-1",
        created_at: "2026-12-07T02:00:00Z",
        source: "web",
      });
    }
    if (path.endsWith("/confirmations/confirmation-001")) {
      if (stale)
        return respond(
          {
            detail: {
              code: "STALE_CONFIRMATION",
              message: "审核状态已更新，请重新准备确认",
            },
          },
          409,
        );
      if (action.tool === "policy_activate") policyStatus = "ACTIVE";
      if (action.tool === "report_finalize") reportStatus = "finalized";
      return respond({ accepted: true });
    }
    if (path.endsWith("/report"))
      return respond({
        available: true,
        status: reportStatus,
        report: {
          verdict: "escalate",
          summary: "测试报告，待人工复核",
          markdown: "测试报告正文",
          missing_docs: [],
        },
        html_url: "/api/v2/runs/fixture-run/report.html",
        markdown_url: "/api/v2/runs/fixture-run/report.md",
      });
    if (path.endsWith("/policies"))
      return respond({
        items: [
          {
            policy_id: "policy-001",
            title: "合成口径草案",
            check_id: "C01",
            status: policyStatus,
            version: 1,
            rationale: "测试人工裁决来源",
            source_decision_ids: ["decision-001"],
            when: {},
            effect: "pass",
          },
        ],
        count: 1,
      });
    if (path.endsWith("/dry-run"))
      return respond({
        items: [
          {
            case_id: "fixture-case",
            before: "needs_human",
            after: "pass",
            changed: true,
          },
        ],
        count: 1,
        scope: "session_history",
      });
    if (path.endsWith("/experiences"))
      return respond({
        items: [
          {
            id: "experience-001",
            skill_id: "contract-review",
            context: "合成样例",
            source: "run",
            status: experienceStatus,
            version: 1,
            change: { content: "先核查合同签署页，再进行金额比较。" },
            reason: "",
          },
        ],
        count: 1,
      });
    if (path.endsWith("/approve")) {
      experienceStatus = "active";
      return respond({ status: experienceStatus });
    }
    return respond(
      { detail: { message: `Unexpected fixture request: ${path}` } },
      404,
    );
  });
  return calls;
}

test("shows evidence and binds each human decision to the prepared operation", async ({
  page,
}) => {
  const calls = await reviewFixture(page);
  await page.goto("/runs/fixture-run");
  await expect(page.getByText("测试注入运行", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "D01:P1:L1", exact: true }).click();
  await expect(page.getByLabel("证据区域")).toBeVisible();
  await expect(page.getByRole("list", { name: "原文行号" })).toContainText(
    "合成合同金额壹佰万元",
  );
  await page.getByText("处理此项", { exact: true }).click();
  await page.getByLabel("裁决动作").selectOption("OVERRIDE_PASS");
  await page.getByLabel("裁决理由").fill("核对合成原文与合同条款后通过");
  await page.getByRole("button", { name: "核对并确认裁决" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("核对合成原文与合同条款后通过");
  expect(
    calls.filter((item) => item.path.includes("/confirmations/")),
  ).toHaveLength(0);
  await dialog.getByLabel("审核员姓名").fill("测试审核员");
  await dialog.getByRole("button", { name: "确认执行本次操作" }).click();
  await expect(dialog).not.toBeVisible();
  expect(
    calls.find((item) => item.path.includes("/confirmations/")),
  ).toMatchObject({
    csrf: "fixture-csrf",
    body: {
      approved: true,
      reviewer: "测试审核员",
      args_sha: "fixture-argument-binding",
      resource_version: "fixture-version-1",
    },
  });
  await page.getByRole("button", { name: "审核意见书", exact: true }).click();
  await expect(page.getByRole("link", { name: "HTML 意见书" })).toHaveAttribute(
    "href",
    "/api/v2/runs/fixture-run/report.html",
  );
  await page.getByRole("button", { name: "核对并确认定稿" }).click();
  await expect(page.getByRole("dialog")).toContainText("确认意见书定稿");
  await page.getByRole("dialog").getByLabel("审核员姓名").fill("测试审核员");
  await page.getByRole("button", { name: "确认执行本次操作" }).click();
  await expect(page.getByText("已定稿", { exact: true })).toBeVisible();
});

test("keeps stale confirmation open and does not report success", async ({
  page,
}) => {
  await reviewFixture(page, true);
  await page.goto("/runs/fixture-run");
  await page.getByText("处理此项", { exact: true }).click();
  await page.getByLabel("裁决理由").fill("测试过期版本");
  await page.getByRole("button", { name: "核对并确认裁决" }).click();
  await page.getByRole("dialog").getByLabel("审核员姓名").fill("测试审核员");
  await page.getByRole("button", { name: "确认执行本次操作" }).click();
  await expect(page.getByRole("dialog").getByRole("alert")).toContainText(
    "审核状态已更新",
  );
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).not.toBeVisible();
});

test("previews policy, confirms activation, approves experience and starts next case", async ({
  page,
}) => {
  const calls = await reviewFixture(page);
  await page.goto("/runs/fixture-run");
  await page.getByRole("button", { name: "口径与经验", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "核对并批准生效" }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "预览影响" }).click();
  await expect(page.getByText("历史案件影响预览")).toBeVisible();
  await page.getByRole("button", { name: "核对并批准生效" }).click();
  await page.getByRole("dialog").getByLabel("审核员姓名").fill("测试审核员");
  await page.getByRole("button", { name: "确认执行本次操作" }).click();
  await expect(page.getByRole("dialog")).not.toBeVisible();
  const experience = page
    .getByRole("heading", { name: "方法经验", exact: true })
    .locator("xpath=ancestor::section");
  await experience.getByLabel("审核员", { exact: true }).fill("测试审核员");
  await experience.getByLabel("审批理由").fill("步骤清楚，批准合成样例经验");
  await experience.getByRole("button", { name: "批准经验" }).click();
  await expect(experience.getByText("已生效", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "使用已批准口径开始下一笔" }).click();
  await page.getByRole("button", { name: "选择 下一笔样例" }).click();
  await page.getByRole("button", { name: "开始实时审核", exact: true }).click();
  await expect(page).toHaveURL("/runs/next-run");
  expect(calls.find((item) => item.path === "/runs")?.body).toMatchObject({
    sample_id: "dev-002",
    review_date: "2026-09-11",
    inherit_run_id: "fixture-run",
  });
});

test("keeps the workbench within a small screen and captures a labeled test preview", async ({
  page,
}) => {
  await reviewFixture(page);
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/runs/fixture-run");
  await expect(
    page.getByRole("heading", { name: "交互测试样例", exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.setViewportSize({ width: 1440, height: 1080 });
  await page.screenshot({
    path: "test-results/workbench-contract-preview.png",
    fullPage: true,
  });
});

test("record replay is explicitly labeled, read only, and has playback controls", async ({
  page,
}) => {
  const calls = await reviewFixture(page);
  await page.goto("/runs/fixture-run/replay");
  await expect(page.getByText(/回放：.*测试注入记录/)).toBeVisible();
  await expect(
    page.getByRole("button", { name: "确认执行本次操作" }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "下一条" }).click();
  await expect(page.getByText("已播放 1 / 2 条")).toBeVisible();
  await page.getByRole("button", { name: "播放记录" }).click();
  await expect(page.getByText("已播放 2 / 2 条")).toBeVisible();
  expect(calls).toHaveLength(0);
});

test("reset requires a clear confirmation before deleting only the selected run", async ({
  page,
}) => {
  const calls = await reviewFixture(page);
  await page.goto("/runs/fixture-run");
  page.once("dialog", (dialog) => dialog.dismiss());
  await page.getByRole("button", { name: "清理本次演示", exact: true }).click();
  expect(calls.some((item) => item.path.endsWith("/reset"))).toBe(false);
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "清理本次演示", exact: true }).click();
  await expect(page).toHaveURL("/");
  expect(calls.filter((item) => item.path.endsWith("/reset"))).toHaveLength(1);
});

test("split documents navigate only their original source pages", async ({
  page,
}) => {
  await reviewFixture(page);
  await page.route("**/api/v2/runs/fixture-run/documents", (route) =>
    route.fulfill({
      json: {
        items: [
          {
            id: "D01",
            doc_id: "doc-001",
            file_name: "合并扫描件.pdf",
            doc_type: "loan_contract",
            pages: 7,
            version_label: "v1",
            source_pages: [3, 5],
          },
        ],
        count: 1,
      },
    }),
  );
  await page.route(
    /\/api\/v2\/runs\/fixture-run\/documents\/D01\/pages\/[35]$/,
    (route) =>
      route.fulfill({
        json: {
          doc_id: "D01",
          page: Number(route.request().url().split("/").at(-1)),
          width: 400,
          height: 500,
          lines: [],
          image_url: "/api/v2/runs/fixture-run/page-image",
          warning: "尚无可用的原文行号",
        },
      }),
  );
  await page.goto("/runs/fixture-run");
  await expect(page.getByText("原文第 3 页 · 1 / 2")).toBeVisible();
  await expect(page.getByRole("button", { name: "上一页" })).toBeDisabled();
  await page.getByRole("button", { name: "下一页" }).click();
  await expect(page.getByText("原文第 5 页 · 2 / 2")).toBeVisible();
  await expect(page.getByRole("button", { name: "下一页" })).toBeDisabled();
  await expect(page.getByText("尚无可用的原文行号")).toBeVisible();
});

test("finished execution awaiting a human keeps decisions but hides inactive controls", async ({
  page,
}) => {
  await reviewFixture(page);
  await page.route("**/api/v2/runs/fixture-run", async (route) =>
    route.fulfill({
      json: {
        run: {
          id: "fixture-run",
          case_id: "fixture-case",
          status: "awaiting_human",
          mode: "flow",
          source_label: "已结束等待人审",
          created_at: "2026-12-07T02:00:00Z",
          updated_at: "2026-12-07T02:01:00Z",
          finished_at: "2026-12-07T02:01:00Z",
          execution_active: false,
          tokens_in: 0,
          tokens_out: 0,
          usage_status: "unknown",
          model_executed: true,
          execution: "real_sdk",
          queue_position: null,
          message: "",
        },
        case: {},
        confirmations: [],
        events_cursor: 1,
      },
    }),
  );
  await page.goto("/runs/fixture-run");
  await expect(page.getByRole("button", { name: "新建重试" })).toBeVisible();
  await expect(
    page.getByRole("link", { name: "记录回放", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "停止运行" })).toHaveCount(0);
  await expect(page.getByLabel("补充说明", { exact: true })).toHaveCount(0);
  await expect(page.getByText("处理此项", { exact: true })).toBeVisible();
  await expect(page.getByText("token 用量未完整记录")).toBeVisible();
});

test("edits report summary with explicit refresh and keeps finalization separate", async ({ page }) => {
  const calls = await reviewFixture(page);
  await page.goto("/runs/fixture-run");
  await page.getByRole("button", { name: "审核意见书", exact: true }).click();
  await page.getByLabel("人工审核摘要").fill("人工编辑的合成审核摘要");
  await page.getByLabel("同时刷新受影响的检查").check();
  await page.getByRole("button", { name: "保存并重新生成草稿" }).click();
  await expect(page.getByRole("status").filter({ hasText: "草稿已保存" })).toBeVisible();
  expect(calls.find(call => call.path.endsWith("/report"))?.body).toMatchObject({
    summary: "人工编辑的合成审核摘要", refresh_stale: true,
  });
  expect(calls.some(call => call.path.endsWith("/actions"))).toBeFalsy();
});

test("explains actual rejection reason and accepted corrections on the live timeline", async ({ page }) => {
  await reviewFixture(page);
  await page.route("**/api/v2/runs/fixture-run/events", route => route.fulfill({
    contentType: "text/event-stream", body: [
      { id: 1, at: "2026-12-09T01:00:00Z", kind: "tool_result", role: "doc_clerk", title: "字段提交结果", data: { tool_name: "mcp_lr_fields_submit", ok: true, submission_outcomes: [{ key: "credit_limit", accepted: false, reason_code: "E_UNGROUNDED" }] } },
      { id: 2, at: "2026-12-09T01:00:01Z", kind: "tool_result", role: "doc_clerk", title: "字段更正提交", data: { tool_name: "mcp_lr_fields_submit", ok: true, submission_outcomes: [{ key: "credit_limit", accepted: true, reason_code: "" }] } },
    ].map(item => `id: ${item.id}\nevent: update\ndata: ${JSON.stringify(item)}\n\n`).join(""),
  }));
  await page.goto("/runs/fixture-run");
  await page.getByRole("button", { name: "协作时间线" }).click();
  await expect(page.getByText("受理 0 项 · 拒收 1 项，拒收值未进入审核事实。")).toBeVisible();
  await expect(page.getByText(/引用原文不能支持所填值/)).toBeVisible();
  await expect(page.getByText("受理 1 项 · 拒收 0 项。")).toBeVisible();
});

test("evaluation comparison keeps missing values and exposes E1-E6 initial versus final counts", async ({ page }) => {
  await reviewFixture(page);
  const base = { id: "compare", label: "orchestration-comparison-v2", kind: "comparison", source: "/api/v2/evaluations/compare", profile: "", model_executed: false, models: null, created_at: null, sample_count: 6, run_count: 6, execution: "not_run", limitations: ["独立前端契约夹具，非真实模型成果"] };
  await page.route("**/api/v2/evaluations", route => route.fulfill({ json: { items: [
    { ...base, metrics: { "team.verdict_accuracy": { mean: null, observed: 0, total: 6, missing_reasons: ["模型未运行"] }, "flow.verdict_accuracy": { mean: 0, observed: 6, total: 6 } }, cases: [] },
    { ...base, id: "evolution", label: "evolution-agents-v2", kind: "evolution", policy_learning: false, metrics: {}, cases: Array.from({ length: 6 }, (_, i) => ({ case_id: `evolution-00${i + 1}`, run: { status: "not_configured" }, initial_manual_counts: i === 0 ? { all: 9, semantic: 2 } : null, metrics: { evolution_manual_items: { value: 0, observed: true } } })) },
  ], count: 2 } }));
  await page.goto("/evaluations");
  await expect(page.getByRole("table", { name: "编排消融对照" })).toContainText("未观测");
  await expect(page.getByRole("table", { name: "编排消融对照" })).toContainText("0 / 6");
  await expect(page.getByRole("table", { name: "编排消融对照" })).toContainText("6 / 6");
  const sequence = page.getByRole("table", { name: "E1–E6 人工待办序列" });
  await expect(sequence).toContainText("初始全部人工");
  await expect(sequence).toContainText("初始语义人工");
  await expect(sequence.getByRole("row").filter({ hasText: "evolution-001" })).toContainText("9");
  await expect(sequence.getByRole("row").filter({ hasText: "evolution-002" })).toContainText("未记录");
  await expect(page.getByText("口径学习关闭（消融）", { exact: true })).toBeVisible();
});

test("role token cards use observed role model calls only", async ({ page }) => {
  await reviewFixture(page);
  const event = { id: 1, at: "2026-12-09T01:00:00Z", kind: "model_call", role: "doc_clerk", title: "model_call", data: { call_id: "observed-call", input_tokens: 12, output_tokens: 3 } };
  await page.route("**/api/v2/runs/fixture-run/events", route => route.fulfill({ contentType: "text/event-stream", body: `id: 1\nevent: update\ndata: ${JSON.stringify(event)}\n\n` }));
  await page.goto("/runs/fixture-run");
  const grid = page.getByRole("region", { name: "六角色协作状态" });
  await expect(grid.getByRole("article").filter({ hasText: "单据录入员" })).toContainText("输入 12 / 输出 3 tokens");
  await expect(grid.getByRole("article").filter({ hasText: "合同审查员" })).toContainText("角色用量未记录");
});
