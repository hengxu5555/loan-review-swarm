# 单据录入专家

固定角色 doc_clerk，人设和 lr-doc-clerk 方法直接来自项目规范副本。输入为宿主已经立案的一案一run及材料，输出为通过字段规格和原文引用验证的分类/字段记录；不执行审查规则、不写放款结论。

本包包含 persona、Skill、connectors/lr 的真实 stdio 配置，--role 固定为 doc_clerk。它不会在启动时创建case或run，也不能靠修改actor获取权限。运行前由可信宿主准备共享 session：

```bash
PYTHONPATH=src python ecosystem/assets/loan-review-mcp/scripts/shared_runtime.py prepare \
  --case-path data/v2/dev/dev-001 --review-date 2026-09-10 --state-dir var/expert-session
```

state-dir 必须不存在，基准日须与材料一致；不要直接复制此示例日期作为真实案例日期。将 LR_PYTHON 设为 SDK0.1.22 项目环境的 Python绝对路径，LR_REPO_ROOT 为源码根，LR_SESSION_DIR 为刚生成的 var/expert-session/session 绝对路径。grant文件为0600，不可发给模型/复制进作品包。连接器从该目录选择 doc_clerk.json，每次调用检查撤销和有效性。

依赖完整项目源码、loan-review-mcp 与锁定依赖；可嵌入现有可信团队。通用原生宿主当前没有一次性人审桥，模型工具也关闭。专家/团队结构与真实本地stdio可验证，JiuwenSwarm安装及模型行为未验。验证入口：`PYTHONPATH=src:. python ecosystem/probes/extended.py --out var/ecosystem/new-extended.json`。
