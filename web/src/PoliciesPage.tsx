import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  FlaskConical,
  Plus,
  Search,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import {
  key,
  label,
  post,
  request,
  type List,
  type Policy,
  type DryRun,
} from "./api";
import { Badge, Empty, ErrorNotice, Loading, Modal } from "./components/common";
import { PageTitle } from "./App";
const fields: Record<string, string> = {
  "approval.purpose.value": "批复 · 贷款用途",
  "approval.product.value": "批复 · 贷款产品",
  "drawdown.amount.value": "提款 · 金额",
  "drawdown.purpose.value": "提款 · 用途",
  "trade_contracts[*].subject.value": "交易合同 · 标的物",
  "invoices[*].items[*].name.value": "发票 · 品名",
  "payee_license.business_scope.value": "营业执照 · 经营范围",
  "payee_license.name.value": "营业执照 · 企业名称",
  "entrusted_payment.payee_name.value": "受托支付 · 收款人",
};
const ops: Record<string, string> = {
  eq: "等于",
  ne: "不等于",
  in: "属于以下选项",
  not_in: "不属于以下选项",
  contains: "包含",
  contains_any: "包含任一关键词",
  regex: "匹配表达式",
  lte: "小于或等于",
  gte: "大于或等于",
  between: "介于",
  exists: "有值",
  not_exists: "无值",
};
type Predicate = Policy["when"]["all"][number];
export default function PoliciesPage() {
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<Policy | null>(null);
  const data = useQuery({
    queryKey: ["policies"],
    queryFn: () => request<List<Policy>>("/policies"),
  });
  const items = data.data?.items ?? [];
  const filtered = items.filter(
    (item) =>
      (filter === "all" || item.status === filter) &&
      `${item.title} ${item.policy_id} ${item.check_id}`
        .toLowerCase()
        .includes(query.toLowerCase()),
  );
  return (
    <div className="page">
      <PageTitle
        eyebrow="REVIEW POLICIES"
        title="审核口径库"
        subtitle="将人工判断沉淀为有边界、可验证、可追溯的审核方法。"
      />
      <div className="info-banner">
        <ShieldCheck size={18} />
        <span>
          口径由人工裁决产生，经干跑验证与审批后生效。阻断级检查不允许被口径放宽。
        </span>
      </div>
      <section className="panel">
        <div className="list-toolbar">
          <div className="tabs" aria-label="口径状态筛选">
            {[
              ["all", "全部口径"],
              ["PROPOSED", "待审批"],
              ["ACTIVE", "已生效"],
              ["RETIRED", "已停用"],
            ].map(([value, text]) => (
              <button
                key={value}
                className={value === filter ? "active" : ""}
                aria-pressed={value === filter}
                onClick={() => setFilter(value)}
              >
                {text}
              </button>
            ))}
          </div>
          <label className="search-box">
            <Search size={16} />
            <span className="sr-only">搜索审核口径</span>
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="搜索口径 / 检查项"
            />
          </label>
        </div>
        <ErrorNotice error={data.error} retry={() => void data.refetch()} />
        {data.isPending ? (
          <Loading />
        ) : !filtered.length ? (
          <Empty
            title="暂无符合条件的审核口径"
            icon={<ShieldCheck size={34} />}
          >
            处理人工裁决时勾选“沉淀为审核口径”，即可生成待审批草案。
          </Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>审核口径</th>
                  <th>目标检查</th>
                  <th>生效结果</th>
                  <th>状态</th>
                  <th>命中次数</th>
                  <th>版本</th>
                  <th>
                    <span className="sr-only">操作</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((item) => (
                  <tr key={`${item.policy_id}-${item.version}`}>
                    <td>
                      <button
                        className="text-button policy-title"
                        onClick={() => setSelected(item)}
                      >
                        {item.title}
                      </button>
                      <small className="mono">{item.policy_id}</small>
                    </td>
                    <td className="mono">{item.check_id}</td>
                    <td>
                      <Badge value={item.effect} />
                    </td>
                    <td>
                      <Badge value={item.status} />
                    </td>
                    <td>{item.hit_count}</td>
                    <td className="mono">v{item.version}</td>
                    <td>
                      <button
                        className="table-action"
                        onClick={() => setSelected(item)}
                      >
                        {item.status === "PROPOSED" ? "审阅草案" : "查看详情"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="table-footer">
          共 {filtered.length} 条口径<span>规则版本与来源裁决留痕</span>
        </div>
      </section>
      {selected && (
        <PolicyModal policy={selected} onClose={() => setSelected(null)} />
      )}
    </div>
  );
}
function PolicyModal({
  policy,
  onClose,
}: {
  policy: Policy;
  onClose: () => void;
}) {
  const [draft, setDraft] = useState(policy);
  const [reviewer, setReviewer] = useState("演示审核员");
  const [valueError, setValueError] = useState<string | null>(null);
  const [savedVersion, setSavedVersion] = useState(policy.version);
  const [savedSnapshot, setSavedSnapshot] = useState(JSON.stringify(policy));
  const client = useQueryClient();
  const editable = draft.status === "PROPOSED";
  const dirty = useMemo(
    () => JSON.stringify(draft) !== savedSnapshot,
    [draft, savedSnapshot],
  );
  const save = useMutation({
    mutationFn: () => post<Policy>("/policies", draft),
    onSuccess: (result) => {
      setDraft(result);
      setSavedVersion(result.version);
      setSavedSnapshot(JSON.stringify(result));
      dryRun.reset();
      void client.invalidateQueries({ queryKey: ["policies"] });
    },
  });
  const dryRun = useMutation({
    mutationFn: () =>
      post<DryRun>(`/policies/${key(policy.policy_id)}/dry-run`, {
        version: savedVersion,
      }),
  });
  const activate = useMutation({
    mutationFn: () =>
      post(`/policies/${key(policy.policy_id)}/activate`, {
        reviewer: reviewer.trim(),
        expected_version: draft.version,
      }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["policies"] });
      onClose();
    },
  });
  const retire = useMutation({
    mutationFn: () =>
      post(`/policies/${key(policy.policy_id)}/retire`, {
        reviewer: reviewer.trim(),
        expected_version: draft.version,
      }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["policies"] });
      onClose();
    },
  });
  function update(
    group: "all" | "any",
    index: number,
    patch: Partial<Predicate>,
  ) {
    setDraft((current) => ({
      ...current,
      when: {
        ...current.when,
        [group]: current.when[group].map((predicate, i) =>
          i === index ? { ...predicate, ...patch } : predicate,
        ),
      },
    }));
    dryRun.reset();
  }
  function setValue(
    group: "all" | "any",
    index: number,
    value: string,
    op: string,
  ) {
    try {
      const parsed = ["in", "not_in", "contains_any", "between"].includes(op)
        ? value
            .split("，")
            .join(",")
            .split(",")
            .map((text) => text.trim())
        : ["lte", "gte"].includes(op)
          ? value
          : value;
      update(group, index, { value: parsed });
      setValueError(null);
    } catch {
      setValueError("请检查匹配值的格式。");
    }
  }
  return (
    <Modal title={`审核口径 · ${policy.policy_id}`} onClose={onClose}>
      <div className="form policy-form">
        <div className="policy-modal-meta">
          <Badge value={draft.status} />
          <span className="mono">
            {draft.check_id} · v{draft.version}
          </span>
          <span>{draft.hit_count} 次命中</span>
        </div>
        <label>
          口径名称
          <input
            value={draft.title}
            maxLength={80}
            disabled={!editable}
            onChange={(event) =>
              setDraft({ ...draft, title: event.target.value })
            }
          />
        </label>
        <label>
          口径依据
          <textarea
            rows={3}
            minLength={10}
            value={draft.rationale}
            disabled={!editable}
            onChange={(event) =>
              setDraft({ ...draft, rationale: event.target.value })
            }
          />
        </label>
        {(["all", "any"] as const).map((group) => (
          <div className="condition-group" key={group}>
            <div>
              <h3>
                {group === "all" ? "同时满足以下条件" : "至少满足以下一项"}
              </h3>
              {editable && (
                <button
                  className="text-button"
                  onClick={() =>
                    setDraft({
                      ...draft,
                      when: {
                        ...draft.when,
                        [group]: [
                          ...draft.when[group],
                          {
                            path: "approval.purpose.value",
                            op: "eq",
                            value: "",
                          },
                        ],
                      },
                    })
                  }
                >
                  <Plus size={13} />
                  添加条件
                </button>
              )}
            </div>
            {!draft.when[group].length ? (
              <p className="muted">未设置</p>
            ) : (
              draft.when[group].map((predicate, index) => (
                <div className="condition-row" key={`${group}-${index}`}>
                  <label>
                    <span className="sr-only">条件字段</span>
                    <select
                      disabled={!editable}
                      value={predicate.path}
                      onChange={(event) =>
                        update(group, index, { path: event.target.value })
                      }
                    >
                      {!fields[predicate.path] && (
                        <option value={predicate.path}>{predicate.path}</option>
                      )}
                      {Object.entries(fields).map(([path, title]) => (
                        <option key={path} value={path}>
                          {title}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    <span className="sr-only">匹配方式</span>
                    <select
                      disabled={!editable}
                      value={predicate.op}
                      onChange={(event) =>
                        update(group, index, {
                          op: event.target.value as Predicate["op"],
                        })
                      }
                    >
                      {Object.entries(ops).map(([op, text]) => (
                        <option value={op} key={op}>
                          {text}
                        </option>
                      ))}
                    </select>
                  </label>
                  {!["exists", "not_exists"].includes(predicate.op) && (
                    <label>
                      <span className="sr-only">匹配值</span>
                      <input
                        disabled={!editable}
                        value={
                          Array.isArray(predicate.value)
                            ? predicate.value.join(", ")
                            : String(predicate.value ?? "")
                        }
                        placeholder={
                          ["in", "not_in", "contains_any", "between"].includes(
                            predicate.op,
                          )
                            ? "多个值用逗号分隔"
                            : "匹配值"
                        }
                        onChange={(event) =>
                          setValue(
                            group,
                            index,
                            event.target.value,
                            predicate.op,
                          )
                        }
                      />
                    </label>
                  )}
                  {editable && (
                    <button
                      className="icon-button"
                      aria-label="移除此条件"
                      onClick={() =>
                        setDraft({
                          ...draft,
                          when: {
                            ...draft.when,
                            [group]: draft.when[group].filter(
                              (_, i) => i !== index,
                            ),
                          },
                        })
                      }
                    >
                      <Trash2 size={15} />
                    </button>
                  )}
                </div>
              ))
            )}
          </div>
        ))}
        <label>
          条件满足时的结果
          <select
            value={draft.effect}
            disabled={!editable}
            onChange={(event) =>
              setDraft({
                ...draft,
                effect: event.target.value as Policy["effect"],
              })
            }
          >
            <option value="pass">通过</option>
            <option value="warn">提示</option>
            <option value="fail">不符</option>
          </select>
        </label>
        <div className="source-decisions">
          <span>来源裁决</span>
          {draft.source_decision_ids.map((id) => (
            <code key={id}>{id}</code>
          ))}
        </div>
        {editable && (
          <>
            <div className="dry-run-heading">
              <div>
                <h3>生效前验证</h3>
                <p>在当前已导入案件上预览影响。</p>
              </div>
              <button
                className="button secondary"
                disabled={dirty || dryRun.isPending || save.isPending}
                onClick={() => dryRun.mutate()}
              >
                <FlaskConical size={15} />
                {dryRun.isPending ? "验证中…" : "运行干跑"}
              </button>
            </div>
            {dirty && (
              <p className="field-hint">条件已修改，请保存草案后再运行干跑。</p>
            )}
            {dryRun.data && (
              <div className="dry-run-results">
                {dryRun.data.items.length ? (
                  <table>
                    <thead>
                      <tr>
                        <th>案件</th>
                        <th>应用前</th>
                        <th>应用后</th>
                      </tr>
                    </thead>
                    <tbody>
                      {dryRun.data.items.map((item) => (
                        <tr key={item.case_id}>
                          <td className="mono">{item.case_id}</td>
                          <td>{label(item.before)}</td>
                          <td>{label(item.after)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : (
                  <p>当前没有可验证的案件，请先载入并审核样例。</p>
                )}
              </div>
            )}
          </>
        )}
        <label>
          审核员
          <input
            value={reviewer}
            onChange={(event) => setReviewer(event.target.value)}
            disabled={draft.status === "RETIRED"}
          />
        </label>
        <ErrorNotice
          error={
            valueError ||
            save.error ||
            dryRun.error ||
            activate.error ||
            retire.error
          }
        />
        <div className="modal-actions">
          <button className="button secondary" onClick={onClose}>
            关闭
          </button>
          {editable && (
            <>
              <button
                className="button secondary"
                disabled={
                  save.isPending ||
                  !dirty ||
                  draft.rationale.trim().length < 10 ||
                  !draft.title.trim()
                }
                onClick={() => save.mutate()}
              >
                {save.isPending ? "保存中…" : "保存草案"}
              </button>
              <button
                className="button primary"
                disabled={
                  activate.isPending ||
                  !dryRun.isSuccess ||
                  !dryRun.data?.count ||
                  dirty ||
                  !reviewer.trim()
                }
                onClick={() => activate.mutate()}
              >
                <Check size={15} />
                {activate.isPending ? "审批中…" : "批准生效"}
              </button>
            </>
          )}
          {draft.status === "ACTIVE" && (
            <button
              className="button danger"
              disabled={retire.isPending || !reviewer.trim()}
              onClick={() => retire.mutate()}
            >
              {retire.isPending ? "停用中…" : "停用此口径"}
            </button>
          )}
        </div>
      </div>
    </Modal>
  );
}
