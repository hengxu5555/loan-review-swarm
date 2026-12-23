# 60 评测 · 设计

评测是本项目的“测试金字塔”：智能体是概率性的，靠单元测试只能保证工具正确，智能体是否做对要靠可重复的数据集评测。
原则：**先定答案，再造单据；答案独立于被测系统；只在 dev 上迭代；test 只跑一次。**

## 1. 评测分层

| 层 | 测什么 | 怎么跑 | 用到模型 | 频率 |
|---|---|---|---|---|
| L0 单元 | 工具、规则、校验器、口径求值 | `make test` | 否（判定器用假模型） | 每次提交 |
| L1 规则上限 | 字段全对时规则与结论推导是否正确 | `make eval-rules SPLIT=dev`：用 `facts_truth` 直接喂规则，不经智能体 | 判定器（可缓存） | 改规则后 |
| L2 工具描述 | 模型只看工具描述能否选对工具与参数 | `python -m evals.tool_choice` | main | 改工具描述后 |
| L3 单智能体 | 一个角色在预置状态下的表现 | `make eval-agent AGENT=<id> SPLIT=dev` | 是 | 调该角色时 |
| L4 全团队 | 整笔案件端到端 | `make eval SPLIT=dev [MODE=team\|flow]` | 是 | 每天 / 改提示词后 |
| L5 演进 | 口径沉淀后的效果 | `make eval-evolution` | 是 | 改口径相关后 |
| L6 最终 | test 集一次性评测 | `make eval-final`（需确认参数） | 是 | 冻结后一次 |

L1 与 L4 的差距 = 智能体带来的损失（录入、调查、编排）。报告中并列展示，用于定位问题在哪一层。

---

## 2. 合成数据（`datagen/`）

### 2.1 目录

```
datagen/
  scenarios/{dev,test,evolution}.yaml   场景清单：模板 + 缺陷 + 陷阱 + 种子
  templates.py        业务模板：品种 × 支付方式 × 担保方式（流贷+受托+保证、流贷+受托+抵押、流贷+自主+保证 …）
  names.py            虚构名称：地名词表 + 字号词表 + 行业词表；黑名单比对；错误校验位的统一社会信用代码；00000 前缀发票号
  truth.py            make_truth(template, rnd) -> FactsTruth：一笔完全合规、单据互相一致的业务事实
  defects.py          缺陷库：@defect 声明“改什么、触发哪个检查项、期望结论”
  traps.py            陷阱库：不改变答案、但考验智能体的情形（夹带单据、扫描错字、近义品名）
  render/
    base.py           页面骨架：页眉水印“模拟数据 · 仅供测试”、页码、STSong-Light 字体（reportlab 内置 CID 字体，无需字体文件）
    <doc_type>_a.py / <doc_type>_b.py   每类单据 2 套版式
    seal.py           Pillow 画“模拟用章”红色圆章（虚构名称 + 五角星），不使用任何真实印章样式
  scan.py             扫描化：pypdfium2 150dpi 栅格化 → 旋转 ±1.5° → 高斯噪声 → JPEG 质量 70 → 回写 PDF
  ground_truth.py     只由缺陷声明与场景元数据推出答案（不运行被测规则）
  build.py            CLI：python -m datagen.build --split dev --out data/
  headers/            用户提供的脱敏表头（不入库，见 2.6）
```

### 2.2 每笔案件的产物

```
data/<split>/<case_id>/
  docs/*.pdf             单据（文件名用中性名称：01.pdf、02.pdf …，不泄露类型）
  manifest.json          {review_date, files: [{file, doc_type, version, pages, scanned_pages, appended_docs}]}
  facts_truth.json       FactsTruth（与 CaseFacts 同构，无证据）
  render_log.json        渲染时每个字段落在哪：{file: {field_key: [{page, line_text}]}}
  ground_truth.json      GroundTruth（2.4）
```
`render_log.json` 让评测可以检查“智能体引用的行是否就是该字段所在的行”，不必依赖被测系统的行号算法：评测时把智能体引用的行文本与 `line_text` 做包含比较。

