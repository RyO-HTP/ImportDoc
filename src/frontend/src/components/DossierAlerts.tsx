import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { ConsistencyReport, DocumentExtraction, ShipmentDetail } from "../api/types";
import { LocalizedStatus } from "./ui";

function AlertList({ title, items }: { title: string; items: ReactNode[] }) {
  if (!items.length) return null;
  return (
    <div>
      <h3 className="type-caption-strong text-ink">{title} · {items.length}</h3>
      <ul className="type-caption mt-1 list-disc space-y-1 pl-5 text-ink-80">
        {items.map((item, index) => <li key={index} className="break-words">{item}</li>)}
      </ul>
    </div>
  );
}

export default function DossierAlerts({ shipmentId, documents, duplicates, report, checkUnavailable, onReview }: {
  shipmentId: number;
  documents: DocumentExtraction[];
  duplicates?: ShipmentDetail["document_duplicates"];
  report?: ConsistencyReport;
  checkUnavailable?: boolean;
  onReview?: () => void;
}) {
  const failed = documents.filter(({ document }) => document.status === "FAILED");
  const pending = documents.filter(({ document }) => ["UPLOADED", "CLASSIFIED", "PROCESSING"].includes(document.status));
  const unclear = documents.filter(({ document, sections }) => document.status === "EXTRACTED" &&
    (sections?.length
      ? sections.some((section) => !section.doc_type || ["UNKNOWN", "MIXED_BUNDLE"].includes(section.doc_type))
      : !document.doc_type || ["UNKNOWN", "MIXED_BUNDLE"].includes(document.doc_type)));
  const uncertain = failed.length + pending.length + unclear.length > 0;
  const readiness = report?.readiness;
  const scoped = Boolean(readiness && !readiness.scope_issue);
  const missing = readiness && !readiness.scope_ambiguous && !uncertain
    ? readiness.criteria.filter((criterion) => criterion.required && criterion.status === "MISSING"
      && (scoped || criterion.document === "STANDARD"))
    : [];
  const missingFiles = missing.filter((criterion) => criterion.document);
  const missingFields = missing.filter((criterion) => !criterion.document);
  const blockers = readiness?.check_current
    ? report?.findings.filter((finding) => readiness.blocking_findings?.includes(finding.id)) ?? []
    : [];
  const groups = [
    { title: "Thiếu chứng từ cần bổ sung", items: missingFiles.map((criterion) => criterion.label) },
    { title: "Tệp trùng đã được bỏ qua", items: (duplicates?.ignored_uploads ?? []).map((row) =>
      row.filename === row.existing_filename ? row.filename : `${row.filename} trùng nội dung với ${row.existing_filename}`) },
    { title: "Có thể trùng phiên bản", items: (duplicates?.possible_versions ?? []).map((row) =>
      `${row.filename} và ${row.existing_filename}`) },
    { title: "Tệp xử lý thất bại", items: failed.map(({ document }) =>
      <>{document.filename}{document.error ? <> · {document.error}</> : null}</>) },
    { title: "Tệp chưa xử lý xong", items: pending.map(({ document }) => document.filename) },
    { title: "Tệp cần xác nhận loại chứng từ", items: unclear.map(({ document }) => document.filename) },
    { title: "Thiếu thông tin khai báo", items: missingFields.map((criterion) => criterion.label) },
    { title: "Sai lệch nghiệp vụ cần xử lý", items: blockers.map((finding) => `${finding.title} · ${finding.explanation}`) },
  ].filter(({ items }) => items.length > 0);
  const scopeIssue = documents.length && !uncertain ? readiness?.scope_issue : null;
  const verifyCount = scoped ? readiness?.verify ?? 0 : 0;
  const messages = [
    !documents.length ? "Hồ sơ chưa có tệp chứng từ." : null,
    uncertain && "Rà soát các tệp trên để xác định hồ sơ còn thiếu chứng từ nào.",
    scopeIssue,
    verifyCount > 0 && `${verifyCount} chỉ tiêu cần xác minh trước khi khai báo.`,
    report?.stale && "Hồ sơ đã thay đổi. Chạy lại kiểm tra chéo để cập nhật kết quả.",
    checkUnavailable && "Chưa tải được tình trạng sẵn sàng khai báo. Mở Kiểm tra chéo để kiểm tra lại.",
  ].filter(Boolean);
  if (!groups.length && !messages.length) return null;
  const duplicatesCount = (duplicates?.ignored_uploads.length ?? 0) + (duplicates?.possible_versions.length ?? 0);
  const summary = [
    missingFiles.length > 0 && `Thiếu ${missingFiles.length} chứng từ`,
    duplicatesCount > 0 && `${duplicatesCount} mục trùng hoặc nghi trùng`,
    (uncertain || missingFields.length > 0 || blockers.length > 0 || verifyCount > 0) && "Cần rà soát",
  ].filter(Boolean).join(" · ");

  return (
    <details className="shrink-0 rounded-lg border border-hairline bg-canvas">
      <summary className="type-caption-strong cursor-pointer rounded-lg bg-parchment px-3 py-2 text-ink">
        Cảnh báo hồ sơ chứng từ
        {summary ? <LocalizedStatus tone="amber" className="ml-2">{summary}</LocalizedStatus> : null}
      </summary>
      <div className="max-h-60 space-y-3 overflow-y-auto px-3 py-3 sm:px-4">
        {groups.map(({ title, items }) => <AlertList key={title} title={title} items={items} />)}
        {messages.map((message, index) => <p key={index} className="type-caption text-ink-80">{message}</p>)}
        <div className="flex flex-wrap gap-x-5 gap-y-2">
          <Link to={`/shipments/${shipmentId}/upload?mode=append`} className="type-caption text-action underline">
            Bổ sung hoặc kiểm tra tệp
          </Link>
          {onReview ? (
            <button type="button" onClick={(event) => {
              event.currentTarget.closest("details")?.removeAttribute("open");
              onReview();
            }} className="type-caption text-action underline">Mở kiểm tra chéo</button>
          ) : null}
        </div>
      </div>
    </details>
  );
}
