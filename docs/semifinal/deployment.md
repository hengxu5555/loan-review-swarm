# 放款审核蜂群：部署与操作

团队：奔向AGI。日期：2026-12-09。主入口是中文 Web 工作台，API 为 `/api/v2`。源码仓库地址和公开体验地址待负责人确定，本文不包含共享口令或任何密钥。

## 环境要求

| 项目 | 要求与已验证范围 |
| --- | --- |
| Python | 3.11，项目限制 `<3.12`；按 `uv.lock` 安装 |
| openJiuwen | 固定 0.1.22，显式保留 OTLP exporter 依赖 |
| Node | 容器采用 Node 22，使用 `npm ci` 与锁文件 |
| 容器 | Docker Engine / Desktop、Compose v2；arm64 与本机模拟 amd64 已测 |
| 资源 | Compose 上限 4 GiB 内存、2 CPU、256 PID；另需 Docker 本身资源 |
| 网络 | 首次下载依赖需要网络；真实模型需要已配置 API 服务 |
| 本地存储 | 需要存放合成材料、文档页图、运行库与审计事件 |

仅启动和浏览不需要模型账号，未配置模型时“开始审核”不可用，不自动生成模拟结果。

## 源码模式准备合成材料

在源码根目录运行：

```bash
uv sync --frozen
uv run python -m datagen.build --out data/v2
```

默认只生成 20 个 dev 和 6 个 evolution 案件，不生成封存 test。材料由代码生成，均为 synthetic；不要替换成真实客户文件用于公开演示。源码方式需要先生成材料。Docker 在独立构建阶段生成固定 dev/evolution，只将文档与经过白名单筛选的公开索引复制到运行镜像，不依赖宿主 Python、Node 或预生成数据。切勿为普通部署运行封存评测入口。

## Docker 一键启动

```bash
mkdir -p .local
cp deploy/.env.example .local/demo.env
chmod 600 .local/demo.env
# 仅在本机编辑部署文件，设置 LR_WEB_ACCESS_PASSWORD
./deploy/up.sh
```

浏览器打开 `http://127.0.0.1:8000`。端口冲突时运行 `LR_WEB_PORT=8088 ./deploy/up.sh`。另一个配置文件用 `LR_DEPLOY_ENV_FILE` 指定。脚本显式使用 `--env-file /dev/null`，不会把根目录旧 `.env` 自动用于 Compose 插值。

`deploy/up.sh` 构建前端与服务、启动并等待健康。容器以非 root 身份运行，端口只映射回环地址，持久化到命名卷。默认 OCR 关闭。要安装本地中文 OCR，可用 `LR_INSTALL_TESSERACT=true ./deploy/up.sh`，并在配置中明确启用 `OCR_BACKEND=tesseract`。安装成功不代表识别率达标。

## 源码启动

```bash
uv sync --frozen
cd web
npm ci
npm run build
cd ..
# 在当前进程环境中安全配置 LR_WEB_ACCESS_PASSWORD 和需要的模型别名
PYTHONPATH=src:. uv run uvicorn loanreview.web.app:create_app --factory --host 127.0.0.1 --port 8000 --workers 1
```

必须单 worker，运行队列和并发控制由应用管理。开发时 `cd web && npm run dev` 默认使用 5173，代理 API 到 8000；生产服务不依赖 Vite。更换 Python 环境后直接使用该环境解释器，MCP 子进程跟随父进程，不混用旧 `.venv`。

## 配置项

### 终端备用入口

Web 不可用时，可在已配置模型与预算的源码环境中执行：

```bash
uv run python scripts/run_local.py -m loanreview.harness.run_case \
  --spawn-mcp --case-dir data/v2/dev/dev-001
```

此入口使用同一六角色 Harness 和业务工具，并管理本地 MCP 生命周期。终端出现敏感操作时，审核员核对工具名与参数后，必须明确输入 `APPROVE` 并填写姓名；回车、EOF 或其他输入均不批准。补充消息不替代逐次审批。模型配置不完整时返回 `not_configured`，不会自动使用脚本数据。终端属于本地可信人审入口，勿将它当作无人值守自动批准任务。

### 环境变量