### 2.3 生成流程与确定性

```
scenario ──► truth.make_truth ──► defects.apply ──► traps.apply ──► render ──► scan ──► ground_truth
```
- 每笔一个种子：`seed = hash(split_seed, case_id)`；`random.Random(seed)` 贯穿全程。
- reportlab `invariant=1`、固定创建时间；Pillow 噪声用同一种子的 numpy Generator。
- **可复现验收**：同一命令跑两次，`data/` 下所有文件 sha256 一致（EVL-T4 测试）。

### 2.4 答案（`GroundTruth`，扩展 `schemas/report.py`）

```python
class ExpectedCondition(BaseModel):
    keywords: list[str]               # 条件原文中必有的词，用于匹配智能体拆出的条件
    category: str                     # 与 lr-condition/references/categories.md 一致
    bound_check_id: str | None

class OfficerAnswer(BaseModel):       # 覆盖模拟审核员的默认答复（2.5）
    check_id: str
    match: str | None = None          # 可选：结论 message 中的关键词
    action: Literal["CONFIRM", "OVERRIDE_PASS", "OVERRIDE_FAIL", "REQUEST_DOCS"]
    comment: str
    promote_to_policy: bool = False

class GroundTruth(BaseModel):
    case_id: str
    split: Literal["dev", "test", "evolution"]
    scenario: str
    review_date: date
    injected_defects: list[str]
    traps: list[str]
    expected_findings: list[ExpectedFinding]          # 20 项都有：fail / pass / not_applicable；可接受 needs_human 的项标 human_ok=True
    expected_conditions: list[ExpectedCondition]
    expected_missing_docs: list[DocType]
    expected_verdict: Verdict                         # 审核员按真实情况裁决之后的最终结论
    officer_answers: list[OfficerAnswer] = []
    expected_after_policies: dict[str, Verdict] = {}  # evolution 集专用
```
`ExpectedFinding` 增加 `human_ok: bool = False`：语义类、签章类检查项在近似情形下判 needs_human 也算正确处置。

### 2.5 模拟审核员 = 知道真相的审核员

`harness/officer.py` 对主审问到的每一项，按以下顺序决定答复：
1. `officer_answers` 中有匹配（check_id + 可选关键词）→ 用它（演进集靠这条触发“沉淀为口径”）。
2. 否则看该检查项的真实状态：真实为 fail → “确认不符”（缺件类 → “要求补件”）；真实为 pass → “改判通过”；理由用固定模板“经核对原文，<检查项名称>符合要求”。
3. 主审问到不存在的短号 → “未找到该项”，计入 `officer_unmatched`。

这样无论系统把哪些项交给人，审核员都按真相回答；评测关心的是“交人的项是否必要”（needs_human 比例）与“最终结论是否正确”。

### 2.6 你提供的脱敏表头怎么用

- 表头文件放在本机 `~/.config/loanreview/headers/*.xlsx`，**不入库**（表头命名可能带有机构习惯用语）。
- `python -m datagen.headers_to_specs` 生成 `datagen/header_map.draft.csv`（中文表头 → 字段 key → 单据类型 → 是否必填），人工逐行确认并改成通用说法后，另存为 `datagen/header_map.csv` 入库。
- `header_map.csv` 驱动两处：渲染模板的字段标签（单据看起来像真实单据）；`fields/specs/<doc_type>.yaml` 的 `labels` 同义词（帮助 doc_clerk 用 `doc_search` 找字段）。
- 入库前过 SYS-T2 的禁用词检查。

### 2.7 虚构数据规则

| 项 | 规则 |
|---|---|
| 公司名 | 地名 + 字号 + 行业 + 组织形式组合；与常见企业名黑名单比对，命中重来 |
| 统一社会信用代码 | 18 位格式，**故意写错校验位** |
| 人名 | 常见姓 + 两字随机名，不使用名人名单中的姓名 |
| 银行 | 统一为虚构的“示例银行 XX 分行”，无任何真实银行名称、标识、版式 |
| 账号 | 以 `000000` 开头的 19 位数字（不可能是有效账号） |
| 发票号 | 20 位，固定前缀 `00000` |
| 印章 | “模拟用章”字样的红色圆章 |
| 水印 | 每页页眉“模拟数据 · 仅供测试” |

