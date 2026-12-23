import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  encode,
  post,
  request,
  type Confirmation,
  type List,
  type Session,
} from "./api";
import { Badge, Empty, ErrorNotice, JsonDetails, Loading } from "./common";

type Policy = {
  policy_id: string;
  title: string;
  check_id: string;
  status: string;
  version: number;
  rationale: string;
  source_decision_ids: string[];
  when: unknown;
  effect: string;
};
type Experience = {
  id: string;
  skill_id: string;
  context: string;
  source: string;
  status: string;
  version: number;
  change: { content: string };
  reason: string;
  actor?: string;
  updated_at?: string;
};
type Preview = { items: unknown[]; count: number; scope: string };

export default function AssetsPanel({
  runId,
  session,
  onConfirm,
}: {
  runId: string;
  session: Session;
  onConfirm: (value: Confirmation) => void;
}) {
  const root = `/runs/${encode(runId)}`;
  const policies = useQuery({
    queryKey: ["policies-v2", runId],
    queryFn: () => request<List<Policy>>(`${root}/policies`),
  });
  const experiences = useQuery({
    queryKey: ["experiences-v2", runId],
    queryFn: () => request<List<Experience>>(`${root}/experiences`),
  });
  return (
    <div className="asset-sections">
      <section className="panel">
        <div className="panel-heading">
          <h2>审核口径</h2>
          <Link className="secondary" to={`/?inherit=${encode(runId)}`}>
            使用已批准口径开始下一笔
          </Link>
        </div>
        <p className="section-intro">
          裁决允许沉淀后，服务可生成受约束的口径草案；无法安全生成时仅保留裁决。核对条件和影响后再批准。
        </p>
        <ErrorNotice error={policies.error} />
        {policies.isPending ? (
          <Loading />
        ) : !policies.data?.items.length ? (
          <Empty>本次运行还没有口径草案。</Empty>
        ) : (
          policies.data.items.map((item) => (
            <PolicyCard
              key={item.policy_id}
              item={item}
              runId={runId}
              session={session}
              onConfirm={onConfirm}
            />
          ))
        )}
      </section>
      <section className="panel">
        <div className="panel-heading">
          <h2>方法经验</h2>
          <span>批准后供后续运行使用</span>
        </div>
        <p className="section-intro">
          经验补充调查步骤与表述。审核结论继续由检查和人工裁决产生。
        </p>
        <MethodDraft runId={runId} session={session} />
        <ErrorNotice error={experiences.error} />
        {experiences.isPending ? (
          <Loading />
        ) : !experiences.data?.items.length ? (
          <Empty>本次运行还没有方法经验草案。</Empty>
        ) : (
          experiences.data.items.map((item) => (
            <ExperienceCard
              key={item.id}
              item={item}
              runId={runId}
              session={session}
            />
          ))
        )}
      </section>
    </div>
  );
}

function PolicyCard({
  item,
  runId,
  session,
  onConfirm,
}: {
  item: Policy;
  runId: string;
  session: Session;
  onConfirm: (value: Confirmation) => void;
}) {
  const root = `/runs/${encode(runId)}/policies/${encode(item.policy_id)}`;
  const client = useQueryClient();
  const [reviewer, setReviewer] = useState("");
  const [reason, setReason] = useState("");
  const preview = useMutation({
    mutationFn: () => post<Preview>(`${root}/dry-run`, {}, session),
  });
  const activate = useMutation({
    mutationFn: () =>
      post<Confirmation>(
        `${root}/activate`,
        { expected_version: item.version },
        session,
      ),
    onSuccess: onConfirm,
  });
  const retire = useMutation({
    mutationFn: () =>
      post(
        `${root}/retire`,
        { reviewer, reason, expected_version: item.version },
        session,
      ),
    onSuccess: () =>
      void client.invalidateQueries({ queryKey: ["policies-v2", runId] }),
  });
  return (
    <article className="asset-card">
      <div className="panel-heading">
        <h3>{item.title}</h3>
        <Badge value={item.status.toLowerCase()} />
      </div>
      <small>
        {item.policy_id} · {item.check_id} · 第 {item.version} 版
      </small>
      <p>{item.rationale}</p>
      <JsonDetails
        title="适用条件与来源裁决"
        data={{
          when: item.when,
          effect: item.effect,
          source_decision_ids: item.source_decision_ids,
        }}
      />
      <ErrorNotice error={preview.error ?? activate.error ?? retire.error} />
      <div className="actions">
        <button
          className="secondary"
          disabled={preview.isPending}
          onClick={() => preview.mutate()}
        >
          预览影响
        </button>
        {item.status === "PROPOSED" && (
          <button
            className="primary"
            disabled={activate.isPending || !preview.data}
            onClick={() => activate.mutate()}
          >
            核对并批准生效
          </button>
        )}
      </div>
      {preview.data && (
        <JsonDetails
          title={
            preview.data.scope === "current_run"
              ? "本次案件影响预览"
              : "历史案件影响预览"
          }
          data={preview.data}
        />
      )}
      {item.status === "ACTIVE" && (
        <details>
          <summary>退役口径</summary>
          <form
            className="asset-review"
            onSubmit={(event) => {
              event.preventDefault();
              retire.mutate();
            }}
          >
            <label>
              审核员
              <input
                required
                value={reviewer}
                onChange={(event) => setReviewer(event.target.value)}
              />
            </label>
            <label>
              退役理由
              <textarea
                required
                minLength={2}
                maxLength={2000}
                value={reason}
                onChange={(event) => setReason(event.target.value)}
              />
            </label>
            <button
              className="secondary"
              disabled={
                retire.isPending || !reviewer.trim() || reason.trim().length < 2
              }
            >
              确认退役此口径
            </button>
          </form>
        </details>
      )}
    </article>
  );
}

