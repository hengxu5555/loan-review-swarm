import { useEffect, useRef, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  FileText,
  Minus,
  Plus,
} from "lucide-react";
import {
  GlobalWorkerOptions,
  getDocument,
  type PDFDocumentProxy,
} from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { documentUrl, label, type Document, type Evidence } from "../api";
import { Empty, ErrorNotice, Loading } from "./common";
GlobalWorkerOptions.workerSrc = workerUrl;
export default function PdfPreview({
  caseId,
  documents,
  evidence,
  selectedDocumentId,
  selectionVersion,
}: {
  caseId: string;
  documents: Document[];
  evidence: Evidence | null;
  selectedDocumentId: string | null;
  selectionVersion: number;
}) {
  const [docId, setDocId] = useState("");
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(1);
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [size, setSize] = useState({ width: 595, height: 842, scale: 1 });
  const [containerWidth, setContainerWidth] = useState(500);
  const canvas = useRef<HTMLCanvasElement>(null);
  const container = useRef<HTMLDivElement>(null);
  const highlight = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!documents.some((doc) => doc.doc_id === docId)) {
      setDocId(documents[0]?.doc_id ?? "");
      setPage(1);
    }
  }, [documents, docId]);
  useEffect(() => {
    if (selectedDocumentId) {
      setDocId(selectedDocumentId);
      setPage(1);
    }
  }, [selectedDocumentId, selectionVersion]);
  useEffect(() => {
    if (evidence) {
      setDocId(evidence.doc_id);
      setPage(evidence.page);
    }
  }, [evidence]);
  useEffect(() => {
    const node = container.current;
    if (!node) return;
    const observer = new ResizeObserver((entries) =>
      setContainerWidth(entries[0].contentRect.width),
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (!docId) return;
    setBusy(true);
    setError(null);
    setPdf(null);
    let active = true;
    const task = getDocument({
      url: documentUrl(caseId, docId),
      cMapUrl: "/pdfjs/cmaps/",
      cMapPacked: true,
      standardFontDataUrl: "/pdfjs/standard_fonts/",
      useSystemFonts: true,
    });
    void task.promise
      .then((result) => {
        if (active) setPdf(result);
      })
      .catch((reason) => {
        if (active) {
          setError(reason);
          setBusy(false);
        }
      });
    return () => {
      active = false;
      void task.destroy();
    };
  }, [caseId, docId]);
  useEffect(() => {
    if (!pdf || !canvas.current) return;
    let cancelled = false;
    let rendering:
      | ReturnType<Awaited<ReturnType<PDFDocumentProxy["getPage"]>>["render"]>
      | undefined;
    setBusy(true);
    void pdf
      .getPage(page)
      .then((pdfPage) => {
        if (cancelled || !canvas.current) return;
        const base = pdfPage.getViewport({ scale: 1 });
        const scale = Math.max(0.25, (containerWidth - 32) / base.width) * zoom;
        const viewport = pdfPage.getViewport({ scale });
        const ratio = window.devicePixelRatio || 1;
        const context = canvas.current.getContext("2d");
        if (!context) throw new Error("无法创建文档画布");
        canvas.current.width = Math.floor(viewport.width * ratio);
        canvas.current.height = Math.floor(viewport.height * ratio);
        canvas.current.style.width = `${viewport.width}px`;
        canvas.current.style.height = `${viewport.height}px`;
        setSize({ width: viewport.width, height: viewport.height, scale });
        rendering = pdfPage.render({
          canvasContext: context,
          viewport,
          transform: ratio !== 1 ? [ratio, 0, 0, ratio, 0, 0] : undefined,
        });
        return rendering.promise;
      })
      .then(() => {
        if (!cancelled) {
          setBusy(false);
          if (evidence)
            window.setTimeout(
              () =>
                highlight.current?.scrollIntoView({
                  block: "center",
                  inline: "nearest",
                  behavior: window.matchMedia(
                    "(prefers-reduced-motion: reduce)",
                  ).matches
                    ? "auto"
                    : "smooth",
                }),
              50,
            );
        }
      })
      .catch((reason) => {
        if (!cancelled) {
          setError(reason);
          setBusy(false);
        }
      });
    return () => {
      cancelled = true;
      rendering?.cancel();
    };
  }, [pdf, page, containerWidth, zoom, evidence]);
  const selected = documents.find((doc) => doc.doc_id === docId);
  const box =
    evidence?.doc_id === docId && evidence.page === page ? evidence.bbox : null;
  return (
    <section className="document-panel panel">
      <div className="panel-title">
        <div>
          <FileText size={17} aria-hidden="true" />
          <h2>原始材料</h2>
          <span className="count">{documents.length}</span>
        </div>
        {selected && (
          <a
            className="icon-button"
            href={documentUrl(caseId, docId)}
            target="_blank"
            rel="noreferrer"
            aria-label="在新窗口打开原始材料"
          >
            <ExternalLink size={16} />
          </a>
        )}
      </div>
      <div className="document-select">
        <label className="sr-only" htmlFor="document-select">
          选择单据
        </label>
        <select
          id="document-select"
          value={docId}
          onChange={(event) => {
            setDocId(event.target.value);
            setPage(1);
          }}
        >
          {documents.map((doc) => (
            <option key={doc.doc_id} value={doc.doc_id}>
              {label(doc.doc_type)} · {doc.file_name}
            </option>
          ))}
        </select>
      </div>
      <div className="pdf-toolbar">
        <div>
          <button
            className="icon-button"
            aria-label="上一页"
            disabled={page <= 1}
            onClick={() => setPage(page - 1)}
          >
            <ChevronLeft size={16} />
          </button>
          <span>
            第 {page} / {pdf?.numPages ?? selected?.pages ?? "—"} 页
          </span>
          <button
            className="icon-button"
            aria-label="下一页"
            disabled={!pdf || page >= pdf.numPages}
            onClick={() => setPage(page + 1)}
          >
            <ChevronRight size={16} />
          </button>
        </div>
        <div>
          <button
            className="icon-button"
            aria-label="缩小文档"
            disabled={zoom <= 0.6}
            onClick={() => setZoom(Math.max(0.6, zoom - 0.2))}
          >
            <Minus size={15} />
          </button>
          <span>{Math.round(zoom * 100)}%</span>
          <button
            className="icon-button"
            aria-label="放大文档"
            disabled={zoom >= 2}
            onClick={() => setZoom(Math.min(2, zoom + 0.2))}
          >
            <Plus size={15} />
          </button>
        </div>
      </div>
      <div className="pdf-container" ref={container}>
        {error ? (
          <ErrorNotice error={error} />
        ) : !documents.length ? (
          <Empty title="暂无材料" />
        ) : (
          <>
            <div
              className="paper"
              style={{ width: size.width, minHeight: size.height }}
            >
              <canvas
                ref={canvas}
                aria-label={`${selected?.file_name ?? "单据"}第 ${page} 页`}
                role="img"
              />
              {box && (
                <div
                  ref={highlight}
                  className="evidence-highlight"
                  aria-label={`已定位证据：${evidence?.text}`}
                  style={{
                    left: box.x0 * size.scale,
                    top: box.y0 * size.scale,
                    width: (box.x1 - box.x0) * size.scale,
                    height: Math.max(12, (box.y1 - box.y0) * size.scale),
                  }}
                />
              )}
            </div>
            {busy && (
              <div className="pdf-loading">
                <Loading text="正在渲染材料…" />
              </div>
            )}
          </>
        )}
      </div>
      {evidence && (
        <div className="evidence-excerpt">
          <span>原文证据 · 第 {evidence.page} 页</span>
          <p>{evidence.text || "此证据暂无文本摘录。"}</p>
          {!evidence.bbox && <small>已定位到页面；原始证据未提供坐标。</small>}
        </div>
      )}
    </section>
  );
}