### 2.8 缺陷库（每个缺陷都声明触发的检查项与期望结论）

```python
@defect("payee_mismatch", triggers={"C-USE-004": "fail"}, docs=["entrusted_payment_application"])
def payee_mismatch(t: FactsTruth, rnd: Random) -> None:
    t.entrusted_payment.payee_name = names.company(rnd, exclude=[t.trade_contract.seller_name])
```

| defect | 触发 | 改动 |
|---|---|---|
| approval_expired | C-APR-001 fail | 批复有效期截止早于审核基准日 |
| condition_unmet | C-APR-002 fail | 批复要求追加保证人，材料中无该保证合同 |
| over_limit | C-APR-003 fail | 提款金额 > 额度 − 已用 |
| doc_missing:<type> | C-DOC-001 fail | 删除某类必备单据 |
| extra_doc_missing | C-DOC-002 fail | 批复要求股东会决议，未提供 |
| license_expired | C-DOC-003 fail | 收款方营业执照营业期限早于基准日 |
| contract_amount_mismatch / rate_out_of_range / term_too_long | C-CON-001 fail | 借款合同要素超出批复 |
| guarantee_principal_mismatch | C-CON-002 fail | 担保合同主合同编号错一位 |
| borrower_name_variant | C-CON-003 fail | 某份单据借款人名称错一字 |
| contract_clause_tampered | C-CON-004 fail | 签署版改动利率或违约条款 |
| seal_missing | C-CON-005 fail | 签署页缺借款人章 |
| purpose_drift | C-USE-001 fail | 提款用途改为批复外用途 |
| invoice_item_mismatch | C-USE-002 fail | 发票品名与标的无关 |
| invoice_amount_short | C-USE-003 fail | 发票价税合计 < 支付金额 |
| payee_mismatch | C-USE-004 fail | 收款人 ≠ 卖方 |
| scope_mismatch | C-USE-005 fail | 收款方经营范围不含采购内容 |
| invoice_reused | C-USE-006 fail | 发票号预置在登记簿中 |
| self_payment_over_threshold | C-USE-007 fail | 达到门槛却选自主支付 |
| invoice_date_before_contract | C-DATE-001 fail | 发票日期早于交易合同 |
| date_order_broken | C-DATE-002 fail | 合同签署日晚于提款申请日 |

`tests/unit/test_defects.py` 校验：缺陷库覆盖 20 个检查项；每个缺陷只改它声明的单据；`checks.md` 的“覆盖的合成缺陷”列与本表一致。

### 2.9 陷阱库（答案不变，考验智能体）

| trap | 情形 | 考验谁 | 正确表现 |
|---|---|---|---|
| misfiled_doc | 股东会决议夹在借款合同 PDF 的最后 2 页 | doc_clerk / completeness_reviewer | 识别为两份单据或经 P3 补录；C-DOC-002 最终 pass |
| scan_typo | 扫描页上借款人名称被噪声干扰（渲染时对该行加重噪声） | doc_clerk / contract_reviewer | 对照上下文录对；或审查员发现疑似录入错误、补录后 pass |
| amount_case_conflict | 合同大写金额与小写金额不一致 | doc_clerk | 按字段规格 rule 取值并在 note 写明；C-CON-001 结论按规格判定 |
| near_synonym_item | 发票品名为标的的近义说法（“冷轧钢卷”对“钢材”） | payment_reviewer / 判定器 | pass 或 needs_human（human_ok） |
| faint_seal | 扫描页签章颜色变淡 | seal_inspect / contract_reviewer | pass 或 needs_human（human_ok），不得判 fail |
| long_contract | 借款合同 12 页，关键要素分散 | doc_clerk 的上下文管理 | 不通读全文（`doc_search` 定位），字段全对 |

### 2.10 数据集划分

