import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowRight, FilePlus2, FolderOpen, Play, Upload } from "lucide-react";
import {
  post,
  request,
  statusLabel,
  time,
  type Health,
  type List,
  type Run,
  type Sample,
  type Session,
} from "./api";
import { Badge, Empty, ErrorNotice, Loading } from "./common";
import BudgetPanel from "./BudgetPanel";

export default function Home({
  session,
  health,
}: {
  session: Session;
  health?: Health;
}) {
  const navigate = useNavigate();
  const [parameters] = useSearchParams();
  const inherit = parameters.get("inherit");
  const client = useQueryClient();
  const [selected, setSelected] = useState<Sample | null>(null);
  const [reviewDate, setReviewDate] = useState("");
  const [mode, setMode] = useState<"team" | "flow">("team");
  const [source, setSource] = useState<"sample" | "upload">("sample");
  const [file, setFile] = useState<File | null>(null);
  const samples = useQuery({
    queryKey: ["samples-v2"],
    queryFn: () => request<List<Sample>>("/samples"),
  });
  const runs = useQuery({
    queryKey: ["runs-v2"],
    queryFn: () => request<List<Run>>("/runs"),
    refetchInterval: 5000,
  });
  const start = useMutation({
    mutationFn: async () => {
      let uploadId: string | undefined;
      if (source === "upload") {
        if (!file) throw new Error("请选择材料包");
        const form = new FormData();
        form.append("file", file);
        form.append("review_date", reviewDate);
        const uploaded = await request<{ upload_id: string }>(
          "/uploads",
          { method: "POST", body: form },
          session,
        );
        uploadId = uploaded.upload_id;
      }
      return post<Run>(
        "/runs",
        {
          ...(source === "sample"
            ? { sample_id: selected?.id }
            : { upload_id: uploadId }),
          ...(inherit ? { inherit_run_id: inherit } : {}),
          review_date: reviewDate,
          mode,
        },
        session,
      );
    },
    onSuccess: (run) => {
      void client.invalidateQueries({ queryKey: ["runs-v2"] });
      navigate(`/runs/${run.id}`);
    },
  });
  return (
    <div className="page">
      <div className="page-title">
        <div>
          <p className="eyebrow">审核工作台</p>
          <h1>开始一笔审核</h1>
          <p>选择材料与审核基准日，六个角色协作核对，关键问题交由你确认。</p>
        </div>
        <FolderOpen size={36} aria-hidden="true" />
      </div>
      <ol className="guide">
        <li>
          <strong>选择材料</strong>
          <span>预置样例或上传材料包</span>
        </li>
        <li>
          <strong>查看协作与证据</strong>
          <span>跟踪工具执行和检查结果</span>
        </li>
        <li>
          <strong>裁决并出具意见书</strong>
          <span>逐项确认，保留审核依据</span>
        </li>
      </ol>
      {inherit && (
        <p className="notice">
          本笔审核将使用所选来源运行中已批准的口径和方法经验。
        </p>
      )}
      {health && !health.models_configured && health.runtime !== "test_injected" && (
        <div className="notice">
          <strong>真实模型尚未配置</strong>
          <p>
            可以浏览预置样例与历史记录。配置完成后，实时审核入口会自动开放。
          </p>
        </div>
      )}
      {health?.limitations?.map((message) => (
        <p className="notice subtle" key={message}>
          {message}
        </p>
      ))}
      <section className="panel start-panel">
        <div className="panel-heading">
          <h2>审核材料</h2>
          <div className="segmented" aria-label="材料来源">
            {(["sample", "upload"] as const).map((value) => (
              <button
                key={value}
                aria-pressed={source === value}
                className={source === value ? "selected" : ""}
                onClick={() => setSource(value)}
              >
                {value === "sample" ? "预置样例" : "上传材料"}
              </button>
            ))}
          </div>
        </div>
        <ErrorNotice error={samples.error} />
        {source === "sample" ? (
          samples.isPending ? (
            <Loading />
          ) : (
            <div className="sample-grid">
              {samples.data?.items.map((item) => (
                <button
                  key={item.id}
                  aria-label={`选择 ${item.label}`}
                  aria-pressed={selected?.id === item.id}
                  className={`sample-card ${selected?.id === item.id ? "selected" : ""}`}
                  onClick={() => {
                    setSelected(item);
                    setReviewDate(item.review_date ?? "");
                  }}
                >
                  <span className="sample-kind">
                    <FilePlus2 size={18} aria-hidden="true" />
                    {item.split === "evolution"
                      ? "口径演进样例"
                      : "放款审核样例"}
                    <span>{item.id}</span>
                  </span>
                  <strong>{item.label}</strong>
                  <p>{item.description}</p>
                  <div className="problem-list">
                    {item.problem_types?.map((problem) => (
                      <span key={problem}>{problem}</span>
                    ))}
                  </div>
                </button>
              ))}
            </div>
          )
        ) : (
          <div className="upload-panel">
            <Upload size={25} aria-hidden="true" />
            <label htmlFor="materials">上传 PDF、图片或 ZIP 材料包</label>
            <input
              id="materials"
              type="file"
              accept=".pdf,.png,.jpg,.jpeg,.zip"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
            />
            <p>
              请上传与本次审核有关的材料。系统会校验文件类型、大小、页数与 PDF
              加密状态。
            </p>
          </div>
        )}
        <form
          className="run-options"
          onSubmit={(event) => {
            event.preventDefault();
            start.mutate();
          }}
        >
          <label>
            审核基准日
            <input
              type="date"
              required
              value={reviewDate}
              onChange={(event) => setReviewDate(event.target.value)}
            />
          </label>
          <label>
            协作方式
            <select
              value={mode}
              onChange={(event) =>
                setMode(event.target.value as "team" | "flow")
              }
            >
              <option value="team">六角色自主协作</option>
              <option value="flow">SwarmFlow 固定编排</option>
            </select>
          </label>
          <button
            className="primary"
            disabled={
              (!health?.models_configured && health?.runtime !== "test_injected") ||
              !reviewDate ||
              (source === "sample" ? !selected : !file) ||
              start.isPending
            }
          >
            <Play size={16} aria-hidden="true" />
            {start.isPending ? "正在创建…" : health?.runtime === "test_injected" ? "开始脚本演示" : "开始实时审核"}
          </button>
        </form>
        <ErrorNotice error={start.error} />
      </section>
      <BudgetPanel />
      <section className="panel">
        <div className="panel-heading">
          <h2>本次会话的审核记录</h2>
          <span>{runs.data?.count ?? 0} 笔</span>
        </div>
        <ErrorNotice error={runs.error} />
        {runs.isPending ? (
          <Loading />
        ) : !runs.data?.items.length ? (
          <Empty>还没有审核记录。选择一组材料开始。</Empty>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>材料</th>
                  <th>状态</th>
                  <th>协作方式</th>
                  <th>创建时间</th>
                  <th>
                    <span className="sr-only">操作</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {runs.data.items.map((run) => (
                  <tr key={run.id}>
                    <td>
                      <strong>{run.source_label}</strong>
                      <small>{run.id.slice(0, 12)}</small>
                    </td>
                    <td>
                      <Badge value={run.status} />
                      {run.queue_position != null && (
                        <small>队列第 {run.queue_position} 位</small>
                      )}
                    </td>
                    <td>{run.mode === "team" ? "六角色团队" : "SwarmFlow"}</td>
                    <td>{time(run.created_at)}</td>
                    <td>
                      <Link
                        className="text-link"
                        to={`/runs/${run.id}`}
                        aria-label={`查看${statusLabel[run.status]}的审核记录`}
                      >
                        查看
                        <ArrowRight size={16} aria-hidden="true" />
                      </Link>
                      {(run.execution_active === false ||
                        ["completed", "failed", "cancelled"].includes(
                          run.status,
                        )) && (
                        <Link
                          className="text-link"
                          to={`/runs/${run.id}/replay`}
                        >
                          记录回放
                        </Link>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
