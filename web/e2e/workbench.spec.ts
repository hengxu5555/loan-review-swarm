import { expect, test, type Page } from "@playwright/test";

// Explicit API fixtures exercise the UI contract. They are never served by the app.
async function fixture(page: Page, configured = false) {
  let authenticated = false;
  await page.route("**/api/v2/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace("/api/v2", "");
    const respond = (json: unknown, status = 200) =>
      route.fulfill({ status, json });
    if (path === "/health")
      return respond({
        status: "ok",
        models_configured: configured,
        access_configured: true,
        runtime: "real_sdk",
        max_concurrency: 2,
        limitations: [],
      });
    if (path === "/session") {
      if (request.method() === "POST") authenticated = true;
      if (request.method() === "DELETE") authenticated = false;
      return authenticated
        ? respond({
            session_id: "test-session",
            csrf_token: "test-csrf",
            expires_at: "2099-01-01T00:00:00Z",
          })
        : respond(
            { detail: { code: "UNAUTHORIZED", message: "请先登录" } },
            401,
          );
    }
    if (!authenticated)
      return respond({ detail: { message: "请先登录" } }, 401);
    if (path === "/budget")
      return respond({
        date: "2026-12-07",
        timezone: "UTC",
        used_tokens: 0,
        budget_tokens: null,
        status: "not_configured",
        usage_origin: "observed",
        limitation: "token观测值不是费用结算",
      });
    if (path === "/samples")
      return respond({
        items: [
          {
            id: "dev-001",
            label: "开发样例 001",
            description: "合成放款材料",
            split: "dev",
            review_date: "2026-09-10",
            problem_types: ["金额核对"],
          },
        ],
        count: 1,
      });
    if (path === "/runs" && request.method() === "GET")
      return respond({ items: [], count: 0 });
    if (path === "/runs")
      return respond(
        {
          detail: {
            code: "MODEL_NOT_CONFIGURED",
            message: "请先配置主模型和读取模型",
          },
        },
        503,
      );
    return respond({ items: [], count: 0 });
  });
}

test("requires session and clearly reports unavailable real models", async ({
  page,
}) => {
  await fixture(page);
  await page.goto("/");
  await page.getByLabel("访问口令").fill("test-password");
  await page.getByRole("button", { name: "进入审核工作台" }).click();
  await expect(
    page.getByRole("heading", { name: "开始一笔审核" }),
  ).toBeVisible();
  await expect(page.getByText("真实模型尚未配置")).toBeVisible();
  await expect(page.getByText("每日 token 告警阈值尚未设置")).toBeVisible();
  await page.getByRole("button", { name: "选择 开发样例 001" }).click();
  await expect(page.getByLabel("审核基准日")).toHaveValue("2026-09-10");
  await expect(
    page.getByRole("button", { name: "开始实时审核", exact: true }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "退出" }).click();
  await expect(page.getByLabel("访问口令")).toBeVisible();
});

test("shows server failure without inventing a successful run", async ({
  page,
}) => {
  await fixture(page, true);
  await page.goto("/");
  await page.getByLabel("访问口令").fill("test-password");
  await page.getByRole("button", { name: "进入审核工作台" }).click();
  await page.getByRole("button", { name: "选择 开发样例 001" }).click();
  await page.getByRole("button", { name: "开始实时审核", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText(
    "请先配置主模型和读取模型",
  );
  await expect(page).toHaveURL("/");
});
