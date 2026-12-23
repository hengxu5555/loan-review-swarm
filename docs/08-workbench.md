# 08 审核工作台（Web + API）

工作台既是放款审核员（human_agent）的操作界面，也是演示视频的主画面。

## 8.1 页面

| 页面 | 路由 | 核心内容 |
|---|---|---|
| 案件列表 | `/` | 案件号、借款人（虚构）、金额、状态、结论、待人工项数；按钮：载入样例、上传材料包、启动审核（选择 pipeline / swarm） |
| 案件详情 | `/cases/:id` | 三栏布局（见 8.2） |
| 口径库 | `/policies` | 口径列表（状态、命中次数、来源裁决）；草案审批页：自然语言描述 + 条件编辑 + 干跑结果 |
| 方法库 | `/skills` | 各角色 Skill 的待批准经验（来自 evolutions.json） |
| 评测看板 | `/evals` | 最近评测报告；pipeline vs swarm 对比；evolution 集每笔待人工项数曲线 |

## 8.2 案件详情三栏

```
┌──────────────┬─────────────────────────────┬──────────────────────────┐
│ 左：任务板    │ 中：单据预览                 │ 右：检查结论               │
│ 成员头像+状态 │ pdf.js 渲染，证据 bbox 高亮  │ 按 G1–G5 分组             │
│ 4 张任务卡片  │ 顶部单据切换 tab（按类型）   │ 每条：状态徽标、标题、     │
│ 复核徽标/返工 │ 点右侧证据 → 跳页并闪烁高亮  │ 证据链接、成员说明、口径引用│
│ 消息流        │                              │ 待人工项：裁决按钮          │
└──────────────┴─────────────────────────────┴──────────────────────────┘
底部：意见书预览（结论、摘要、问题清单、待补材料），“确认定稿”按钮
```

- 证据高亮：后端返回 `Evidence.bbox`（pt，左上原点）+ 页面尺寸；前端按 viewport 缩放换算。
- 裁决弹窗字段：动作（确认不符 / 改判通过 / 改判不符 / 要求补件）、理由（必填）、“沉淀为审核口径”勾选框。
- 全部待人工项裁决完毕后，前端调用 `POST /cases/:id/adjudication-complete`，后端向主审发送“裁决完成”。

## 8.3 API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/cases` | 列表 |
| POST | `/api/cases` | 上传材料包（zip）或 `{"sample": "dev-002"}` 载入样例 |
| POST | `/api/cases/{id}/review` | `{"mode": "swarm" \| "pipeline"}` 启动审核（异步） |
| GET | `/api/cases/{id}` | 案件、单据、状态 |
| GET | `/api/cases/{id}/documents/{doc_id}/pages/{n}.png` | 页图 |
| GET | `/api/cases/{id}/documents/{doc_id}/file` | 原始 PDF（pdf.js 用） |
| GET | `/api/cases/{id}/findings?current=true` | 当前结论 |
| POST | `/api/findings/{finding_id}/decisions` | 提交 `HumanDecision`；`promote_to_policy=true` 时同步生成口径草案 |
| POST | `/api/cases/{id}/adjudication-complete` | 通知主审裁决完成（蜂群模式调用 `human_agent_say`） |
| GET | `/api/cases/{id}/report` | 意见书（JSON + markdown） |
| POST | `/api/cases/{id}/finalize` | 审核员确认定稿：状态 → DECIDED，发票写入登记簿，关闭团队 |
| GET | `/api/cases/{id}/events` | **SSE** 事件流 |
| GET/POST | `/api/policies`、`/api/policies/{id}/activate`、`/api/policies/{id}/retire`、`/api/policies/{id}/dry-run` | 口径管理 |
| GET | `/api/evals/reports` | 评测报告列表 |

## 8.4 SSE 事件格式

```json
{"ts": "2026-11-20T10:01:02Z", "case_id": "dev-002", "kind": "task", "member": "payment_reviewer",
 "title": "任务完成：payment", "detail": {"task_id": "payment", "status": "completed"}, "severity": "info"}
```

`kind` 取值：`run`（开始/结束/降级）、`member`（状态）、`task`（创建/开始/送审/复核投票/返工/完成）、`message`（成员间消息，主审→审核员的升级消息 `severity="action"`）、`finding`（新结论）、`policy`（口径命中）、`anomaly`。
蜂群事件由 `swarm/events.py::to_ui_event` 从 `TeamOutputSchema` 转换；pipeline 模式由编排器直接发同格式事件，前端无需区分。

## 8.5 前端技术约束

- React 18 + Vite + TypeScript + Tailwind；状态用 Zustand；数据请求用 TanStack Query；PDF 用 `pdfjs-dist`。
- API 类型由后端 OpenAPI 生成：`pnpm gen:api`（openapi-typescript），禁止手写重复类型。
- 不引入组件库全家桶；表格、徽标、弹窗手写，保持轻量。

## 8.6 演示脚本（3 分钟视频的画面顺序）

1. 0:00–0:20 痛点：一笔放款 10 份材料、20 个核对点，人工逐项核对的耗时与漏检风险（用自己的话，不用数据）。
2. 0:20–1:10 载入 dev 样例，点“蜂群审核”：任务板上五个成员依次工作、复核徽标出现、一条返工；右侧结论逐条出现，点证据跳到原文高亮。
3. 1:10–1:50 主审升级两条待裁决项；审核员在弹窗里改判一条并勾选“沉淀为口径”，口径库出现 P-0001。
4. 1:50–2:30 运行 evolution 集 E2：同类问题自动通过并引用 P-0001；再运行 E5 陷阱：口径未误命中，保持不符。
5. 2:30–3:00 评测看板：dev / test 指标、BLOCKER 误放行 0、蜂群 vs 基线差异表、待人工项数下降曲线；收尾一句话价值。

## 8.7 本地版本协议补充

返回结构由FastAPI OpenAPI生成，前端用`make openapi`同步。列表统一`{items,count}`。事件持久化`id/run_id`并支持`Last-Event-ID`回放；审核异步启动，重复启动返回409。
`POST /api/cases`支持JSON样例或multipart(file,review_date)上传。新增`GET /api/health,/api/samples,/api/checks,/api/skills`。
口径activate/retire要求`{reviewer,expected_version}`。并发修改后必须重新检查版本再批准。
缺OCR/模型时按钮和能力标签明确表示未启用。工作台不会构造蜂群成员活动或填补未测评测指标。

## 2026-10-23 页面与接口增量

`GET /api/skills/{name}`读取角色规范正文与文件清单，方法页可切换五个角色，自动经验数为0。运行能力弹窗读取health.capability_notes，明确OCR实际本机可用、模型是否配置、图像检测版式边界，不把配置存在当作真实服务验收。
E1–E6看板显示无口径、已生效口径、明确模拟人审三个阶段，分列全部/语义/视觉待办。评测profile单独分组，保守静态基线和合成版式视觉评测不可相互替代。
人审完成通知仍存活的本案团队读取真实裁决、整理摘要；定稿关闭团队。无存活团队时本地人审闭环继续工作，不等待模型恢复。
