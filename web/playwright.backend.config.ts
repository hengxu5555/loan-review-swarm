import { defineConfig } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Explicit source checkout interpreter; no dependency on a private upgrade folder.
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const python = process.env.LR_TEST_PYTHON ?? path.join(root, ".venv/bin/python");
const quote = (value: string) => "'" + value.replaceAll("'", "'\"'\"'") + "'";
const output = process.env.LR_WEB_E2E_OUT ?? path.join(root, "var/web-20261209");
const home = process.env.LR_WEB_E2E_HOME ?? path.join(root, "var/web-acceptance-browser-20261209");
const port = Number(process.env.LR_WEB_E2E_PORT ?? "18740");
if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error("Invalid test port");
export default defineConfig({
  testDir: "./e2e-backend", fullyParallel: false, workers: 1, timeout: 240_000,
  outputDir: path.join(output, "browser-results"),
  use: { baseURL: `http://127.0.0.1:${port}`, viewport: { width: 1920, height: 1080 },
    video: { mode: "on", size: { width: 1920, height: 1080 } }, screenshot: "only-on-failure" },
  webServer: {
    cwd: root,
    command: `${quote(python)} -m uvicorn deploy.scripted_web:create_app --factory --host 127.0.0.1 --port ${port} --no-access-log`,
    env: { PYTHONPATH: `${path.join(root, "src")}:${root}`, LR_ACCEPTANCE_HOME: home },
    url: `http://127.0.0.1:${port}/api/v2/health`, reuseExistingServer: false, timeout: 30_000,
  },
});
