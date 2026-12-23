import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, X } from "lucide-react";
import {
  encode,
  post,
  type Confirmation,
  type Finding,
  type Session,
} from "./api";
import { ErrorNotice, JsonDetails } from "./common";

export function ConfirmDialog({
  request: item,
  runId,
  session,
  onClose,
  testMode = false,
}: {
  request: Confirmation;
  runId: string;
  session: Session;
  onClose: () => void;
  testMode?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [reviewer, setReviewer] = useState("");
  const [feedback, setFeedback] = useState("");
  const client = useQueryClient();
  const confirm = useMutation({
    mutationFn: (approved: boolean) =>
      post(
        `/runs/${encode(runId)}/confirmations/${encode(item.id)}`,
        {
          approved,
          reviewer,
          feedback,
          args_sha: item.args_sha,
          resource_version: item.resource_version,
        },
        session,
      ),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["run-v2", runId] });
      void client.invalidateQueries({ queryKey: ["findings-v2", runId] });
      void client.invalidateQueries({ queryKey: ["report-v2", runId] });
      void client.invalidateQueries({ queryKey: ["policies-v2", runId] });
      onClose();
    },
  });
  useEffect(() => {
    ref.current?.showModal();
    return () => ref.current?.close();
  }, []);
  const name = item.tool_name.replace("mcp_lr_", "");
  const labels: Record<string, string> = {
    decision_record: "确认人工裁决",
    policy_activate: "确认口径生效",
    report_finalize: "确认意见书定稿",
  };
  return (
    <dialog
      ref={ref}
      onCancel={(event) => {
        if (confirm.isPending) event.preventDefault();
        else onClose();
      }}
      className="confirm-dialog"
      aria-labelledby="confirmation-title"
    >
      <div className="panel-heading">
        <h2 id="confirmation-title">{labels[name] ?? "确认本次操作"}</h2>
        <button
          aria-label="关闭确认窗口"
          disabled={confirm.isPending}
          onClick={onClose}
        >
          <X size={18} />
        </button>
      </div>
      {testMode && <p className="notice">脚本演示 · 模型未运行 · 本次为模拟人工操作</p>}
      <p>请核对本次操作内容。确认将绑定当前审核状态，状态改变后需重新核对。</p>
      <dl className="confirmation-values">
        {Object.entries(item.arguments)
          .filter(([key]) => !["actor", "case_id"].includes(key))
          .map(([key, value]) => (
            <div key={key}>
              <dt>
                {(
                  {
                    finding_id: "检查结论编号",
                    comment: "裁决理由",
                    action: "裁决动作",
                    promote_to_policy: "沉淀为口径",
                    policy_id: "口径编号",
                  } as Record<string, string>
                )[key] ?? key}
              </dt>
              <dd>
                {typeof value === "boolean"
                  ? value
                    ? "是"
                    : "否"
                  : String(value)}
              </dd>
            </div>
          ))}
      </dl>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          confirm.mutate(true);
        }}
      >
        <label>
          审核员姓名
          <input
            required
            minLength={1}
            maxLength={80}
            value={reviewer}
            onChange={(event) => setReviewer(event.target.value)}
          />
        </label>
        <label>
          补充意见
          <textarea
            maxLength={2000}
            value={feedback}
            onChange={(event) => setFeedback(event.target.value)}
          />
        </label>
        <ErrorNotice error={confirm.error} />
        <div className="actions">
          <button
            type="button"
            className="secondary"
            disabled={!reviewer.trim() || confirm.isPending}
            onClick={() => confirm.mutate(false)}
          >
            驳回本次操作
          </button>
          <button
            className="primary"
            disabled={!reviewer.trim() || confirm.isPending}
          >
            <Check size={16} aria-hidden="true" />
            {confirm.isPending ? "正在提交…" : "确认执行本次操作"}
          </button>
        </div>
      </form>
    </dialog>
  );
}

export function DecisionForm({
  finding,
  runId,
  session,
  onPrepared,
}: {
  finding: Finding;
  runId: string;
  session: Session;
  onPrepared: (item: Confirmation) => void;
}) {
  const [action, setAction] = useState("CONFIRM");
  const [comment, setComment] = useState("");
  const [promote, setPromote] = useState(false);
  const prepare = useMutation({
    mutationFn: () =>
      post<Confirmation>(
        `/runs/${encode(runId)}/actions`,
        {
          tool: "decision_record",
          arguments: {
            finding_id: finding.finding_id,
            action,
            comment,
            promote_to_policy: promote,
          },
        },
        session,
      ),
    onSuccess: onPrepared,
  });
  return (
    <details className="decision-form">
      <summary>处理此项</summary>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          prepare.mutate();
        }}
      >
        <label>
          裁决动作
          <select
            value={action}
            onChange={(event) => setAction(event.target.value)}
          >
            <option value="CONFIRM">确认当前结论</option>
            <option value="OVERRIDE_PASS">人工确认通过</option>
            <option value="OVERRIDE_FAIL">人工确认不符</option>
            <option value="REQUEST_DOCS">要求补件</option>
          </select>
        </label>
        <label>
          裁决理由
          <textarea
            required
            minLength={2}
            maxLength={2000}
            value={comment}
            onChange={(event) => setComment(event.target.value)}
          />
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={promote}
            onChange={(event) => setPromote(event.target.checked)}
          />
          允许基于本次裁决起草审核口径
        </label>
        <ErrorNotice error={prepare.error} />
        <button
          className="secondary"
          disabled={comment.trim().length < 2 || prepare.isPending}
        >
          {prepare.isPending ? "正在准备…" : "核对并确认裁决"}
        </button>
      </form>
    </details>
  );
}

export function PendingConfirmation({
  item,
  onSelect,
}: {
  item: Confirmation;
  onSelect: () => void;
}) {
  return (
    <div className="pending-confirmation">
      <strong>
        {item.tool_name.includes("decision_record")
          ? "有一项人工裁决等待确认"
          : item.tool_name.includes("policy_activate")
            ? "有一项口径等待批准生效"
            : "意见书等待确认定稿"}
      </strong>
      <JsonDetails data={item.arguments} title="查看操作内容" />
      <button className="primary" onClick={onSelect}>
        核对本次操作
      </button>
    </div>
  );
}
