import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, FileText } from "lucide-react";
import {
  encode,
  request,
  type Document,
  type Evidence,
  type List,
  type PageEvidence,
} from "./api";
import { Empty, ErrorNotice, JsonDetails, Loading } from "./common";

export default function EvidencePanel({
  runId,
  selected,
}: {
  runId: string;
  selected: Evidence | null;
}) {
  const [doc, setDoc] = useState("");
  const [page, setPage] = useState(1);
  const root = `/runs/${encode(runId)}`;
  const documents = useQuery({
    queryKey: ["documents-v2", runId],
    queryFn: () => request<List<Document>>(`${root}/documents`),
    refetchInterval: 5000,
  });
  useEffect(() => {
    if (!selected) return;
    const match = documents.data?.items.find(
      (item) => item.id === selected.doc_id || item.doc_id === selected.doc_id,
    );
    setDoc(match?.id ?? selected.doc_id);
    setPage(selected.page);
  }, [selected, runId]);
  useEffect(() => {
    if (!doc && documents.data?.items.length)
      setDoc(documents.data.items[0].id);
  }, [documents.data, doc]);
  const current = documents.data?.items.find(
    (item) => item.id === doc || item.doc_id === doc,
  );
  const pages = current?.source_pages?.length
    ? current.source_pages
    : Array.from({ length: current?.pages ?? 0 }, (_, index) => index + 1);
  const pageIndex = pages.indexOf(page);
  useEffect(() => {
    if (current && doc !== current.id) setDoc(current.id);
    if (pages.length && !pages.includes(page)) setPage(pages[0]);
  }, [current, doc, page]);
  const evidence = useQuery({
    queryKey: ["evidence-v2", runId, doc, page],
    queryFn: () =>
      request<PageEvidence>(`${root}/documents/${encode(doc)}/pages/${page}`),
    enabled: !!doc && pageIndex >= 0,
  });
  const fields = useQuery({
    queryKey: ["fields-v2", runId, doc],
    queryFn: () =>
      request<{ items: unknown[]; history: unknown[] }>(
        `${root}/documents/${encode(doc)}/fields`,
      ),
    enabled: !!doc,
  });
  const box =
    selected?.page === page &&
    selected &&
    (selected.doc_id === doc || selected.doc_id === current?.doc_id)
      ? selected.bbox
      : null;
  return (
    <section className="panel evidence-panel">
      <div className="panel-heading">
        <h2>
          <FileText size={18} aria-hidden="true" />
          原文证据
        </h2>
        <span>{documents.data?.count ?? 0} 份材料</span>
      </div>
      <ErrorNotice error={documents.error} />
      {!documents.data?.items.length ? (
        <Empty>材料登记后，这里会显示原文和字段记录。</Empty>
      ) : (
        <>
          <label className="document-picker">
            选择材料
            <select
              value={doc}
              onChange={(event) => {
                setDoc(event.target.value);
                const next = documents.data.items.find(
                  (item) => item.id === event.target.value,
                );
                setPage(next?.source_pages?.[0] ?? 1);
              }}
            >
              {documents.data.items.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.id} {item.file_name}
                </option>
              ))}
            </select>
          </label>
          <div className="page-control">
            <button
              aria-label="上一页"
              disabled={pageIndex <= 0}
              onClick={() => setPage(pages[pageIndex - 1])}
            >
              <ChevronLeft size={18} />
            </button>
            <span>
              原文第 {page} 页 · {pageIndex + 1} / {pages.length}
            </span>
            <button
              aria-label="下一页"
              disabled={pageIndex < 0 || pageIndex >= pages.length - 1}
              onClick={() => setPage(pages[pageIndex + 1])}
            >
              <ChevronRight size={18} />
            </button>
          </div>
          <ErrorNotice error={evidence.error} />
          {evidence.isPending ? (
            <Loading />
          ) : (
            evidence.data && (
              <>
                <div className="page-image">
                  <img
                    src={evidence.data.image_url}
                    width={evidence.data.width}
                    height={evidence.data.height}
                    alt={`${current?.file_name ?? doc} 第 ${page} 页原文`}
                  />
                  {box && (
                    <span
                      aria-label="证据区域"
                      className="evidence-box"
                      style={{
                        left: `${(100 * box.x0) / evidence.data.width}%`,
                        top: `${(100 * box.y0) / evidence.data.height}%`,
                        width: `${(100 * (box.x1 - box.x0)) / evidence.data.width}%`,
                        height: `${(100 * (box.y1 - box.y0)) / evidence.data.height}%`,
                      }}
                    />
                  )}
                </div>
                {evidence.data.warning && (
                  <p className="notice">{evidence.data.warning}</p>
                )}
                <ol className="source-lines" aria-label="原文行号">
                  {evidence.data.lines.map((line) => (
                    <li
                      key={line.ref}
                      className={line.ref === selected?.ref ? "highlight" : ""}
                    >
                      <code>{line.ref}</code>
                      <span>{line.text}</span>
                    </li>
                  ))}
                </ol>
              </>
            )
          )}
          <ErrorNotice error={fields.error} />
          {fields.data && (
            <JsonDetails title="字段值与提交历史" data={fields.data} />
          )}
        </>
      )}
    </section>
  );
}
