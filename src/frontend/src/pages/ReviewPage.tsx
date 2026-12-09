import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { ConsistencySource, ConsistencyValue, DocumentExtraction, DocumentSection, FieldRow, GridSheet, TemplateCell } from "../api/types";
import { DocumentSource } from "../components/DocumentViewer";
import ConsistencyPanel from "../components/ConsistencyPanel";
import DossierAlerts from "../components/DossierAlerts";
import ReviewSearch, { reviewFieldTerms, reviewSearch } from "../components/ReviewSearch";
import { documentTypeLabel } from "../api/documentTypes";
import { rowsForDocument, type ReviewFieldRow } from "./extractionPresentation";
import {
  Button,
  Callout,
  Chip,
  Container,
  EmptyState,
  LocalizedStatus,
  Section,
  Spinner,
  StatusBadge,
  Table,
  TableHeadCell,
} from "../components/ui";
import type { Tone } from "../components/ui";

const DEFAULT_TEMPLATE = "tokhai_import_v1";

interface EvidenceTarget {
  documentId: number;
  fieldId?: number;
  page: number | null;
  bbox: number[] | null;
  cellRef: string | null;
  label: string;
  searchText?: string | null;
  fieldKey?: string | null;
}

const columnToIndex = (letters: string): number =>
  letters
    .toUpperCase()
    .split("")
    .reduce((acc, ch) => acc * 26 + (ch.charCodeAt(0) - 64), 0) - 1;

function columnIndexToLabel(col: number): string {
  let label = "";
  let n = col;
  while (n >= 0) {
    label = String.fromCharCode(65 + (n % 26)) + label;
    n = Math.floor(n / 26) - 1;
  }
  return label;
}

function cellLabel(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return "";
}

const MONO = '[font-family:ui-monospace,"SF Mono",SFMono-Regular,Menlo,monospace]';

/* -------------------------------------------------------------------------- */
/* Merged-cell template grid                                                  */
/* -------------------------------------------------------------------------- */

interface MergeSpan {
  rowStart: number;
  colStart: number;
  rowSpan: number;
  colSpan: number;
}

interface MergeMap {
  anchors: Map<string, MergeSpan>;
  covered: Set<string>;
}

function cellKey(row: number, col: number): string {
  return `${row}:${col}`;
}

function buildMergeMap(merges: string[] | undefined): MergeMap {
  const anchors = new Map<string, MergeSpan>();
  const covered = new Set<string>();
  for (const ref of merges ?? []) {
    const match = /^([A-Za-z]+)(\d+)(?::([A-Za-z]+)(\d+))?$/.exec(ref.trim());
    if (!match) continue;
    const colStart = columnToIndex(match[1]);
    const rowStart = Number(match[2]) - 1;
    const colEnd = match[3] ? columnToIndex(match[3]) : colStart;
    const rowEnd = match[4] ? Number(match[4]) - 1 : rowStart;
    if (rowStart < 0 || colStart < 0 || rowEnd < rowStart || colEnd < colStart) continue;
    const span: MergeSpan = {
      rowStart,
      colStart,
      rowSpan: rowEnd - rowStart + 1,
      colSpan: colEnd - colStart + 1,
    };
    anchors.set(cellKey(rowStart, colStart), span);
    for (let r = rowStart; r <= rowEnd; r += 1) {
      for (let c = colStart; c <= colEnd; c += 1) {
        if (r !== rowStart || c !== colStart) covered.add(cellKey(r, c));
      }
    }
  }
  return { anchors, covered };
}

interface TemplateSheetTableProps {
  sheet: GridSheet;
  cells: Record<string, TemplateCell>;
  selectedField: string | null;
  onValueClick: (cellRef: string, cell: TemplateCell) => void;
}