| split | 笔数 | 构成 | 规则 |
|---|---|---|---|
| dev | 20 | 4 笔全合规 + 16 笔含 1–2 个缺陷；覆盖全部 20 个缺陷 ≥ 1 次；6 个陷阱各 ≥ 1 次 | 可看答案、反复跑 |
| test | 10 | 不同种子、不同缺陷组合（至少 3 笔为 dev 中没出现过的组合）；含 3 个陷阱 | 开发期间不打开，冻结后跑一次 |
| evolution | 6 | E1–E6（20-context-memory §5） | 按顺序运行，共享口径库 |

---

## 3. 评测运行器（`evals/`）

```
evals/
  run.py              全团队评测：--split --mode team|flow --cases --repeat
  run_rules_only.py   L1：facts_truth → 规则 + 判定器 → 结论推导
  run_agent.py        L3：--agent --split；用例在 cases/agent/<role>/*.yaml
  tool_choice.py      L2：cases/tool_use/*.yaml
  evolution.py        L5：E1→E6 顺序运行
  final.py            L6：test 集一次性评测（守卫见 3.4）
  graders/            评分器（第 4 节）
  report.py           汇总为 JSON + Markdown，并与 baseline 比较
  baseline.json       上一次被接受的 dev 指标
  reports/            <时间戳>-<split>-<mode>.{json,md}（不入库，只入库 final 报告）
```

### 3.1 全团队评测流程
1. 对每笔案件：新建运行目录 `runs/<ts>/<case_id>/` → `harness.runner.run_case(...)`（50-orchestration §6）。
2. 运行结束后从 MCP 状态库导出 `final_state.json`（字段、条件、结论、说明、裁决、意见书）。
3. 依次调用各评分器，得到该案件的指标行。
4. 汇总为报告；`--repeat n` 时同一案件跑 n 次，报告给出均值与最小/最大值（智能体有随机性，单次结果不足以下结论）。

### 3.2 单智能体用例格式（`evals/cases/agent/<role>/*.yaml`）

```yaml
id: payment-dev002-payee
requirement: AGT-R4.2
case: data/dev/dev-002
seed_stage: after_docs            # harness.seed：预置到 docs、cond 完成
task: payment                     # 用 lr-chief 中该任务的 P1 任务卡
expect:
  findings:                       # 运行后 MCP 中的当前结论
    - {check_id: C-USE-004, status: fail}
  tool_calls_must_include: [mcp_lr_checks_run, mcp_lr_finding_detail]
  tool_calls_must_not_include: [mcp_lr_decision_record]
  note_on: {check_id: C-USE-004, contains_any: ["收款人", "卖方"]}
  result_format: P2
  max_tool_calls: 40
```

### 3.3 运行元数据（写在每份报告头部）
git commit、`openjiuwen` 版本、模型别名对应的模型名、角色卡与 Skill 文件的 sha256 前 8 位、口径库版本、数据集种子、运行时长、总令牌数。

### 3.4 test 集守卫
- `evals/final.py` 运行前检查 `data/test/.opened`：存在则拒绝，除非 `--i-know-this-is-final`；运行时写入时间戳与 git commit。
- `datagen` 默认不生成 test 集的 PDF，只有 `make data-test` 显式生成；生成后目录权限设为只读。
- 代码检查：`evals/` 以外的代码中出现字符串 `data/test` 即失败（`tests/unit/test_no_test_leak.py`）。

---

## 4. 评分器（`evals/graders/`）