| 配置 | 用途与默认行为 |
| --- | --- |
| `LR_WEB_ACCESS_PASSWORD` | 必填。空值时拒绝登录。不要写入作品包或截图 |
| `LR_MODEL_MAIN__PROVIDER/API_BASE/API_KEY/MODEL` | 主审与审查成员模型，四个字段在本机填写 |
| `LR_MODEL_READER__PROVIDER/API_BASE/API_KEY/MODEL` | 单据录入模型 |
| `LR_MODEL_JUDGE__PROVIDER/API_BASE/API_KEY/MODEL` | 工具内语义判定模型 |
| `LR_MODEL_VLM__PROVIDER/API_BASE/API_KEY/MODEL` | 扫描页转写与视觉模型 |
| `LR_TOOL_MODELS_ENABLED` | 默认 false，工具内模型须显式开启 |
| `LR_SKILL_EVOLUTION_ENABLED` | 默认 false，方法经验演进开关 |
| `OCR_BACKEND` | none / tesseract / vlm，默认 none |
| `SWARM_TOKEN_BUDGET` | 默认 600000，示例初值；真实限额待模型对比 |
| `SWARM_CASE_TIMEOUT_S` | 默认 900 秒 |
| `LR_WEB_MAX_CONCURRENCY` / `LR_WEB_MAX_QUEUED` | 默认 2 / 20 |
| `LR_WEB_DAILY_RUNS` | 默认每日 50 次，重置案件不清额度 |
| `LR_WEB_DAILY_TOKEN_BUDGET` | 正整数 token 告警阈值，未配置显示未知预算 |
| `LR_WEB_SECURE_COOKIE` | 本地 HTTP false，HTTPS true |
| `LR_WEB_PUBLIC_ORIGIN` | HTTPS 反代时填精确 origin，不带路径 |
| `LR_WEB_HOME` | 本地运行、会话和事件存储根目录 |

实际字段以 `deploy/.env.example`、`web/config.py`、`harness/settings.py` 为准。预算面板按 UTC 日汇总供应商报告的 token，未报告用量保留 unknown；它不直接计算人民币费用，也不保证零超支。

## 三步体验与重置

1. 输入本机配置的访问口令，选择一笔合成案件，确认审核日期及 Team / Flow 模式。
2. 模型配置完成后启动，查看六角色、20 项检查与事件。打开异常，核对原文页/行与字段提交历史。
3. 对待办逐项裁决，复核摘要后生成草稿。定稿必须通过确认弹窗；需要复用的口径和方法经验分别批准。

回放只读取本会话已结束运行的事件，并显示原执行类型与时间，不发起模型调用。新登录会话不自动共享旧案件。清理按钮仅删除本会话选定运行，先取消工作再等在途请求结束；导出需先保存。退出不会清除每日预算。

## HTTPS 与运维

源码提供 `deploy/Caddyfile.example`。云主机、域名和公开动作经负责人审阅后，再配置 DNS、证书与 HTTPS 反向代理。应用仍监听回环端口，设置 `LR_WEB_PUBLIC_ORIGIN=https://实际域名` 与 `LR_WEB_SECURE_COOKIE=true`。当前没有已验证公开地址。

健康接口：`GET /api/v2/health`。它报告服务与配置状态，不代表模型请求成功。Compose 配置自动重启、45 秒停止等待、10 MB × 3 日志轮转。业务日志目录允许非 root SDK 写入。不要将访问口令或模型凭据写入命令行或日志。

`docker compose --env-file /dev/null down` 保留卷。`--volumes` 会删除持久状态，不用于日常重置。服务重启后保留已落盘事件和会话，未结束运行记为失败、旧确认失效，应创建新重试运行。

## 常见问题

| 现象 | 排查 |
| --- | --- |
| 登录 503 | 本机配置访问口令后重新启动服务 |
| 无法开始审核 | 检查 main / reader 配置是否齐全；健康状态不证明服务商连通 |
| 写请求 403 | 从同源页面操作；HTTPS 反代检查精确 Origin 与 Cookie 配置 |
| 扫描件没有文字 | 默认 OCR 关闭；原图仍可查看，勿声称已识别 |
| SDK 懒加载导入失败 | 用锁文件安装完整依赖，确认容器 `/app/logs` 可由应用用户写入 |
| 旧草稿不能定稿 | 存在未决事项、依赖变动或过期确认；重算并重新生成草稿 |
| 用量为未知 | 服务商未回 usage 或尚无真实运行；不要当成零消耗 |
| 运行排队 | 两个执行槽正在使用；可取消本会话排队运行 |
| 打包缺少数据 | 重新生成 dev/evolution，不把本地状态库或封存材料放进源码包 |

## 验收与外部服务依赖

可复现基础命令为 `scripts/offline_acceptance.py`、`npm run test:e2e` 和 `deploy/smoke.py`。本轮真实后端脚本验收、稳定性与源码包验证入口和结果见 `docs/delivery/web-20261209.md`。脚本执行器会保持测试注入标签，不能作真实模型质量证明。

完整外部验收仍需模型 API、真实模型下的人工操作验证、独立干净机器、云域名，以及原生宿主和发布账号。FIN-T42 按方案使用脚本模拟 3 位评委持续操作 40 分钟，记录实际源码快照、错误、内存与耗时；这与真实模型联调分别验收。本机隔离目录安装不能替代另一台未预装依赖机器的 15 分钟部署目标。
