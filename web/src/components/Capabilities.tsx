import { useQuery } from "@tanstack/react-query";
import { request, type Health } from "../api";
import { ErrorNotice, Loading } from "./common";

export default function Capabilities() {
  const health = useQuery({
    queryKey: ["health"],
    queryFn: () => request<Health>("/health"),
  });
  const data = health.data;
  const items = [
    {
      id: "swarm",
      name: "蜂群协作",
      status: data?.capabilities.swarm ? "可启动" : "未启用",
      fallback:
        "需要模型和蜂群运行服务就绪后才能启动；可用状态不代表已完成真实模型联调。",
    },
    {
      id: "llm",
      name: "模型语义判断",
      status: data?.capabilities.llm ? "已配置" : "未配置",
      fallback: "模型配置可用不等于实测通过，实际效果以已执行评测为准。",
    },
    {
      id: "ocr",
      name: "OCR 文字识别",
      status: data?.capabilities.ocr ? "本机可用" : "未启用",
      fallback:
        "OCR 可用不代表扫描件抽取准确率已测；无识别结果时保留人工核验。",
    },
    {
      id: "seals",
      name: "签章可见性",
      status: "能力边界",
      fallback: "可见标记不代表真实签章有效性；无法识别时保留人工项。",
    },
    {
      id: "evolution",
      name: "口径演进",
      status: "评测说明",
      fallback: "演进评测记录明确模拟人审和政策审批；不代表角色方法自动学习。",
    },
  ];
  return (
    <div className="capabilities-content">
      <p className="capability-intro">
        接入状态说明当前环境能否调用能力；质量结论只来自实际执行的评测。
      </p>
      <ErrorNotice error={health.error} retry={() => void health.refetch()} />
      {health.isPending ? (
        <Loading />
      ) : (
        data && (
          <div className="capability-list">
            {items.map((item) => (
              <section key={item.id} className="capability-row">
                <div>
                  <h3>{item.name}</h3>
                  <span className="badge badge-info">{item.status}</span>
                </div>
                <p>{data.capability_notes?.[item.id] || item.fallback}</p>
              </section>
            ))}
          </div>
        )
      )}
    </div>
  );
}
