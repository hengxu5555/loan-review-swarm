# 复赛 Web 工作台与部署

本轮入口为 `loanreview.web.app:create_app` 和 `web/src/final/`，接口前缀 `/api/v2`。旧 `loanreview.api` 不承接新 Web。后端只启动 **1 个 Uvicorn worker**，应用内允许最多 2 笔审核并发，其余排队。每笔审核使用独立材料副本、数据库、openJiuwen 运行状态和 MCP 子进程。

## 本机启动

需要 Docker Engine 与 Compose v2+。从仓库根目录运行：

```bash
mkdir -p .local
chmod 700 .local
test -e .local/demo.env || cp deploy/.env.example .local/demo.env
chmod 600 .local/demo.env
# 在本机编辑 .local/demo.env，填写 LR_WEB_ACCESS_PASSWORD。
# 模型可以暂留空；未配置时不会允许开始实时审核。
./deploy/up.sh
```

浏览器打开 `http://127.0.0.1:8000`。端口冲突时 `LR_WEB_PORT=8088 ./deploy/up.sh`。此脚本使用 `--env-file /dev/null`，不会自动把根目录旧 `.env` 混入 Compose 插值；应用变量只来自明确指定的部署文件。指定另一文件可设置 `LR_DEPLOY_ENV_FILE`。

Docker 只需干净源码与 Docker Engine/Compose：独立构建阶段生成固定 dev/evolution，白名单导出原文文档与公开索引，运行镜像不含生成器、答案、场景说明或封存材料，也不复制宿主 data。本仓库已附带 26 个合成案例的中性索引和 283 份 PDF。源码启动时请直接使用，勿覆盖数据目录。仅在独立验证目录需要生成评分夹具时，按 [隔离复现说明](../LOCAL_REPRODUCTION.md) 操作。不要改成 `COPY . /app`。

本机不用容器时：

```bash
uv sync --frozen
cd web
npm ci
npm run build
cd ..
# 仅使用自己在本机配置的部署文件。切勿把配置内容作为命令参数。
uv run python scripts/run_local.py -m uvicorn loanreview.web.app:create_app --factory --env-file .local/demo.env --host 127.0.0.1 --port 8000 --workers 1
```

开发前端 `cd web && npm run dev` 代理 `/api` 到本机 8000；生产直接由 FastAPI 服务构建产物，不依赖 Vite。

## 模型和可观测状态

SDK 固定 `openJiuwen==0.1.22`，主模型/读取模型使用 `LR_MODEL_MAIN__*`、`LR_MODEL_READER__*`。判定与 VLM 使用对应别名，工具内模型请求还要显式 `LR_TOOL_MODELS_ENABLED=true`。配置文件中没有默认密钥，也没有自动切换到模拟结果的逻辑。

健康接口 `GET /api/v2/health` 不返回凭据。`models_configured=true` 仅表示配置齐全。2026-12-22 首次接入百炼的范围见[联调记录](delivery/real-model-20261222.md)。后续[合成案实测](delivery/swarmflow-dev001-20261222.md)通过 SwarmFlow 完成 20 项检查并交给参赛负责人核对。单案数据不足以推断稳定性、模型排名或日常额度。

### 分单据审核与断点续跑

选择 **SwarmFlow 固定编排**，设置 `LR_FLOW_SEGMENT_DOCUMENTS=true` 后重启工作台。每份物理文件单独分配给单据录入员，附件沿用原页码。每段都校验分类、必填回执及合同签章记录。该功能默认关闭。

12 月 22 日专用本地实例的每轮停止阈值为 `SWARM_TOKEN_BUDGET=3000000`，单轮时限为 `SWARM_CASE_TIMEOUT_S=900`。每日轮次上限为 `LR_WEB_DAILY_RUNS=12`，每日用量告警为 `LR_WEB_DAILY_TOKEN_BUDGET=600000`。告警不会中断审核，阈值按服务商回执检查，可能越过单次停止阈值。仅在明确启用计费模型并安排足够预算后使用。每次续跑单独占用一次启动额度，工作台累计展示本案用量。

原会话中，已停止的失败 dev 样例可以点 **从已有成果续跑**。服务端校验原件、隔离副本和已登记文件的指纹，确认没有人审或报告资产后新建 SDK 运行并签发新凭据。只有已核实且依赖未过期的完整检查组可以直接沿用。保留旧记录，重复请求和跨会话请求会拒绝。上传件、已进入人审的案件以及已定稿案件不能用此入口。**新建重试** 仍会新建独立案件库。

SDK 的团队存储由 `openjiuwen[sqlite]==0.1.22` 提供。旧环境升级后要按新锁文件重新同步。工具模型请求使用 `LLM_TIMEOUT_SECONDS`，默认 45 秒。扫描页转写可能超过这个时间，本轮本地试跑设为 115 秒。单案总时限仍为 900 秒。若请求中断且无法核实用量，系统停止该次审核，保留已验证的记录。用量未知的请求仍可能产生费用。

可选 OCR：`LR_INSTALL_TESSERACT=true ./deploy/up.sh` 构建带中文 Tesseract 的镜像，再在本机部署文件设置 `OCR_BACKEND=tesseract`。默认镜像不开启 OCR；扫描页没有可用缓存时证据页显示原图和提示，不在浏览操作中隐式调用 OCR/VLM。VLM 验收仍需真实服务。

## 访问、反向代理与持久化

服务只映射到宿主 `127.0.0.1`，共享访问口令产生独立 HttpOnly/SameSite 会话。不同会话无法读取或裁决对方的运行，写请求还校验 CSRF。重新登录产生新会话，旧会话不是共享公开档案。

公开部署前按方案完成负责人审阅，开通域名/证书，并填写：

```dotenv
LR_WEB_SECURE_COOKIE=true
LR_WEB_PUBLIC_ORIGIN=https://实际演示域名
```

使用宿主 Caddy 时可从 `deploy/Caddyfile.example` 改写，`DEMO_DOMAIN` 由部署环境提供，反代指向本机 8000，关闭 SSE 缓冲。HTTPS 终止后的 Origin 以明确配置的公开地址校验；不把任意转发头当作可信来源。勿将 8000 直接暴露到公网。域名、证书、反代和公网地址尚未实际开通，不能把此手册视为云部署验收。

Compose 为服务配置自动重启、健康探针、4 GiB 内存/2 CPU/256 PID 上限和 10 MB × 3 日志轮转。状态保存在命名卷 `lr_web_state`；重启后会话与事件恢复，未结束的审核标为失败，中断确认失效，不能用旧批准继续执行。`docker compose --env-file /dev/null down` 保留卷；不要随意加 `--volumes`。

“清理本次演示”仅删除当前会话选定的一笔运行及其材料副本，先取消任务再删除；每日额度不会因此归零。需要保留的意见书请先导出。

## 验收范围

前端契约测试：`cd web && npm run test:e2e`；后端：`python -m pytest tests/web tests/test_container_delivery.py -q`。测试注入运行有显式标识；这些测试只证明交互/权限/边界，不计入真实模型效果。

回放读取本会话已经结束的持久事件，显示原执行类型和日期，支持逐条播放、暂停和进度定位，不重新调用模型。没有真实模型运行记录时，不会出现伪造的真实回放。

12 月 9 日已有 40 分钟三会话轮流操作记录，角色和审核员均为模拟。真实模型下两个演示案件各连续 3 次、三位评委轮流完成全流程、成本与耗时、独立机器 15 分钟部署以及外网 HTTPS 仍待验证。旧镜像的验收结果只对应当时的依赖锁。
