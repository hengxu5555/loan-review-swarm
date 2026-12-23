import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import {
  ArrowRight,
  Check,
  History,
  NotebookPen,
  Plus,
  Sparkles,
} from "lucide-react";
import {
  key,
  post,
  request,
  time,
  type List,
  type Skill,
  type SkillExperience,
  type SkillDecisionSource,
} from "./api";
import { Empty, ErrorNotice, Loading, Modal } from "./components/common";

const statusNames: Record<string, string> = {
  proposed: "待审批",
  active: "已批准",
  rejected: "已拒绝",
  retired: "已退役",
};
const sectionNames: Record<string, string> = {
  method: "调查方法",
  wording: "说明写法",
};
const actionNames = {
  approve: "批准发布",
  reject: "拒绝建议",
  retire: "退役经验",
  activate: "重新批准",
};
type ReviewAction = keyof typeof actionNames;
const sourceName = (source: string) =>
  source === "sdk" ? "SDK 候选经验" : "人工裁决建议";
const skillName = (skills: Skill[], id: string) =>
  skills.find((item) => item.name === id)?.label || id;

function ExperienceStatus({ status }: { status: string }) {
  return (
    <span className={`badge experience-status-${status}`}>
      {statusNames[status] || status}
    </span>
  );
}

export default function ExperiencesPanel({ skills }: { skills: Skill[] }) {
  const [search, setSearch] = useSearchParams();
  const [creating, setCreating] = useState(false);
  const selectedId = search.get("experience");
  const role = search.get("experience_role") || "all";
  const status = search.get("experience_status") || "all";
  const experiences = useQuery({
    queryKey: ["skill-experiences"],
    queryFn: () => request<List<SkillExperience>>("/skill-experiences"),
  });
  const sources = useQuery({
    queryKey: ["skill-decision-sources"],
    queryFn: () =>
      request<List<SkillDecisionSource>>("/skill-experiences/decision-sources"),
  });
  const filtered = (experiences.data?.items || []).filter(
    (item) =>
      (role === "all" || item.skill_id === role) &&
      (status === "all" || item.status === status),
  );
  function updateSearch(name: string, value: string | null) {
    setSearch((previous) => {
      const next = new URLSearchParams(previous);
      if (value) next.set(name, value);
      else next.delete(name);
      return next;
    });
  }
  const draftReason = sources.isPending
    ? "正在检查可引用的人工裁决…"
    : sources.error
      ? "人工裁决来源读取失败，请重试后起草。"
      : !sources.data?.items.length
        ? "暂无已保存的人工裁决；完成案件裁决后可在此起草方法建议。"
        : "人工编写建议须引用已保存的裁决，提交后仍需审核员批准。";
  return (
    <div className="experiences-section">
      <div className="experience-actions-bar">
        <div>
          <h2>方法经验</h2>
          <p id="experience-draft-hint">{draftReason}</p>
        </div>
        <button
          className="button primary"
          onClick={() => setCreating(true)}
          disabled={
            !sources.data?.items.length ||
            !skills.length ||
            sources.isPending ||
            !!sources.error
          }
          aria-describedby="experience-draft-hint"
        >
          <Plus size={15} aria-hidden="true" />
          从人工裁决起草
        </button>
      </div>
      <div className="experience-generation-note">
        <button
          className="button secondary"
          disabled
          aria-describedby="experience-generation-hint"
        >
          <Sparkles size={15} aria-hidden="true" />
          SDK 自动生成
        </button>
        <p id="experience-generation-hint">
          SDK
          自动经验生成尚未启用；模型接入与生成质量待实测。此处只展示已保存的真实记录。
        </p>
      </div>
      <ErrorNotice error={sources.error} retry={() => void sources.refetch()} />
      <section className="panel">
        <div className="list-toolbar experience-filters">
          <div className="tabs" aria-label="方法经验状态筛选">
            {[["all", "全部"], ...Object.entries(statusNames)].map(
              ([value, text]) => (
                <button
                  key={value}
                  className={status === value ? "active" : ""}
                  aria-pressed={status === value}
                  onClick={() => updateSearch("experience_status", value)}
                >
                  {text}
                </button>
              ),
            )}
          </div>
          <label className="experience-role-filter">
            适用角色
            <select
              value={role}
              onChange={(event) =>
                updateSearch("experience_role", event.target.value)
              }
            >
              <option value="all">全部角色</option>
              {skills.map((skill) => (
                <option key={skill.name} value={skill.name}>
                  {skill.label}
                </option>
              ))}
            </select>
          </label>
        </div>
        <ErrorNotice
          error={experiences.error}
          retry={() => void experiences.refetch()}
        />
        {experiences.isPending ? (
          <Loading text="正在读取方法经验…" />
        ) : experiences.error ? null : !filtered.length ? (
          <Empty
            title={
              experiences.data?.count
                ? "没有符合筛选条件的经验"
                : "尚无方法经验"
            }
            icon={<NotebookPen size={33} />}
          >
            {experiences.data?.count
              ? "调整角色或状态筛选查看其他记录。"
              : "角色规范仍可正常查看。新建议经过人工审阅后才能发布，不会自动改变审核结论。"}
          </Empty>
        ) : (
          <div className="table-wrap">
            <table className="experience-table">
              <thead>
                <tr>
                  <th>方法建议</th>
                  <th>适用角色</th>
                  <th>状态</th>
                  <th>来源</th>
                  <th>版本 / 更新时间</th>
                  <th>
                    <span className="sr-only">操作</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <button
                        className="text-button experience-title"
                        onClick={() => updateSearch("experience", item.id)}
                      >
                        {item.change.content}
                      </button>
                      <small>
                        {sectionNames[item.change.section]} · {item.id}
                      </small>
                    </td>
                    <td>{skillName(skills, item.skill_id)}</td>
                    <td>
                      <ExperienceStatus status={item.status} />
                    </td>
                    <td>
                      {sourceName(item.source)}
                      <small className="mono">{item.case_id}</small>
                    </td>
                    <td className="muted">
                      <span className="mono">v{item.version}</span>
                      <small>{time(item.updated_at)}</small>
                    </td>
                    <td>
                      <button
                        className="table-action"
                        onClick={() => updateSearch("experience", item.id)}
                      >
                        {item.status === "proposed" ? "审阅建议" : "查看详情"}
                        <ArrowRight size={14} aria-hidden="true" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="table-footer">
          共 {filtered.length} 条经验<span>来源、版本与审批过程留痕</span>
        </div>
      </section>
      {selectedId && (
        <ExperienceDetail
          id={selectedId}
          skills={skills}
          onClose={() => updateSearch("experience", null)}
        />
      )}
      {creating && (
        <CreateExperience
          skills={skills}
          sources={sources.data?.items || []}
          onClose={() => setCreating(false)}
          onCreated={(item) => {
            setCreating(false);
            updateSearch("experience", item.id);
          }}
        />
      )}
    </div>
  );
}

function ExperienceDetail({
  id,
  skills,
  onClose,
}: {
  id: string;
  skills: Skill[];
  onClose: () => void;
}) {
  const client = useQueryClient();
  const detail = useQuery({
    queryKey: ["skill-experience", id],
    queryFn: () => request<SkillExperience>(`/skill-experiences/${key(id)}`),
  });
  const history = useQuery({
    queryKey: ["skill-experience-history", id],
    queryFn: () =>
      request<List<SkillExperience>>(`/skill-experiences/${key(id)}/history`),
  });
  const [action, setAction] = useState<ReviewAction | null>(null);
  const [reviewer, setReviewer] = useState("");
  const [reason, setReason] = useState("");
  const [notice, setNotice] = useState("");
  const mutation = useMutation({
    mutationFn: (selected: ReviewAction) =>
      post<SkillExperience>(`/skill-experiences/${key(id)}/${selected}`, {
        reviewer: reviewer.trim(),
        reason: reason.trim(),
        expected_version: detail.data!.version,
      }),
    onSuccess: (item, selected) => {
      client.setQueryData(["skill-experience", id], item);
      void client.invalidateQueries({ queryKey: ["skill-experiences"] });
      void client.invalidateQueries({
        queryKey: ["skill-experience-history", id],
      });
      setAction(null);
      setReason("");
      setNotice(`已${actionNames[selected]}，审批记录已保存。`);
    },
  });
  function choose(selected: ReviewAction) {
    mutation.reset();
    setNotice("");
    setAction(selected);
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (action) mutation.mutate(action);
  }
  const item = detail.data;
  return (
    <Modal title="方法经验详情" onClose={onClose}>
      <div className="experience-detail">
        <ErrorNotice error={detail.error} retry={() => void detail.refetch()} />
        {detail.isPending ? (
          <Loading />
        ) : (
          item && (
            <>
              <div className="experience-detail-meta">
                <ExperienceStatus status={item.status} />
                <span>
                  {skillName(skills, item.skill_id)} ·{" "}
                  {sectionNames[item.change.section]}
                </span>
                <span className="mono">v{item.version}</span>
              </div>
              {notice && (
                <div className="experience-success" role="status">
                  <Check size={16} aria-hidden="true" />
                  {notice}
                </div>
              )}
              <section className="experience-content">
                <h3>建议内容</h3>
                <p>{item.change.content}</p>
              </section>
              <p className="experience-boundary-note">
                批准后仅用于调查方法或说明写法；不修改检查状态、审核规则或生效口径。
              </p>
              <section className="experience-provenance">
                <h3>来源依据</h3>
                <dl>
                  <dt>记录来源</dt>
                  <dd>{sourceName(item.source)}</dd>
                  <dt>来源案件</dt>
                  <dd>
                    <Link
                      className="text-button"
                      to={`/cases/${key(item.case_id)}`}
                    >
                      {item.case_id}
                      <ArrowRight size={13} aria-hidden="true" />
                    </Link>
                  </dd>
                  <dt>审核运行</dt>
                  <dd className="mono">{item.run_id || "未记录"}</dd>
                  <dt>人工裁决</dt>
                  <dd className="mono">
                    {item.decision_id || "无关联人工裁决"}
                  </dd>
                  <dt>创建时间</dt>
                  <dd>{time(item.created_at)}</dd>
                </dl>
                <p>{item.context}</p>
              </section>
              <section className="experience-history">
                <h3>
                  <History size={15} aria-hidden="true" />
                  审批与版本历史
                </h3>
                <ErrorNotice
                  error={history.error}
                  retry={() => void history.refetch()}
                />
                {history.isPending ? (
                  <Loading text="正在读取历史…" />
                ) : (
                  history.data?.items.map((entry) => (
                    <details
                      key={entry.version}
                      open={entry.version === item.version}
                    >
                      <summary>
                        <span className="mono">v{entry.version}</span>
                        <ExperienceStatus status={entry.status} />
                        <span>{entry.actor || "系统记录"}</span>
                        <time>{time(entry.updated_at)}</time>
                      </summary>
                      <div>
                        <p>
                          <strong>审批 / 记录理由：</strong>
                          {entry.reason || "未填写"}
                        </p>
                        <p>
                          <strong>该版本内容：</strong>
                          {entry.change.content}
                        </p>
                      </div>
                    </details>
                  ))
                )}
              </section>
              {action ? (
                <form className="experience-review-form form" onSubmit={submit}>
                  <h3>
                    {actionNames[action]} · v{item.version}
                  </h3>
                  <label>
                    审核人
                    <input
                      autoFocus
                      value={reviewer}
                      onChange={(event) => setReviewer(event.target.value)}
                      required
                      minLength={2}
                      maxLength={80}
                      disabled={mutation.isPending}
                      autoComplete="name"
                    />
                  </label>
                  <label>
                    理由
                    <textarea
                      rows={3}
                      value={reason}
                      onChange={(event) => setReason(event.target.value)}
                      required
                      minLength={2}
                      maxLength={1000}
                      disabled={mutation.isPending}
                    />
                  </label>
                  <ErrorNotice error={mutation.error} />
                  {mutation.error && (
                    <button
                      type="button"
                      className="text-button"
                      onClick={() => {
                        setAction(null);
                        mutation.reset();
                        void detail.refetch();
                        void history.refetch();
                      }}
                    >
                      重新读取当前版本并审阅
                    </button>
                  )}
                  <div className="modal-actions">
                    <button
                      type="button"
                      className="button secondary"
                      disabled={mutation.isPending}
                      onClick={() => setAction(null)}
                    >
                      取消
                    </button>
                    <button
                      className={`button ${action === "reject" || action === "retire" ? "danger" : "primary"}`}
                      disabled={
                        mutation.isPending ||
                        reviewer.trim().length < 2 ||
                        reason.trim().length < 2
                      }
                    >
                      {mutation.isPending
                        ? "正在保存…"
                        : `确认${actionNames[action]}`}
                    </button>
                  </div>
                </form>
              ) : (
                <div className="modal-actions">
                  <button className="button secondary" onClick={onClose}>
                    关闭
                  </button>
                  {item.status === "proposed" && (
                    <>
                      <button
                        className="button secondary"
                        onClick={() => choose("reject")}
                      >
                        拒绝建议
                      </button>
                      <button
                        className="button primary"
                        onClick={() => choose("approve")}
                      >
                        <Check size={15} aria-hidden="true" />
                        批准发布
                      </button>
                    </>
                  )}
                  {item.status === "active" && (
                    <button
                      className="button danger"
                      onClick={() => choose("retire")}
                    >
                      退役经验
                    </button>
                  )}
                  {item.status === "retired" && (
                    <button
                      className="button primary"
                      onClick={() => choose("activate")}
                    >
                      重新批准
                    </button>
                  )}
                </div>
              )}
            </>
          )
        )}
      </div>
    </Modal>
  );
}

function CreateExperience({
  skills,
  sources,
  onClose,
  onCreated,
}: {
  skills: Skill[];
  sources: SkillDecisionSource[];
  onClose: () => void;
  onCreated: (item: SkillExperience) => void;
}) {
  const [decisionId, setDecisionId] = useState("");
  const [skillId, setSkillId] = useState("");
  const [section, setSection] = useState<"method" | "wording">("method");
  const [content, setContent] = useState("");
  const selected = sources.find((item) => item.decision_id === decisionId);
  const client = useQueryClient();
  const mutation = useMutation({
    mutationFn: () =>
      post<SkillExperience>("/skill-experiences/from-decision", {
        decision_id: decisionId,
        skill_id: skillId,
        change: {
          section,
          action: "append",
          content: content.trim(),
          target: "experience_notes",
        },
      }),
    onSuccess: (item) => {
      void client.invalidateQueries({ queryKey: ["skill-experiences"] });
      onCreated(item);
    },
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    mutation.mutate();
  }
  return (
    <Modal title="从人工裁决起草方法建议" onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <p className="form-intro">
          由你编写调查方法或说明建议，来源案件、审核运行和裁决信息由系统绑定。保存为待审批记录，不会直接发布。
        </p>
        <label>
          来源人工裁决
          <select
            value={decisionId}
            onChange={(event) => setDecisionId(event.target.value)}
            required
            disabled={mutation.isPending}
          >
            <option value="">请选择已保存的裁决</option>
            {sources.map((source) => (
              <option key={source.decision_id} value={source.decision_id}>
                {source.case_id} · {source.check_id} · {source.reviewer} ·{" "}
                {time(source.at)}
              </option>
            ))}
          </select>
        </label>
        {selected && (
          <div className="experience-source-preview">
            <strong>裁决理由</strong>
            <p>{selected.comment}</p>
            <span className="mono">运行 {selected.run_id}</span>
          </div>
        )}
        <label>
          适用角色
          <select
            value={skillId}
            onChange={(event) => setSkillId(event.target.value)}
            required
            disabled={mutation.isPending}
          >
            <option value="">请选择角色规范</option>
            {skills.map((skill) => (
              <option key={skill.name} value={skill.name}>
                {skill.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          建议类型
          <select
            value={section}
            onChange={(event) =>
              setSection(event.target.value as "method" | "wording")
            }
            disabled={mutation.isPending}
          >
            <option value="method">调查方法</option>
            <option value="wording">说明写法</option>
          </select>
        </label>
        <label>
          建议内容
          <textarea
            rows={5}
            value={content}
            onChange={(event) => setContent(event.target.value)}
            required
            minLength={10}
            maxLength={3000}
            disabled={mutation.isPending}
            placeholder="说明应如何定位证据、开展调查或表达核验依据。"
          />
        </label>
        <p className="field-hint">
          不得把方法建议写成放宽审核规则、代替人工裁决或改变检查结论的指令。
        </p>
        <ErrorNotice error={mutation.error} />
        <div className="modal-actions">
          <button
            type="button"
            className="button secondary"
            onClick={onClose}
            disabled={mutation.isPending}
          >
            取消
          </button>
          <button
            className="button primary"
            disabled={
              mutation.isPending ||
              !decisionId ||
              !skillId ||
              content.trim().length < 10
            }
          >
            {mutation.isPending ? "正在保存…" : "保存待审批建议"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
