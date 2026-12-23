# 放款审核蜂群 · 从干净仓库启动

此包包含运行代码、测试、角色方法、生态资产、说明、依赖锁和白名单合成演示 PDF。
演示目录只保留原始 PDF 和中性索引，没有分类提示、case scenario、facts_truth、ground_truth、
render_log、officer_answers 或封存集。生成器的 dev/evolution 场景定义和测试断言作为源码保留，
它们不是随包运行输入；如需离线评分，在独立本地目录重新生成答案，不向业务工具加载答案。

## 从仓库根目录启动

本机需 Python 3.11、uv、Node.js 22 和 npm。首次安装依赖需要联网。也可直接按 [容器部署说明](docs/22-web-deployment.md) 操作。先在仓库根目录创建本机专用配置。

```bash
mkdir -p .local
chmod 700 .local
test -e .local/demo.env || cp deploy/.env.example .local/demo.env
chmod 600 .local/demo.env
```

编辑 .local/demo.env，设置非空的 LR_WEB_ACCESS_PASSWORD 并保存。使用随机本地口令，切勿提交该文件。不配置外部服务时可登录查看案例与模型状态。需要启动实时审核时，按 [模型设置](docs/22-web-deployment.md) 分别配置模型与用量上限。真实调用会产生费用。

在同一仓库根目录安装依赖、构建和启动。

```bash
uv sync --frozen
cd web
npm ci
npm run build
cd ..
uv run python scripts/run_local.py -m uvicorn loanreview.web.app:create_app --factory --env-file .local/demo.env --host 127.0.0.1 --port 8000 --workers 1
```

打开 [本机工作台](http://127.0.0.1:8000)，用本机口令登录。合成案例共 26 案，其中开发 20 案、演进 6 案。选择 dev-001、基准日 2026-09-10、SwarmFlow 固定编排。[演示原件](data/v2/dev/dev-001/docs) 为 10 份 PDF。重新运行需要配置模型。原演示的会话与人工确认不随仓库分发。

## 独立离线测试
全量测试另需评测夹具。请再建立一份独立验证副本，在该副本把公开演示目录另存后生成：

```bash
# 只在新解压的验证副本执行；data/public-demo 必须尚不存在。
mv data/v2 data/public-demo
LLM_ENABLED=false LR_TOOL_MODELS_ENABLED=false SWARM_ENABLED=false OCR_BACKEND=none PYTHONPATH=src:. uv run python scripts/offline_acceptance.py --prepare-data --out verification-local
```

验证生成器仅生成 dev/evolution，不运行封存评测；生成的答案只用于该隔离验证副本，不能当作
业务材料或重新混入公开仓库。已有中性索引会使生成器拒绝直接覆盖，所以须按上述分离。
完整验收与单案实测分别记录。

## 可选真实分段试跑

`LR_FLOW_SEGMENT_DOCUMENTS` 在源码默认 false；本导出不改开关或默认 600000 token 预算。
仅在负责人明确准备真实运行、已配置服务且成本额度足够时，显式采用以下非秘密参数：

```text
LR_FLOW_SEGMENT_DOCUMENTS=true
SWARM_TOKEN_BUDGET=3000000
```

这是本轮可选真实试跑设置，不是默认启用或三百万 token 已验收的成本承诺。不要为单纯浏览、
脚本演示或离线测试启用。共享用量包括工具请求；下一轮预检不保证首次、增长输入、输出、
在途请求或未知用量绝不超支。试跑完成后恢复默认禁用，真实账单以服务商为准。