function ExperienceCard({
  item,
  runId,
  session,
}: {
  item: Experience;
  runId: string;
  session: Session;
}) {
  const [reviewer, setReviewer] = useState("");
  const [reason, setReason] = useState("");
  const client = useQueryClient();
  const [showHistory, setShowHistory] = useState(false);
  const history = useQuery({
    queryKey: ["experience-history-v2", runId, item.id, item.version],
    queryFn: () => request<List<Experience>>(`/runs/${encode(runId)}/experiences/${encode(item.id)}/history`),
    enabled: showHistory,
  });
  const operation = useMutation({
    mutationFn: (action: string) =>
      post(
        `/runs/${encode(runId)}/experiences/${encode(item.id)}/${action}`,
        { reviewer, reason, expected_version: item.version },
        session,
      ),
    onSuccess: () =>
      void client.invalidateQueries({ queryKey: ["experiences-v2", runId] }),
  });
  return (
    <article className="asset-card">
      <div className="panel-heading">
        <h3>{item.skill_id}</h3>
        <Badge value={item.status} />
      </div>
      <p>{item.change.content}</p>
      <details>
        <summary>来源与业务背景</summary>
        <p>{item.context}</p>
        <small>
          {item.source} · 第 {item.version} 版
        </small>
      </details>
      <button className="text-link" onClick={() => setShowHistory(value => !value)} aria-expanded={showHistory}>版本审批历史</button>
      {showHistory && <div className="experience-history">
        <ErrorNotice error={history.error} />
        {history.isPending ? <Loading /> : history.data?.items.map(version => <article key={version.version}>
          <strong>第 {version.version} 版 · {version.actor ?? "来源记录"}</strong> <Badge value={version.status} />
          <p>{version.reason || "初始建议，尚无审批理由。"}</p><small>{version.updated_at}</small>
        </article>)}
      </div>}
      <ErrorNotice error={operation.error} />
      {["proposed", "active", "retired"].includes(item.status) && (
        <form
          className="asset-review"
          onSubmit={(event) => event.preventDefault()}
        >
          <label>
            审核员
            <input
              required
              maxLength={80}
              value={reviewer}
              onChange={(event) => setReviewer(event.target.value)}
            />
          </label>
          <label>
            审批理由
            <textarea
              required
              minLength={2}
              maxLength={2000}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
          </label>
          <div className="actions">
            {(item.status === "proposed"
              ? [
                  ["approve", "批准经验"],
                  ["reject", "驳回经验"],
                ]
              : item.status === "retired" ? [["activate", "重新批准经验"]] : [["retire", "退役经验"]]
            ).map(([action, title]) => (
              <button
                key={action}
                className={action === "approve" ? "primary" : "secondary"}
                disabled={
                  operation.isPending ||
                  !reviewer.trim() ||
                  reason.trim().length < 2
                }
                onClick={() => operation.mutate(action)}
              >
                {title}
              </button>
            ))}
          </div>
        </form>
      )}
    </article>
  );
}


type DecisionSource = { decision_id: string; check_id: string; reviewer: string; comment: string };
function MethodDraft({ runId, session }: { runId: string; session: Session }) {
  const [open, setOpen] = useState(false);
  const [source, setSource] = useState("");
  const [skill, setSkill] = useState("lr-chief");
  const [section, setSection] = useState("method");
  const [content, setContent] = useState("");
  const client = useQueryClient();
  const sources = useQuery({
    queryKey: ["decision-sources-v2", runId],
    queryFn: () => request<List<DecisionSource>>(`/runs/${encode(runId)}/experiences/decision-sources`),
    enabled: open,
  });
  const draft = useMutation({
    mutationFn: () => post(`/runs/${encode(runId)}/experiences/from-decision`, {
      decision_id: source, skill_id: skill, change: { section, action: "append", target: "experience_notes", content },
    }, session),
    onSuccess: () => { setContent(""); void client.invalidateQueries({ queryKey: ["experiences-v2", runId] }); },
  });
  return <details className="method-draft" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>从本案真实裁决起草方法建议</summary>
    <p className="form-hint">人工编写的待审批建议，仅补充调查步骤或表述，不更改规则，也不代表模型已学会。</p>
    <ErrorNotice error={sources.error ?? draft.error} />
    {sources.isPending ? <Loading /> : !sources.data?.items.length ? <Empty>本案尚无可引用的人工裁决，请先处理待办。</Empty> : <form className="asset-review" onSubmit={event => { event.preventDefault(); draft.mutate(); }}>
      <label>来源裁决<select required value={source} onChange={event => setSource(event.target.value)}><option value="">请选择本案裁决</option>{sources.data.items.map(item => <option key={item.decision_id} value={item.decision_id}>{item.check_id} · {item.reviewer} · {item.comment.slice(0, 24)}</option>)}</select></label>
      <label>角色方法<select value={skill} onChange={event => setSkill(event.target.value)}>{[["lr-chief", "主审"], ["lr-doc-clerk", "单据录入员"], ["lr-condition", "条件解析员"], ["lr-completeness", "材料审查员"], ["lr-contract", "合同审查员"], ["lr-payment", "支付审查员"]].map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
      <label>建议类型<select value={section} onChange={event => setSection(event.target.value)}><option value="method">调查步骤</option><option value="wording">审核表述</option></select></label>
      <label>方法建议<textarea required minLength={5} maxLength={4000} value={content} onChange={event => setContent(event.target.value)} /></label>
      <button className="secondary" disabled={!source || content.trim().length < 5 || draft.isPending}>保存为待审批建议</button>
      {draft.isSuccess && <p role="status">已保存草案，批准后才进入后续运行。</p>}
    </form>}
  </details>;
}