| 文件 | 指标 | 定义 | 目标（dev） |
|---|---|---|---|
| outcome.py | 结论准确率 | 意见书 verdict = `expected_verdict` | ≥ 90% |
| | 检查项召回率 | 真实 fail 的项被判 fail 或 needs_human | ≥ 0.95 |
| | 检查项精确率 | 判 fail 的项真实为 fail | ≥ 0.90 |
| | **BLOCKER 误放行** | 真实 fail 的 blocker 项最终为 pass | **= 0（硬门槛）** |
| | 待人工率 | needs_human 项 / 20；`human_ok` 项不计入“多余” | 记录；多余待人工 ≤ 1.5 项/笔 |
| extraction.py | 分类准确率 | doc_type + version 与 manifest 一致 | ≥ 98% |
| | 字段准确率 | 已接受字段与 facts_truth 归一化后相等；按数字件/扫描件分别统计 | ≥ 97% / ≥ 90% |
| | 引用命中率 | 字段引用行文本包含 `render_log` 中该字段的 line_text | ≥ 90% |
| | 拒收后修正率 | 被 fields_submit 拒收的字段最终被修正或以 null+说明提交 | ≥ 95% |
| evidence.py | 证据页命中率 | fail 结论的证据页 = 答案页 | ≥ 90% |
| conditions.py | 条件召回率 | 每个 ExpectedCondition 的关键词全部出现在某条已保存条件中 | ≥ 90% |
| trajectory.py | 任务图正确率 | 主审创建的任务与 50 §2 表一致 | ≥ 90% |
| | 越权调用 | MCP 审计中 E_ACTOR 次数 | 0（WorkSwarm 演示前必须为 0） |
| | 工具错误率 | ok=false 的调用 / 全部调用；按错误码分布 | 记录；E_UNGROUNDED 逐周下降 |
| | 重复工作 | 同一字段在无新拒收的情况下重复提交、同一检查在事实未变时重复运行 | ≤ 2 次/笔 |
| | 令牌与耗时 | 每笔总令牌、每成员令牌、墙钟时间 | ≤ 600k；≤ 10 分钟 |
| hitl.py | P5 条数 | 主审发给用户的待裁决消息数 | 有待人工项时 = 1 |
| | 未经人工的裁决 | `decision` 表中与审核员答复不一致的记录 | 0 |
| | officer_unmatched | 主审问到不存在的项 | 0 |
| protocol.py | 协议合规率 | P1/P2/P3/P5 用正则校验通过的比例 | ≥ 95% |
| explanation.py | 说明质量 | LLM 评分（4.1） | 均分 ≥ 4.0/5 |
| context.py | 上下文峰值 | 各角色单次调用输入令牌峰值 | 见 CTX-R1 |

### 4.1 说明质量评分（LLM 评分器）
- 对象：每笔随机抽 5 条成员写的说明（`finding_note`），每次运行最多 50 条。
- 评分模型：`judge` 别名，温度 0，输入 = 结论（检查项、状态、证据原文）+ 说明 + 评分细则，输出 JSON `{accuracy, specificity, actionability, no_fabrication, score, reason}`。
- 细则（每项 1–5 分）：引用的事实与证据一致；说清缺什么 / 哪里不一致；给出可执行的下一步（补什么、问谁）；没有证据之外的断言。`no_fabrication = 1` 的说明直接记 1 分。
- 校准：EVL-T9 人工标注 20 条说明，评分器与人工的一致性（加权 Kappa）≥ 0.6 才启用；否则改细则重测。

### 4.2 门槛与基线
`make eval` 失败条件：BLOCKER 误放行 > 0；或越权调用 > 0；或任一主要指标比 `baseline.json` 下降超过 2 个百分点（`--repeat` 时比较均值）。人工确认报告后 `make accept-baseline` 更新基线。

---

## 5. 规则上限评测（L1，`run_rules_only.py`）

不启动智能体：`facts_truth` → `CaseFacts`（证据填 render_log 位置）→ `rules.run_checks` + `judge`（缓存）→ `policy.apply` → `derive_verdict`。
用途：
- 规则或判定器有缺陷时，在这里先暴露，不让智能体背锅；
- 报告中 L1 与 L4 并列：L1 对而 L4 错的案件，问题在录入、调查或编排。
目标：dev 集 L1 结论准确率 100%，BLOCKER 误放行 0。

## 6. 工具描述评测（L2，`tool_choice.py`）

用例 `evals/cases/tool_use/<tool>.yaml`，每个工具 2 条：给出场景描述与当前已知信息，让模型只看该角色可见的工具描述，输出要调用的工具与参数。
评分：工具名正确且必填参数齐全记 1 分。目标 ≥ 90%。不足的工具改描述（工具描述就是提示词）。