function TemplateSheetTable({ sheet, cells, selectedField, onValueClick }: TemplateSheetTableProps) {
  const rows = sheet.rows ?? [];
  const columnCount = rows.reduce((max, row) => Math.max(max, row.length), 0);
  const { anchors, covered } = useMemo(() => buildMergeMap(sheet.merges), [sheet.merges]);

  if (rows.length === 0 || columnCount === 0) {
    return (
      <EmptyState title="Sheet không có dữ liệu" description={`Sheet “${sheet.name}” chưa có ô nào.`} />
    );
  }

  return (
    <div className="overflow-auto bg-canvas">
      <table
        className={`w-max border-collapse text-fine-print leading-[1.3] tabular-nums ${MONO}`}
        aria-label={`Mẫu ${sheet.name}`}
      >
        <tbody>
          {rows.map((row, rowIndex) => (
            <tr key={rowIndex}>
              {Array.from({ length: columnCount }, (_, col) => {
                if (covered.has(cellKey(rowIndex, col))) return null;
                const anchor = anchors.get(cellKey(rowIndex, col));
                const rowSpan = anchor ? Math.min(anchor.rowSpan, rows.length - rowIndex) : 1;
                const colSpan = anchor ? Math.min(anchor.colSpan, columnCount - col) : 1;
                const sizeClass = "min-w-6 max-w-[200px]";
                const ref = `${columnIndexToLabel(col)}${rowIndex + 1}`;
                const filled = cells[ref];
                const selected = filled != null && filled.field === selectedField;
                const baseClass = "border px-1 py-0.5 align-top break-words whitespace-pre-wrap";
                if (filled) {
                  const evidence = filled.evidence;
                  const hint = evidence
                    ? `${evidence.label_vi} · ${evidence.filename}${evidence.page ? ` · trang ${evidence.page}` : ""}${
                        evidence.cell_ref ? ` · ${evidence.cell_ref}` : ""
                      }`
                    : `${filled.field} · không lưu nguồn chứng cứ`;
                  return (
                    <td
                      key={col}
                      rowSpan={rowSpan > 1 ? rowSpan : undefined}
                      colSpan={colSpan > 1 ? colSpan : undefined}
                      className={`${baseClass} ${sizeClass} ${
                        selected
                          ? "border-action bg-action/20 font-bold text-ink ring-2 ring-action ring-inset"
                          : evidence
                            ? "border-[#c8dbf5] bg-[#eaf2fd] text-action"
                            : "border-dashed border-[#efdfba] bg-[#fff7e6] text-warning"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => onValueClick(ref, filled)}
                        title={hint}
                        aria-label={`${filled.value} — ${hint}`}
                        className="block w-full text-left underline decoration-dotted underline-offset-2 active:opacity-70"
                      >
                        {filled.value}
                      </button>
                    </td>
                  );
                }
                const value = cellLabel(row[col]);
                return (
                  <td
                    key={col}
                    rowSpan={rowSpan > 1 ? rowSpan : undefined}
                    colSpan={colSpan > 1 ? colSpan : undefined}
                    title={value || undefined}
                    className={`${baseClass} ${sizeClass} border-hairline ${value ? "text-ink" : "bg-pearl/40"}`}
                  >
                    {value}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function reviewTone(field: FieldRow | null): Tone {
  if (field === null) return "red";
  if (field.review_status === "CONFIRMED") return "green";
  if (field.review_status === "EDITED") return "green";
  if (field.review_status === "NEEDS_REVIEW" || (field.critical && !field.grounding_verified))
    return field.critical ? "red" : "amber";
  return "gray";
}

function reviewLabel(field: FieldRow | null): string {
  if (field === null) return "Cần xem lại";
  if (field.review_status === "CONFIRMED") return "Đã xác nhận";
  if (field.review_status === "EDITED") return "Đã chỉnh sửa";
  const tone = reviewTone(field);
  if (tone === "red" || tone === "amber") return "Cần xem lại";
  return field.grounding_verified ? "Đã khớp nguồn" : "Chưa xem";
}

type PrintedHsCode = NonNullable<DocumentExtraction["printed_hs_codes"]>[number];

interface ExtractionViewerProps {
  doc: DocumentExtraction | null;
  selectedFieldId?: number;
  maximized?: boolean;
  onToggleMaximize?: () => void;
  onRowClick: (row: ReviewFieldRow) => void;
  onSectionClick: (section: DocumentSection) => void;
  onPrintedHsClick: (code: PrintedHsCode) => void;
}

function ExtractionViewer({ doc, selectedFieldId, maximized = false, onToggleMaximize, onRowClick, onSectionClick, onPrintedHsClick }: ExtractionViewerProps) {
  const [search, setSearch] = useState("");
  const resultsRef = useRef<HTMLDivElement>(null);
  const matchesSearch = reviewSearch(search);
  const rows = useMemo(() => (doc ? rowsForDocument(doc) : []), [doc]);
  const sections = doc?.sections ?? [];
  const bySection = new Map(sections.map((section) => [section.id, { section, rows: [] as ReviewFieldRow[] }]));
  const unassigned: ReviewFieldRow[] = [];
  for (const row of rows) {
    const group = row.field?.section_id != null ? bySection.get(row.field.section_id) : undefined;
    (group?.rows ?? unassigned).push(row);
  }
  const groups: { section: DocumentSection | null; rows: ReviewFieldRow[] }[] = Array.from(bySection.values());
  if (unassigned.length) groups.push({ section: null, rows: unassigned });
  const matches: ReviewFieldRow[] = [];
  const printedHs = new Map<string, PrintedHsCode>();
  for (const code of doc?.printed_hs_codes ?? []) {
    const digits = code.value.replace(/\D/g, "");
    if (!printedHs.has(digits) && (!matchesSearch || matchesSearch("Mã HS ghi trên chứng từ HS CODE", code.value))) {
      printedHs.set(digits, code);
    }
  }
  const firstPrintedHs = printedHs.values().next().value;
  const visibleGroups = matchesSearch ? groups.flatMap(({ section, rows: sectionRows }) => {
    const result: ReviewFieldRow[] = [];
    const type = section?.doc_type ?? doc?.document.doc_type;
    let party: ReviewFieldRow | null = null;
    let partyVisible = false;
    for (const row of sectionRows) {
      if (row.partyRow !== "detail") {
        party = row.partyRow === "name" ? row : null;
        partyVisible = false;
      }
      if (!matchesSearch(row.label, reviewFieldTerms(row.field.field_key), row.value, row.field.normalized_value,
        row.unit, row.scope, row.heading, row.cellRef, row.page ? `Trang ${row.page}` : null,
        section?.title, doc?.document.filename, type ? documentTypeLabel(type) : null, reviewLabel(row.field),
        party !== row ? party?.label : null, party !== row ? party?.value : null)) continue;
      if (party && party !== row && !partyVisible) result.push(party);
      result.push(row);
      matches.push(row);
      partyVisible = Boolean(party);
    }
    return result.length ? [{ section, rows: result }] : [];
  }) : groups;
  const openCount = rows.filter((row) => ["red", "amber"].includes(reviewTone(row.field))).length;
  const failed = doc?.document.status === "FAILED";
  const processing = doc?.document.status === "PROCESSING";

  return (
    <section
      aria-label="Giá trị trích xuất"
      className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden rounded-lg border border-hairline bg-canvas"
    >
      <header className="flex shrink-0 items-center justify-between gap-2 border-b border-divider px-3 py-2">
        <div className="flex min-w-0 items-baseline gap-2">
          <h2 className="type-caption-strong shrink-0 text-ink">Giá trị trích xuất</h2>
          <p className="type-fine-print truncate text-ink-48" title={doc?.document.filename}>
            {doc?.document.filename ?? "Chưa chọn chứng từ"}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <p className="type-fine-print text-ink-48">{rows.length} trường · bấm để xem nguồn</p>
          {onToggleMaximize ? (
            <button
              type="button"
              onClick={onToggleMaximize}
              aria-pressed={maximized}
              title={maximized ? "Thu nhỏ khung dữ liệu" : "Mở rộng khung dữ liệu"}
              className="type-fine-print rounded-full border border-hairline px-2 py-0.5 text-ink-48 active:scale-95"
            >
              {maximized ? "Thu nhỏ" : "Mở rộng"}
            </button>
          ) : null}
        </div>
      </header>

      <div className="flex shrink-0 items-center gap-2 border-b border-divider px-3 py-1.5">
        {processing ? (
          <span className="type-fine-print text-ink-48">Đang trích xuất…</span>
        ) : doc ? (
          <LocalizedStatus tone={failed || openCount > 0 ? "red" : "green"}>
            {failed ? "Trích xuất thất bại" : openCount > 0 ? `${openCount} cần xem lại` : "Đã xử lý xong"}
          </LocalizedStatus>
        ) : null}
        <p className="type-fine-print min-w-0 flex-1 truncate text-right text-ink-48">
          {rows.length > 0 ? "Bấm một dòng để đánh dấu nguồn ở cột trái." : "Chứng từ này chưa có dữ liệu trích xuất."}
        </p>
      </div>

      {doc ? <ReviewSearch label="Tìm trong giá trị trích xuất" value={search} count={matchesSearch ? matches.length || printedHs.size : null}
        onChange={(value) => { setSearch(value); if (resultsRef.current) resultsRef.current.scrollTop = 0; }}
        onFirstResult={matchesSearch && firstPrintedHs ? () => onPrintedHsClick(firstPrintedHs) : matches.length ? () => {
          onRowClick(matches[0]);
          resultsRef.current?.querySelector(`#extracted-${matches[0].field.id}`)?.scrollIntoView?.({ block: "nearest" });
        } : undefined} /> : null}

      <div ref={resultsRef} className="min-h-0 flex-1 overflow-auto">
        {printedHs.size ? (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-divider bg-[#edf5fd] px-4 py-2.5">
            <h3 className="type-caption-strong text-ink">Mã HS ghi trên chứng từ</h3>
            {[...printedHs].map(([digits, code]) => (
              <button key={digits} type="button" onClick={() => onPrintedHsClick(code)}
                className="type-caption rounded-pill border border-[#b4d5f3] bg-canvas px-2.5 py-1 text-action hover:underline">
                {code.value} <span className="type-fine-print text-ink-48">· Trang {code.page}</span>
              </button>
            ))}
          </div>
        ) : null}
        {doc?.document.error && !processing ? (
          <div className="px-4 py-3">
            <Callout tone="critical">{doc.document.error}</Callout>
          </div>
        ) : null}
        {visibleGroups.length === 0 && !printedHs.size ? (
          <div className="px-4 py-4">
            <EmptyState
              title={matchesSearch && rows.length ? "Không tìm thấy giá trị phù hợp" : "Chưa có dữ liệu trích xuất"}
              description={matchesSearch && rows.length ? "Thử tên trường, số chứng từ hoặc giá trị khác trong chứng từ đang mở."
                : processing ? "Kết quả sẽ có sau khi xử lý xong." : "Chứng từ này chưa được trích xuất thành công."}
            />
          </div>
        ) : visibleGroups.length ? (
          <div className="px-4 pb-2">
            <Table
              minWidth={620}
              head={
                <tr>
                  <TableHeadCell>Trường</TableHeadCell>
                  <TableHeadCell>Giá trị</TableHeadCell>
                  <TableHeadCell>Vị trí</TableHeadCell>
                  <TableHeadCell>Trạng thái</TableHeadCell>
                </tr>
              }
            >
              {visibleGroups.map(({ section, rows: sectionRows }) => (
                <Fragment key={section?.id ?? "unassigned"}>
                  {section ? (
                    <tr className="border-y border-[#b4d5f3]">
                      <td colSpan={4} className="border-l-4 border-l-[#468bd1] bg-[#d8ecff] px-3 py-2.5 text-[#315371]">
                        <h3>
                          <button type="button" onClick={() => onSectionClick(section)}
                            className="type-caption-strong rounded-sm text-left text-[#123a60] hover:underline focus-visible:outline-2 focus-visible:outline-action">
                            {section.title ?? documentTypeLabel(section.doc_type)}
                          </button>
                        </h3>
                        <p className="type-fine-print">
                          {section.title ? <>{documentTypeLabel(section.doc_type)} · </> : null}
                          Trang {section.page_start}{section.page_end > section.page_start ? `–${section.page_end}` : ""}
                        </p>
                        {!sectionRows.length ? <p className="type-fine-print">Chưa có dữ liệu trích xuất.</p> : null}
                      </td>
                    </tr>
                  ) : sections.length ? (
                    <tr className="border-t border-divider bg-pearl">
                      <td colSpan={4} className="py-2.5"><h3 className="type-caption-strong">Chưa xác định chứng từ</h3></td>
                    </tr>
                  ) : null}
                  {sectionRows.map((row) => {
                    const active = row.field !== null && row.field.id === selectedFieldId;
                    const openRow = () => onRowClick(row);
                    return (
                      <Fragment key={row.key}>
                      {row.heading ? (
                        <tr className="border-t border-divider">
                          <td colSpan={4} className="py-2"><h4 className="type-caption-strong">{row.heading}</h4></td>
                        </tr>
                      ) : null}
                      <tr
                        key={row.key}
                        id={`extracted-${row.field.id}`}
                        tabIndex={0}
                        aria-label={`${row.label}: ${row.value || "chưa có giá trị"}`}
                        aria-current={active || undefined}
                        className={`cursor-pointer border-divider transition-colors hover:bg-pearl focus:outline-none focus-visible:bg-pearl ${
                          row.partyRow === "detail" ? "" : "border-t"
                        } ${
                          active ? "bg-[#eaf2fd]" : ""
                        }`}
                        onClick={openRow}
                        onKeyDown={(event) => {
                          if (event.key === "Enter" || event.key === " ") {
                            event.preventDefault();
                            openRow();
                          }
                        }}
                      >
                        <td className={`pr-4 align-top ${row.partyRow === "detail" ? "border-l-2 border-divider py-1.5 pl-4"
                          : row.partyRow === "name" ? "border-l-2 border-divider py-2.5 pl-2" : "py-2.5"}`}>
                          <span className="type-caption-strong text-ink">{row.label}</span>
                          <code className="type-fine-print mt-0.5 block text-ink-48">{row.field?.field_key}</code>
                          {row.scope ? <span className="type-fine-print block text-ink-48">{row.scope}</span> : null}
                        </td>
                        <td className={`type-body pr-4 align-top tabular-nums text-ink-80 ${row.partyRow === "detail" ? "py-1.5" : "py-2.5"}`}>
                          {row.value?.trim() ? row.value : <span className="text-warning">—</span>}
                          {row.unit ? <span className="type-caption ml-1 text-ink-48">{row.unit}</span> : null}
                          {row.field?.normalized_value && row.field.normalized_value !== row.value ? (
                            <span className="type-fine-print block text-ink-48">Chuẩn hóa · {row.field.normalized_value}</span>
                          ) : null}
                          {row.field?.confidence != null ? (
                            <span className="type-fine-print block text-ink-48">Độ tin cậy · {Math.round(row.field.confidence * 100)}%</span>
                          ) : null}
                        </td>
                        <td className={`type-caption pr-4 align-top whitespace-nowrap text-ink-48 ${row.partyRow === "detail" ? "py-1.5" : "py-2.5"}`}>
                          {row.cellRef ?? (row.page ? `Trang ${row.page}` : "—")}
                        </td>
                        <td className={`pr-0 align-top ${row.partyRow === "detail" ? "py-1.5" : "py-2.5"}`}>
                          <LocalizedStatus tone={reviewTone(row.field)}>{reviewLabel(row.field)}</LocalizedStatus>
                        </td>
                      </tr>
                      </Fragment>
                    );
                  })}
                </Fragment>
              ))}
            </Table>
          </div>
        ) : null}
      </div>
    </section>
  );
}

interface TemplateViewerProps {
  shipmentId: number;
  version: string;
  name: string;
  selectedField: string | null;
  maximized?: boolean;
  onToggleMaximize?: () => void;
  onValueClick: (cellRef: string, cell: TemplateCell, sheet: string) => void;
  onBack: () => void;
}

function TemplateViewer({
  shipmentId,
  version,
  name,
  selectedField,
  maximized = false,
  onToggleMaximize,
  onValueClick,
  onBack,
}: TemplateViewerProps) {
  const previewQuery = useQuery({
    queryKey: ["template-preview", shipmentId, version],
    queryFn: () => api.templatePreview(shipmentId, version),
    enabled: Number.isFinite(shipmentId) && shipmentId > 0,
  });
  const [pickedSheet, setPickedSheet] = useState<string | null>(null);
  const [fitWidth, setFitWidth] = useState(true);
  const [zoom, setZoom] = useState(1);
  const [fitScale, setFitScale] = useState(1);
  const fitContainerRef = useRef<HTMLDivElement | null>(null);


  const sheets = previewQuery.data?.sheets ?? [];
  const cellsBySheet = previewQuery.data?.cells ?? {};
  const current = sheets.find((s) => s.name === pickedSheet) ?? sheets[0] ?? null;
  const filledCount = Object.values(cellsBySheet).reduce((total, cells) => total + Object.keys(cells).length, 0);

  const currentSheetName = current?.name ?? null;

  useEffect(() => {
    if (!fitWidth) return;
    const wrapper = fitContainerRef.current;
    const panel = wrapper?.parentElement;
    const table = wrapper?.querySelector("table");
    if (!panel || !table) return;
    const measure = () => {
      const natural = table.scrollWidth || table.getBoundingClientRect().width;
      const available = panel.clientWidth - 2;
      if (natural > 0 && available > 0) {
        setFitScale(Math.min(1, Math.max(0.35, available / natural)));
      }
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(panel);
    return () => observer.disconnect();
  }, [fitWidth, currentSheetName, filledCount, previewQuery.dataUpdatedAt]);

  return (
    <section className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden rounded-lg border border-hairline bg-canvas">
      <header className="flex shrink-0 items-center justify-between gap-2 border-b border-divider px-3 py-2">
        <div className="flex min-w-0 items-baseline gap-2">
          <h2 className="type-caption-strong shrink-0 text-ink">Mẫu tờ khai cuối</h2>
          <p className="type-fine-print truncate text-ink-48" title={`${name} · ${version}`}>
            {version}
            {filledCount > 0 ? ` · ${filledCount} ô đã điền` : " · chưa điền"}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            onClick={onBack}
            className="type-fine-print rounded-full border border-hairline px-2 py-0.5 text-action active:scale-95"
          >
            ← Giá trị trích xuất
          </button>
          <div className="flex items-center gap-1" role="group" aria-label="Thu phóng mẫu">
            <button
              type="button"
              onClick={() => {
                setFitWidth((value) => {
                  if (value) setZoom(Math.round(fitScale * 10) / 10);
                  return !value;
                });
              }}
              aria-pressed={fitWidth}
              title={fitWidth ? "Tắt thu vừa khung (xem kích thước thật, cuộn ngang)" : "Thu vừa khung để so sánh"}
              className={`type-fine-print rounded-full border px-2 py-0.5 active:scale-95 ${
                fitWidth ? "border-action bg-canvas text-action" : "border-hairline text-ink-48"
              }`}
            >
              Vừa khung
            </button>
            <button
              type="button"
              onClick={() => {
                setFitWidth(false);
                setZoom((value) => Math.max(0.4, Math.round((value - 0.1) * 10) / 10));
              }}
              title="Thu nhỏ"
              className="type-fine-print h-6 w-6 rounded-full border border-hairline text-ink-48 active:scale-95"
            >
              −
            </button>
            <span className="type-fine-print w-9 text-center tabular-nums text-ink-48">
              {Math.round((fitWidth ? fitScale : zoom) * 100)}%
            </span>
            <button
              type="button"
              onClick={() => {
                setFitWidth(false);
                setZoom((value) => Math.min(1.5, Math.round((value + 0.1) * 10) / 10));
              }}
              title="Phóng to"
              className="type-fine-print h-6 w-6 rounded-full border border-hairline text-ink-48 active:scale-95"
            >
              +
            </button>
          </div>
          <a
            href={api.templateFileUrl(version)}
            target="_blank"
            rel="noreferrer"
            className="type-fine-print text-action underline-offset-2 active:opacity-70"
          >
            Mở tệp mẫu
          </a>
          {onToggleMaximize ? (
            <button
              type="button"
              onClick={onToggleMaximize}
              aria-pressed={maximized}
              title={maximized ? "Thu nhỏ khung mẫu" : "Mở rộng khung mẫu"}
              className="type-fine-print rounded-full border border-hairline px-2 py-0.5 text-ink-48 active:scale-95"
            >
              {maximized ? "Thu nhỏ" : "Mở rộng"}
            </button>
          ) : null}
        </div>
      </header>

      {previewQuery.isPending ? (
        <div className="flex flex-1 items-center justify-center">
          <Spinner />
        </div>
      ) : previewQuery.isError ? (
        <div className="px-4 py-4">
          <Callout tone="critical" title="Không tải được mẫu">
            {previewQuery.error.message}
          </Callout>
        </div>
      ) : sheets.length === 0 ? (
        <div className="px-4 py-4">
          <EmptyState title="Mẫu trống" description="Mẫu này không có sheet nào để hiển thị." />
        </div>
      ) : (
        <>
          <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-divider px-3 py-1.5">
            {sheets.length > 1 ? (
              <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Chọn sheet mẫu">
              {sheets.map((sheet) => {
                const active = sheet.name === current?.name;
                return (
                  <button
                    key={sheet.name}
                    type="button"
                    role="tab"
                    id={`template-tab-${sheet.name}`}
                    aria-selected={active}
                    aria-controls="template-tabpanel"
                    onClick={() => setPickedSheet(sheet.name)}
                    className={`type-caption inline-flex min-h-9 items-center rounded-full border px-4 py-1.5 transition-colors active:scale-95 ${
                      active ? "border-action bg-canvas text-action" : "border-hairline bg-canvas text-ink-48"
                    }`}
                  >
                    {sheet.name}
                  </button>
                );
              })}
              </div>
            ) : null}
            <p
              className={`type-fine-print min-w-0 flex-1 truncate text-right ${
                filledCount > 0 ? "text-action" : "text-warning"
              }`}
            >
              {filledCount > 0
                ? "Bấm giá trị màu xanh để xem chứng cứ ở cột trái."
                : "Chưa có dữ liệu trích xuất để điền vào mẫu."}
            </p>
          </div>

          <div
            id="template-tabpanel"
            role="tabpanel"
            aria-labelledby={current ? `template-tab-${current.name}` : undefined}
            className="min-h-0 flex-1 overflow-auto"
          >
            <div
              ref={fitContainerRef}
              style={
                fitWidth
                  ? { zoom: fitScale }
                  : { zoom }
              }
              className="origin-top-left"
            >
            {current ? (
              <TemplateSheetTable
                sheet={current}
                cells={cellsBySheet[current.name] ?? {}}
                selectedField={selectedField}
                onValueClick={(ref, cell) => onValueClick(ref, cell, current.name)}
              />
            ) : null}
            </div>
          </div>
        </>
      )}
    </section>
  );
}

/* -------------------------------------------------------------------------- */
/* Resizable split                                                            */
/* -------------------------------------------------------------------------- */

const MIN_SPLIT = 0.15;
const MAX_SPLIT = 0.85;
const DEFAULT_SPLIT = 0.5;
const KEYBOARD_STEP = 0.02;

function clampSplit(value: number): number {
  return Math.min(MAX_SPLIT, Math.max(MIN_SPLIT, value));
}

export default function ReviewPage() {
  const params = useParams<{ id: string }>();
  const navigate = useNavigate();
  const shipmentId = Number(params.id);
  const validId = Number.isFinite(shipmentId) && shipmentId > 0;

  const [showAttention, setShowAttention] = useState(false);
  const [activeDocId, setActiveDocId] = useState<number | null>(null);
  const [split, setSplit] = useState(DEFAULT_SPLIT);
  const [evidence, setEvidence] = useState<EvidenceTarget | null>(null);
  const [evidenceField, setEvidenceField] = useState<string | null>(null);
  const [evidenceNotice, setEvidenceNotice] = useState<string | null>(null);
  const [maximizedPanel, setMaximizedPanel] = useState<"source" | "right" | null>(null);
  const [rightPane, setRightPane] = useState<"extraction" | "template" | "consistency">("extraction");
  const splitRef = useRef<HTMLDivElement | null>(null);
  const draggingRef = useRef(false);

  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const query = window.matchMedia("(min-width: 1024px)");
    const reset = () => {
      if (!query.matches) setSplit(DEFAULT_SPLIT);
    };
    reset();
    query.addEventListener("change", reset);
    return () => query.removeEventListener("change", reset);
  }, []);

  const extractionsQuery = useQuery({
    queryKey: ["extractions", shipmentId],
    queryFn: () => api.getExtractions(shipmentId),
    enabled: validId,
  });
  const shipmentQuery = useQuery({
    queryKey: ["shipment", shipmentId],
    queryFn: () => api.getShipment(shipmentId),
    enabled: validId,
  });
  const templatesQuery = useQuery({
    queryKey: ["templates"],
    queryFn: () => api.listTemplates(),
  });

  const documents = useMemo<DocumentExtraction[]>(
    () => extractionsQuery.data?.documents ?? [],
    [extractionsQuery.data],
  );
  const consistencyQuery = useQuery({
    queryKey: ["consistency", shipmentId],
    queryFn: () => api.getConsistency(shipmentId),
    enabled: validId && documents.length > 0,
    staleTime: 30_000,
  });
  const activeDocChanged = activeDocId !== null && !documents.some((d) => d.document.id === activeDocId);
  if (activeDocChanged) setActiveDocId(null);
  const activeDoc = activeDocChanged
    ? documents[0] ?? null
    : documents.find((d) => d.document.id === activeDocId) ?? documents[0] ?? null;

  const allFields = useMemo<FieldRow[]>(
    () => documents.flatMap((d) => [...d.fields, ...d.line_items.flatMap((li) => li.fields)]),
    [documents],
  );

  const criticalAttention = useMemo(
    () =>
      allFields.filter(
        (f) =>
          Boolean(f.raw_value?.trim() || f.normalized_value?.trim()) &&
          ["red", "amber"].includes(reviewTone(f)),
      ).length,
    [allFields],
  );

  const templateVersion = useMemo(() => {
    const templates = templatesQuery.data ?? [];
    if (templates.some((t) => t.version === DEFAULT_TEMPLATE)) return DEFAULT_TEMPLATE;
    return templates[0]?.version ?? DEFAULT_TEMPLATE;
  }, [templatesQuery.data]);

  const templateName = useMemo(() => {
    const templates = templatesQuery.data ?? [];
    return templates.find((t) => t.version === templateVersion)?.name ?? templateVersion;
  }, [templatesQuery.data, templateVersion]);

  function handleTemplateValueClick(cellRef: string, cell: TemplateCell, sheet: string) {
    setEvidenceField(cell.field);
    const ev = cell.evidence;
    if (!ev) {
      setEvidence(null);
      setEvidenceNotice(`“${cell.value}” (${cell.field} · ${sheet}!${cellRef}) không lưu nguồn chứng cứ trong hồ sơ.`);
      return;
    }
    const targetDoc = documents.find((d) => d.document.id === ev.document_id);
    if (!targetDoc) {
      setEvidence(null);
      setEvidenceNotice(`Chứng cứ của “${cell.value}” nằm ở tệp không còn trong lô hàng.`);
      return;
    }
    setEvidenceNotice(null);
    setActiveDocId(ev.document_id);
    setEvidence({
      documentId: ev.document_id,
      page: ev.page,
      bbox: ev.bbox,
      cellRef: ev.cell_ref,
      label: ev.label_vi,
      searchText: cell.value == null ? null : String(cell.value),
      fieldKey: cell.field,
    });
  }

  function handleConsistencyValueClick(value: ConsistencyValue) {
    setEvidenceField(value.field_key);
    const source = documents.find((d) => d.document.id === value.document_id);
    if (!source) {
      setEvidence(null);
      setEvidenceNotice(`Giá trị “${value.value ?? ""}” nằm ở tệp không còn trong lô hàng.`);
      return;
    }
    const extracted = source.fields.find((field) => field.id === value.field_id)
      ?? source.line_items.flatMap((item) => item.fields).find((field) => field.id === value.field_id);
    setMaximizedPanel((current) => current === "right" ? null : current);
    setEvidenceNotice(value.page || value.cell_ref ? null : "Đã mở chứng từ nguồn. Chưa xác định được vị trí của giá trị này.");
    setActiveDocId(value.document_id);
    setEvidence({
      documentId: value.document_id,
      fieldId: value.field_id,
      page: value.page,
      bbox: extracted?.bbox ?? value.bbox,
      cellRef: extracted?.cell_ref ?? value.cell_ref,
      label: value.label ?? value.field_key,
      searchText: extracted?.raw_value ?? value.value,
      fieldKey: value.field_key,
    });
  }

  function handleConsistencySourceClick(source: ConsistencySource) {
    setMaximizedPanel((current) => current === "right" ? null : current);
    setActiveDocId(source.document_id);
    setEvidenceField(null);
    setEvidenceNotice(null);
    setEvidence({ documentId: source.document_id, page: source.page, bbox: null, cellRef: null,
      label: source.title ?? documentTypeLabel(source.doc_type) });
  }

  function handleExtractionRowClick(doc: DocumentExtraction, row: ReviewFieldRow) {
    setEvidenceField(row.field?.field_key ?? null);
    setActiveDocId(doc.document.id);
    if (!row.field) {
      setEvidence(null);
      setEvidenceNotice(null);
      return;
    }
    setEvidenceNotice(null);
    setEvidence({
      documentId: doc.document.id,
      fieldId: row.field.id,
      page: row.page,
      bbox: row.field.bbox,
      cellRef: row.cellRef,
      label: row.label,
      searchText: row.field.raw_value ?? row.field.normalized_value,
      fieldKey: row.field.field_key,
    });
  }

  function handleExtractionSectionClick(doc: DocumentExtraction, section: DocumentSection) {
    setEvidenceField(null);
    setEvidenceNotice(null);
    setEvidence({
      documentId: doc.document.id,
      page: section.page_start,
      bbox: null,
      cellRef: null,
      label: section.title ?? documentTypeLabel(section.doc_type),
    });
  }

  function updateSplitFromClientX(clientX: number) {
    const el = splitRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0) return;
    setSplit(clampSplit((clientX - rect.left) / rect.width));
  }

  function handleSplitterPointerDown(event: React.PointerEvent<HTMLDivElement>) {
    draggingRef.current = true;
    event.currentTarget.setPointerCapture?.(event.pointerId);
    event.preventDefault();
  }

  function handleSplitterPointerMove(event: React.PointerEvent<HTMLDivElement>) {
    if (!draggingRef.current) return;
    updateSplitFromClientX(event.clientX);
  }

  function handleSplitterPointerUp(event: React.PointerEvent<HTMLDivElement>) {
    draggingRef.current = false;
    if (event.currentTarget.hasPointerCapture?.(event.pointerId)) {
      event.currentTarget.releasePointerCapture?.(event.pointerId);
    }
  }

  function handleSplitterKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      setSplit((value) => clampSplit(value - KEYBOARD_STEP));
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      setSplit((value) => clampSplit(value + KEYBOARD_STEP));
    } else if (event.key === "Home") {
      event.preventDefault();
      setSplit(MIN_SPLIT);
    } else if (event.key === "End") {
      event.preventDefault();
      setSplit(MAX_SPLIT);
    }
  }

  if (!validId) {
    return (
      <Section tone="light">
        <Container width="wide">
          <Callout tone="critical" title="Mã lô hàng không hợp lệ">
            Đường dẫn không chứa mã lô hàng hợp lệ.
          </Callout>
        </Container>
      </Section>
    );
  }

  if (extractionsQuery.isPending) {
    return (
      <Section tone="light">
        <Container width="wide">
          <div className="flex items-center justify-center py-24">
            <Spinner />
          </div>
        </Container>
      </Section>
    );
  }

  if (extractionsQuery.isError) {
    return (
      <Section tone="light">
        <Container width="wide">
          <Callout tone="critical" title="Không tải được dữ liệu trích xuất">
            {extractionsQuery.error.message}
          </Callout>
        </Container>
      </Section>
    );
  }

  if (documents.length === 0) {
    return (
      <Section tone="light">
        <Container width="wide">
          <DossierAlerts shipmentId={shipmentId} documents={documents} />
          <EmptyState
            title="Chưa có chứng từ để xem lại"
            description="Hãy tải lên và xử lý chứng từ trước khi xem lại dữ liệu."
            action={
              <Button variant="primary" onClick={() => navigate(`/shipments/${shipmentId}/upload`)}>
                Tải lên chứng từ
              </Button>
            }
          />
        </Container>
      </Section>
    );
  }

  const shipment = shipmentQuery.data;
  const splitPercent = `${(split * 100).toFixed(2)}%`;

  return (
    <Section tone="light" className="pt-4 pb-6 sm:pt-4 sm:pb-6 lg:h-[calc(100dvh-44px)] lg:pb-4">
      <Container width="wide" className="lg:h-full">
        <div className="flex flex-col gap-2 lg:h-full lg:min-h-0">
          <header className="sticky top-11 z-20 -mx-4 shrink-0 border-b border-hairline bg-parchment/80 px-4 backdrop-blur-xl sm:-mx-6 sm:px-6 lg:top-0">
            <div className="flex flex-col gap-1 py-2 lg:flex-row lg:flex-wrap lg:items-center lg:justify-between lg:gap-x-6">
              <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
                <h1 className="type-tagline text-ink">{shipment?.code ?? `#${shipmentId}`}</h1>
                {shipment ? <StatusBadge status={shipment.status} /> : null}
                {shipment?.customer_name ? (
                  <p className="type-caption w-full truncate text-ink-48">{shipment.customer_name}</p>
                ) : null}
              </div>
              <div className="flex min-w-0 flex-wrap items-center gap-3 lg:flex-1 lg:justify-end">
                <div
                  role="group"
                  aria-label="Chọn nội dung khung phải"
                  className="flex shrink-0 items-center gap-1 rounded-pill border border-hairline bg-canvas p-0.5"
                >
                  {(
                    [
                      { key: "extraction", label: "Giá trị trích xuất" },
                      { key: "template", label: "Mẫu tờ khai cuối" },
                      { key: "consistency", label: "Kiểm tra chéo" },
                    ] as const
                  ).map((pane) => (
                    <button
                      key={pane.key}
                      type="button"
                      aria-pressed={rightPane === pane.key}
                      aria-controls="right-pane"
                      onClick={() => {
                        setRightPane(pane.key);
                        setShowAttention(false);
                      }}
                      className={`type-caption min-h-8 rounded-pill px-3 transition-colors active:scale-95 ${
                        rightPane === pane.key ? "bg-action text-canvas" : "text-ink-48"
                      }`}
                    >
                      {pane.label}
                    </button>
                  ))}
                </div>
                {criticalAttention > 0 ? (
                  <button type="button" aria-pressed={showAttention} onClick={() => { setRightPane("extraction"); setShowAttention((v) => !v); }}
                    className="shrink-0 rounded-full focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600">
                    <LocalizedStatus tone="red">{criticalAttention} cần xem lại</LocalizedStatus>
                  </button>
                ) : (
                  <LocalizedStatus tone="green" className="shrink-0">
                    Đã xử lý xong
                  </LocalizedStatus>
                )}
                <Button
                  variant="primary"
                  className="min-h-9 w-full px-4 sm:w-auto"
                  onClick={() => navigate(`/shipments/${shipmentId}/verify`)}
                >
                  Kiểm tra &amp; xuất file
                </Button>
              </div>
            </div>
          </header>

          <DossierAlerts shipmentId={shipmentId} documents={documents}
            duplicates={shipment?.document_duplicates} report={consistencyQuery.data}
            checkUnavailable={consistencyQuery.isError}
            onReview={() => { setRightPane("consistency"); setShowAttention(false); }} />

          <div
            ref={splitRef}
            className="flex min-h-0 flex-col items-stretch gap-4 lg:min-h-0 lg:flex-1 lg:flex-row lg:gap-0"
            style={{ ["--split-width" as string]: splitPercent }}
          >
            <aside
              id="source-documents"
              aria-label="Chứng từ nguồn"
              className={`flex w-full min-w-0 flex-col overflow-hidden rounded-lg border border-hairline bg-canvas lg:h-full lg:shrink-0 ${
                maximizedPanel === "source"
                  ? "h-[75vh] lg:w-[calc(100%-0.75rem)]"
                  : maximizedPanel === "right"
                    ? "h-[60vh] lg:hidden"
                    : "h-[60vh] lg:w-[var(--split-width)]"
              }`}
            >
              <div className="flex shrink-0 items-center justify-between gap-2 border-b border-divider px-3 py-1.5">
                <div className="flex min-w-0 items-baseline gap-2">
                  <h2 className="type-caption-strong shrink-0 text-ink">Chứng từ nguồn</h2>
                  <p className="type-fine-print truncate text-ink-48">
                    {activeDoc ? activeDoc.document.filename : "Chưa chọn chứng từ"}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setMaximizedPanel((current) => (current === "source" ? null : "source"))}
                  aria-pressed={maximizedPanel === "source"}
                  title={maximizedPanel === "source" ? "Thu nhỏ khung chứng từ" : "Mở rộng khung chứng từ"}
                  className="type-fine-print shrink-0 rounded-full border border-hairline px-2 py-0.5 text-ink-48 active:scale-95"
                >
                  {maximizedPanel === "source" ? "Thu nhỏ" : "Mở rộng"}
                </button>
              </div>
              <div
                role="group"
                aria-label="Chọn chứng từ"
                className="scrollbar-none relative z-10 flex shrink-0 items-stretch gap-1.5 overflow-x-auto border-b border-divider bg-canvas px-3 py-1.5"
              >
                {documents.map((doc) => {
                  const active = doc.document.id === activeDoc?.document.id;
                  return (
                    <div
                      key={doc.document.id}
                      className="flex min-w-0 flex-none flex-col items-start"
                      aria-current={active ? "true" : undefined}
                    >
                      <Chip
                        active={active}
                        className="!inline-flex max-w-[220px] justify-start"
                        title={doc.document.filename}
                        onClick={() => setActiveDocId(doc.document.id)}
                      >
                        <span className="block truncate">{doc.document.filename}</span>
                      </Chip>
                    </div>
                  );
                })}
              </div>

              <div className="min-h-0 flex-1 overflow-auto bg-parchment p-3">
                {evidenceNotice ? (
                  <p
                    role="status"
                    className="type-fine-print mb-2 truncate rounded-sm border border-[#efdfba] bg-[#fff7e6] px-2 py-1 text-warning"
                    title={evidenceNotice}
                  >
                    Không có chứng cứ để đánh dấu · {evidenceNotice}
                  </p>
                ) : evidence ? (
                  <p className="type-fine-print mb-2 truncate rounded-sm border border-[#c8dbf5] bg-[#eaf2fd] px-2 py-1 text-action">
                    Đang đánh dấu: {evidence.label}
                    {evidence.cellRef ? ` · ${evidence.cellRef}` : evidence.page ? ` · trang ${evidence.page}` : null}
                  </p>
                ) : null}
                {activeDoc ? (
                  <div className="border border-hairline bg-canvas">
                    <DocumentSource doc={activeDoc.document} evidence={evidence} />
                  </div>
                ) : null}
              </div>
            </aside>

            <div
              role="separator"
              aria-orientation="vertical"
              aria-label="Điều chỉnh độ rộng khung"
              aria-controls="source-documents"
              aria-valuemin={Math.round(MIN_SPLIT * 100)}
              aria-valuemax={Math.round(MAX_SPLIT * 100)}
              aria-valuenow={Math.round(split * 100)}
              tabIndex={0}
              onPointerDown={handleSplitterPointerDown}
              onPointerMove={handleSplitterPointerMove}
              onPointerUp={handleSplitterPointerUp}
              onPointerCancel={handleSplitterPointerUp}
              onKeyDown={handleSplitterKeyDown}
              className={`group relative shrink-0 cursor-col-resize touch-none items-center justify-center focus:outline-none focus-visible:ring-2 focus-visible:ring-action ${
                maximizedPanel ? "hidden" : "hidden w-3 lg:flex"
              }`}
            >
              <span
                aria-hidden="true"
                className="absolute inset-y-0 left-1/2 w-px -translate-x-1/2 bg-hairline transition-colors group-hover:bg-action group-focus-visible:bg-action group-active:bg-action"
              />
              <span
                aria-hidden="true"
                className="relative h-12 w-1 rounded-full bg-ink-48/50 transition-colors group-hover:bg-action group-focus-visible:bg-action group-active:bg-action"
              />
            </div>

            <div
              id="right-pane"
              className={`min-w-0 flex-1 lg:pl-0 ${
                maximizedPanel === "source" ? "hidden" : ""
              }`}
            >
              <div className={maximizedPanel === "right" ? "h-[75vh] min-h-0 lg:h-full" : "h-[70vh] min-h-0 lg:h-full"}>
                {showAttention && rightPane === "extraction" ? (
                  <section aria-label="Các trường cần xem lại" className="h-full overflow-auto rounded-lg border border-hairline bg-canvas p-4">
                    <div className="mb-4 flex items-center justify-between">
                      <h2 className="type-caption-strong">Các trường cần xem lại</h2>
                      <button type="button" className="text-action" onClick={() => setShowAttention(false)}>Đóng</button>
                    </div>
                    {documents.flatMap((doc) => rowsForDocument(doc).filter((row) => ["red", "amber"].includes(reviewTone(row.field))).map((row) => (
                      <button type="button" key={`${doc.document.id}-${row.field.id}`}
                        className="block w-full border-b border-divider px-2 py-3 text-left hover:bg-parchment"
                        onClick={() => { setShowAttention(false); handleExtractionRowClick(doc, row); }}>
                        <span className="block type-caption-strong">{row.label} · {row.value || "Chưa có giá trị"}</span>
                        <span className="type-fine-print text-ink-48">{doc.document.filename}{row.page ? ` · Trang ${row.page}` : ""}</span>
                      </button>
                    )))}
                  </section>
                ) : rightPane === "consistency" ? (
                  <ConsistencyPanel shipmentId={shipmentId}
                    bundle={activeDoc?.sections && activeDoc.sections.length > 1 ? {
                      id: activeDoc.document.id, filename: activeDoc.document.filename, confirmed: Boolean(activeDoc.document.same_lot_confirmed),
                    } : undefined}
                    onValueClick={handleConsistencyValueClick} onSourceClick={handleConsistencySourceClick}
                    maximized={maximizedPanel === "right"}
                    onToggleMaximize={() => setMaximizedPanel((current) => current === "right" ? null : "right")} />
                ) : rightPane === "template" ? (
                  <TemplateViewer
                    shipmentId={shipmentId}
                    version={templateVersion}
                    name={templateName}
                    selectedField={evidenceField}
                    maximized={maximizedPanel === "right"}
                    onToggleMaximize={() =>
                      setMaximizedPanel((current) => (current === "right" ? null : "right"))
                    }
                    onValueClick={handleTemplateValueClick}
                    onBack={() => setRightPane("extraction")}
                  />
                ) : (
                  <ExtractionViewer
                    doc={activeDoc}
                    selectedFieldId={evidence?.fieldId}
                    maximized={maximizedPanel === "right"}
                    onToggleMaximize={() =>
                      setMaximizedPanel((current) => (current === "right" ? null : "right"))
                    }
                    onRowClick={(row) => activeDoc && handleExtractionRowClick(activeDoc, row)}
                    onSectionClick={(section) => activeDoc && handleExtractionSectionClick(activeDoc, section)}
                    onPrintedHsClick={(code) => {
                      if (!activeDoc) return;
                      setEvidenceField(null);
                      setEvidenceNotice(null);
                      setMaximizedPanel((current) => current === "right" ? null : current);
                      setEvidence({ documentId: activeDoc.document.id, page: code.page, bbox: code.bbox, cellRef: null,
                        label: `Mã HS ${code.value}` });
                    }}
                  />
                )}
              </div>
            </div>
          </div>
        </div>
      </Container>
    </Section>
  );
}
