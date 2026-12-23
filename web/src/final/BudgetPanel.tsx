import { useQuery } from "@tanstack/react-query";
import { request } from "./api";
import { ErrorNotice } from "./common";

type Budget = {
  date: string;
  timezone: string;
  used_tokens: number;
  budget_tokens: number | null;
  status: string;
  limitation: string;
  unmeasured_runs?: number;
};

export default function BudgetPanel() {
  const budget = useQuery({
    queryKey: ["budget-v2"],
    queryFn: () => request<Budget>("/budget"),
    refetchInterval: 5000,
  });
  if (budget.error) return <ErrorNotice error={budget.error} />;
  if (!budget.data?.status) return null;
  const value = budget.data;
  return (
    <section
      className={
        value.status === "warning"
          ? "error-notice budget-panel"
          : "notice budget-panel"
      }
      aria-label="每日用量"
    >
      <strong>
        {value.status === "not_configured"
          ? "每日 token 告警阈值尚未设置"
          : value.status === "warning"
            ? "每日 token 用量已达到告警阈值"
            : "每日 token 用量"}
      </strong>
      <span>
        {value.date}（{value.timezone}）已观测{" "}
        {value.used_tokens.toLocaleString()} tokens
        {value.budget_tokens != null
          ? ` / 告警阈值 ${value.budget_tokens.toLocaleString()}`
          : ""}
      </span>
      <small>{value.limitation}</small>
      {(value.unmeasured_runs ?? 0) > 0 && (
        <strong>
          存在 {value.unmeasured_runs}{" "}
          笔用量未完整记录的运行，已观测计数不能代表全部用量。
        </strong>
      )}
    </section>
  );
}
