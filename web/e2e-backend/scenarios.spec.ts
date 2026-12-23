import { expect, test, type Page } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

// No page.route or response fixtures: every browser request reaches the real
// FastAPI app; only the role planner is explicitly injected as a digital-page script.
const output = path.resolve(process.env.LR_WEB_E2E_OUT ?? "../var/web-20261209", "screenshots");
async function shot(page: Page, name: string) {
  await mkdir(output, { recursive: true });
  await page.screenshot({ path: path.join(output, name + ".png"), fullPage: false });
  await page.waitForTimeout(700);
}
async function confirm(page: Page) {
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("审核员姓名").fill("脚本演示审核员");
  await dialog.getByRole("button", { name: "确认执行本次操作" }).click();
  await expect(dialog).not.toBeVisible();
}
async function state(page: Page, rid: string) {
  return (await page.request.get(`/api/v2/runs/${rid}`)).json();
}
async function finishPending(page: Page, rid: string) {
  await page.getByRole("button", { name: "检查与证据", exact: true }).click();
  await page.getByRole("combobox", { name: "显示", exact: true }).selectOption("needs_human");
  for (let i = 0; i < 40; i++) {
    const data = await state(page, rid);
    if (!data.run.execution_active && data.case.case.pending_count === 0) break;
    const first = page.locator("article.finding").first();
    if (await first.count() === 0) { await page.waitForTimeout(500); continue; }
    await first.getByText("处理此项", { exact: true }).click();
    await first.getByLabel("裁决动作").selectOption("REQUEST_DOCS");
    await first.getByLabel("裁决理由").fill("synthetic 脚本演示：未知项要求补充证据，不作为真实业务审核结论。");
    await first.getByRole("button", { name: "核对并确认裁决" }).click();
    if (i === 0) await shot(page, "a-04-human-confirmation");
    await confirm(page);
    await page.waitForTimeout(450);
  }
  await expect.poll(async () => (await state(page, rid)).case.case.pending_count, { timeout: 20_000 }).toBe(0);
  await expect.poll(async () => (await state(page, rid)).run.execution_active).toBe(false);
}

