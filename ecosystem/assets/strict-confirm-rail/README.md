# 严格一次性确认 Rail

这是本项目基于真实 SDK `ConfirmInterruptRail` 的可复用实现，不是 SDK 自带的 strict 选项。依赖 Python 3.11+ 和 `openjiuwen==0.1.22`，不依赖放款业务包。`manifest.json` 声明 Rail 文件/类；原生宿主尚需提供构造依赖，不宣称自动安装即完成接线。

输入：可信宿主的 Scope(session,case,role)、受保护工具列表、当前资源快照函数、工具原始参数、精确中断对应的人类布尔答复。输出：SDK Interrupt/Approve/Reject 结果，以及只交给可信工具执行器的单次 nonce。模型不能访问 ledger.issue、take_nonce，也不能提供 nonce 或用户答复。

```python
from scripts.strict_confirm import ConfirmationLedger, Scope, StrictConfirmRail

ledger = ConfirmationLedger()
rail = StrictConfirmRail(
    ledger, Scope("session", "resource", "operator"), ["fake_transfer"], snapshotter=current_resource_version
)
await agent.register_rail(rail)  # SDK真实实例方法，宿主负责提供agent
```

本地独立示例：`python scripts/fake_transfer.py`。例子只改内存里的虚构余额，人工是显式脚本夹具，真实转账和模型请求均为 0。从项目根执行 `python -m pytest tests/ecosystem/test_assets.py -q` 包含真实 SDK Rail 的重放/篡改/跨会话/跨案/跨角色/快照变化回归。包内 `python -m unittest discover -s tests` 也可独立执行。

确认在中断时冻结原始参数哈希与资源版本，禁用记住允许；拒绝后不能重用相同 interaction，成功 nonce 只出队/消费一次。账本在内存，重启全部失效，适合单进程 host；多进程部署需将同样语义接入持久事务，不能把此例称为分布式确认服务。资源快照检查、nonce消费和副作用必须在同一资源锁/事务内，fake_transfer 演示该顺序。批准提示必须展示准确工具/参数/资源，纯 Rail 不提供用户身份认证界面。
