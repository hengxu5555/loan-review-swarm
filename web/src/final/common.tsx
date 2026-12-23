import { AlertCircle, LoaderCircle } from "lucide-react";
import { statusLabel } from "./api";

export function ErrorNotice({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <div className="error-notice" role="alert">
      <AlertCircle size={18} aria-hidden="true" />
      <span>
        {error instanceof Error ? error.message : "请求暂时失败，请重试。"}
      </span>
    </div>
  );
}
export function Loading() {
  return (
    <p className="loading" role="status">
      <LoaderCircle size={18} aria-hidden="true" />
      正在加载…
    </p>
  );
}
export function Badge({ value }: { value: string }) {
  return (
    <span className={`status status-${value}`}>
      {statusLabel[value] ?? value}
    </span>
  );
}
export function Empty({ children }: { children: React.ReactNode }) {
  return <div className="empty-state">{children}</div>;
}
export function JsonDetails({
  data,
  title = "查看原始记录",
}: {
  data: unknown;
  title?: string;
}) {
  return (
    <details className="record-details">
      <summary>{title}</summary>
      <pre>{JSON.stringify(data, null, 2)}</pre>
    </details>
  );
}