test("A/B: real backend, scripted roles, browser decisions and approved policy reuse", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto("/");
  await page.getByLabel("访问口令").fill("synthetic-browser-validation");
  await page.getByRole("button", { name: "进入审核工作台" }).click();
  await expect(page.getByText("脚本演示 · 模型未运行", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "选择 合成开发案件 dev-001", exact: true }).click();
  await page.getByLabel("审核基准日").fill("2026-09-10");
  await shot(page, "a-01-case-selection");
  await page.getByRole("button", { name: "开始脚本演示" }).click();
  await expect(page).toHaveURL(/\/runs\/[a-f0-9]{32}$/);
  const rid = page.url().split("/").pop()!;
  await expect.poll(async () => (await state(page, rid)).run.status, { timeout: 30_000 }).toBe("awaiting_human");
  await page.getByRole("button", { name: "协作时间线", exact: true }).click();
  await page.getByLabel("时间线筛选").selectOption("fields");
  const rejection = page.locator(".timeline li").filter({ hasText: "E_UNGROUNDED" }).first();
  await expect(rejection).toBeVisible();
  await rejection.scrollIntoViewIfNeeded();
  await shot(page, "a-02-rejection-correction");
  await page.getByRole("button", { name: "检查与证据", exact: true }).click();
  await page.getByRole("combobox", { name: "显示", exact: true }).selectOption("needs_human");
  const purpose = page.locator("article.finding").filter({ hasText: "C-USE-002" }).first();
  await purpose.scrollIntoViewIfNeeded();
  const links = purpose.locator(".evidence-links button");
  if (await links.count()) {
    await links.first().click();
    await expect(page.locator(".page-image img")).toHaveAttribute("src", /documents\/D08\/pages\/1\/image/);
    await expect.poll(() => page.locator(".page-image img").evaluate((image: HTMLImageElement) => image.complete && image.naturalWidth > 0)).toBe(true);
    await expect(page.getByLabel("证据区域")).toBeVisible();
  }
  await shot(page, "a-03-source-evidence");
  await purpose.getByText("处理此项", { exact: true }).click();
  await purpose.getByLabel("裁决动作").selectOption("OVERRIDE_PASS");
  await purpose.getByLabel("裁决理由").fill("synthetic 脚本演示：以本案原文采购标的构造受限口径，仅验证审批与复用流程。");
  await purpose.getByLabel("允许基于本次裁决起草审核口径").check();
  await purpose.getByRole("button", { name: "核对并确认裁决" }).click();
  await shot(page, "b-01-policy-source-decision");
  await confirm(page);
  await finishPending(page, rid);
  await page.getByRole("button", { name: "审核意见书", exact: true }).click();
  await page.getByLabel("人工审核摘要").fill("synthetic 本地流程演示：逐项模拟人工裁决，未知签章要求补证；模型未运行。审批与结论仅用于测试。");
  await page.getByRole("button", { name: "保存并重新生成草稿" }).click();
  await expect(page.getByRole("status").filter({ hasText: "草稿已保存" })).toBeVisible();
  await page.getByLabel("人工审核摘要").scrollIntoViewIfNeeded();
  await shot(page, "a-05-report-draft");
  await page.getByRole("button", { name: "核对并确认定稿" }).click();
  await confirm(page);
  await expect(page.getByText("已定稿", { exact: true })).toBeVisible();
  await expect(page.getByLabel("人工审核摘要")).toHaveCount(0);
  await shot(page, "a-06-report-finalized");
  const html = await page.request.get(`/api/v2/runs/${rid}/report.html`);
  expect(html.ok()).toBeTruthy();
  expect(await html.text()).toContain("synthetic 本地流程演示");
  await page.getByRole("button", { name: "口径与经验", exact: true }).click();
  const policy = page.locator(".asset-card").filter({ hasText: "P-0001" }).first();
  await policy.getByRole("button", { name: "预览影响" }).click();
  await policy.getByText("历史案件影响预览", { exact: true }).click();
  await shot(page, "b-02-policy-preview");
  await policy.getByRole("button", { name: "核对并批准生效" }).click();
  await confirm(page);
  await expect(policy.getByText("已生效", { exact: true })).toBeVisible();
  await shot(page, "b-03-policy-approved");
  await page.getByRole("link", { name: "使用已批准口径开始下一笔" }).click();
  await page.getByRole("button", { name: "选择 合成开发案件 dev-002", exact: true }).click();
  await page.getByLabel("审核基准日").fill("2026-09-10");
  await page.getByRole("button", { name: "开始脚本演示" }).click();
  await expect(page).toHaveURL(/\/runs\/[a-f0-9]{32}$/);
  const next = page.url().split("/").pop()!;
  expect(next).not.toBe(rid);
  await expect.poll(async () => (await state(page, next)).run.status, { timeout: 30_000 }).toBe("awaiting_human");
  const finding = page.locator("article.finding").filter({ hasText: "C-USE-002" }).first();
  await finding.scrollIntoViewIfNeeded();
  await expect(finding).toContainText("适用口径 P-0001");
  await expect(finding.getByText("通过", { exact: true })).toBeVisible();
  await shot(page, "b-04-next-case-policy-hit");
  const inherited = await page.request.get(`/api/v2/runs/${next}/assets-provenance`);
  expect((await inherited.json()).policies[0].source_decisions[0].promote_to_policy).toBe(true);
  await writeFile(path.join(output, "browser-evidence.json"), JSON.stringify({
    execution: "scripted_roles_real_backend_browser", model_executed: false,
    source_run: rid, inherited_run: next, browser_errors: errors, recorded_at: new Date().toISOString(),
    checks: ["actual_tool_rejection", "browser_confirmations", "report_edit_and_finalize", "policy_preview_approve", "frozen_policy_inheritance"],
  }, null, 2));
  expect(errors).toEqual([]);
  await page.getByRole("button", { name: "停止运行" }).click();
});
