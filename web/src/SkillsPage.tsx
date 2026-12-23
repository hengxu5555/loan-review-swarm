import { Fragment, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowRight, BookOpen, FileText, ShieldCheck } from "lucide-react";
import {
  key,
  label,
  request,
  type List,
  type Skill,
  type SkillDetail,
} from "./api";
import { Empty, ErrorNotice, Loading } from "./components/common";
import ExperiencesPanel from "./ExperiencesPanel";

function inline(text: string): ReactNode {
  return text
    .split(/(`[^`]+`|\*\*[^*]+\*\*)/g)
    .map((part, index) =>
      part.startsWith("`") ? (
        <code key={index}>{part.slice(1, -1)}</code>
      ) : part.startsWith("**") ? (
        <strong key={index}>{part.slice(2, -2)}</strong>
      ) : (
        <Fragment key={index}>{part}</Fragment>
      ),
    );
}
export function MethodContent({ content }: { content: string }) {
  const body = content.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n/, "");
  const blocks = body.trim().split(/\n\s*\n/);
  return (
    <div className="method-content">
      {blocks.map((block, index) => {
        const lines = block.split("\n");
        if (block.startsWith("# "))
          return <h2 key={index}>{inline(block.slice(2))}</h2>;
        if (block.startsWith("## "))
          return <h3 key={index}>{inline(block.slice(3))}</h3>;
        if (lines.every((line) => /^\d+\. /.test(line)))
          return (
            <ol key={index}>
              {lines.map((line, i) => (
                <li key={i}>{inline(line.replace(/^\d+\. /, ""))}</li>
              ))}
            </ol>
          );
        if (lines.every((line) => line.startsWith("- ")))
          return (
            <ul key={index}>
              {lines.map((line, i) => (
                <li key={i}>{inline(line.slice(2))}</li>
              ))}
            </ul>
          );
        return <p key={index}>{inline(block)}</p>;
      })}
    </div>
  );
}
export default function SkillsPage() {
  const [search, setSearch] = useSearchParams();
  const view = search.get("view") === "experiences" ? "experiences" : "roles";
  const methods = useQuery({
    queryKey: ["skills"],
    queryFn: () => request<List<Skill>>("/skills"),
  });
  const roleOrder = [
    "chief_reviewer",
    "condition_analyst",
    "completeness_reviewer",
    "contract_reviewer",
    "payment_reviewer",
  ];
  const items = [...(methods.data?.items ?? [])].sort(
    (a, b) => roleOrder.indexOf(a.role) - roleOrder.indexOf(b.role),
  );
  const selected =
    items.find((item) => item.name === search.get("role")) ?? items[0];
  const detail = useQuery({
    queryKey: ["skill", selected?.name],
    queryFn: () => request<SkillDetail>(`/skills/${key(selected!.name)}`),
    enabled: !!selected && view === "roles",
  });
  return (
    <div className="page">
      <div className="page-heading">
        <div>
          <div className="eyebrow">ROLE PLAYBOOKS</div>
          <h1>协作方法库</h1>
          <p>查看角色规范，审阅来源明确的方法建议与审批记录。</p>
        </div>
      </div>
      <div className="info-banner method-boundary">
        <BookOpen size={18} />
        <span>
          角色规范与方法经验仅用于调查方法和说明写法。人工批准经验不改变审核规则、检查结论或口径，模型生成质量仍需实际验证。
        </span>
      </div>
      <div className="knowledge-links">
        <span>
          <ShieldCheck size={16} />
          人工批准的审核口径已支持后案复用。
        </span>
        <Link to="/policies">
          查看口径库 <ArrowRight size={14} />
        </Link>
        <Link to="/evals">
          E1–E6 演进报告 <ArrowRight size={14} />
        </Link>
      </div>
      <div className="tabs method-view-tabs" aria-label="方法库内容">
        {[
          ["roles", "角色规范"],
          ["experiences", "方法经验"],
        ].map(([value, text]) => (
          <button
            key={value}
            className={view === value ? "active" : ""}
            aria-pressed={view === value}
            onClick={() =>
              setSearch((previous) => {
                const next = new URLSearchParams(previous);
                next.set("view", value);
                next.delete("experience");
                return next;
              })
            }
          >
            {text}
          </button>
        ))}
      </div>
      <ErrorNotice error={methods.error} retry={() => void methods.refetch()} />
      {view === "experiences" ? (
        <ExperiencesPanel skills={items} />
      ) : methods.isPending ? (
        <Loading />
      ) : !items.length ? (
        <Empty title="暂无角色规范" />
      ) : (
        <div className="method-layout">
          <nav className="method-list" aria-label="角色操作规范">
            {items.map((item, index) => (
              <button
                key={item.name}
                className={`method-selector ${selected?.name === item.name ? "selected" : ""}`}
                aria-pressed={selected?.name === item.name}
                aria-controls="role-method"
                onClick={() => setSearch({ view: "roles", role: item.name })}
              >
                <span className="method-index">
                  {String(index + 1).padStart(2, "0")}
                </span>
                <span>
                  <strong>{item.label || label(item.role) || item.name}</strong>
                  <small>{item.name}</small>
                </span>
                <ArrowRight size={14} />
              </button>
            ))}
            <p className="method-list-note">
              {items.length} 个角色规范 · 方法建议须经人工批准后发布。
            </p>
          </nav>
          <section
            className="panel method-detail"
            id="role-method"
            aria-label={selected?.label || selected?.name}
          >
            <div className="method-toolbar">
              <span>
                <FileText size={15} />
                {selected?.name}
              </span>
              <span className="badge badge-info">角色规范 · 可查看</span>
            </div>
            {detail.isPending ? (
              <Loading text="正在读取角色规范…" />
            ) : (
              <>
                <ErrorNotice
                  error={detail.error}
                  retry={() => void detail.refetch()}
                />
                {detail.data && (
                  <>
                    <MethodContent content={detail.data.content} />
                    <div className="method-sources">
                      <span>来源文件</span>
                      {detail.data.files.map((file) => (
                        <code key={file}>{file}</code>
                      ))}
                      <span>维护者编写 · 可追溯规范</span>
                    </div>
                  </>
                )}
              </>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
