import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { api } from "../api/client";
import { documentTypeLabel } from "../api/documentTypes";
import type { ConsistencyFinding, ConsistencyReport, ConsistencySource, ConsistencyStatus, ConsistencyValue } from "../api/types";
import CustomsReadinessPanel from "./CustomsReadinessPanel";
import ReviewSearch, { reviewFieldTerms, reviewSearch } from "./ReviewSearch";
import { Button, Callout, EmptyState, LocalizedStatus, Spinner, Table, TableHeadCell } from "./ui";

const statusLabels = { MATCH: "Khớp", MISMATCH: "Chênh lệch cần xác minh", MISSING: "Thiếu dữ liệu",
  VERIFY: "Chênh lệch cần xác minh", NOT_APPLICABLE: "Không áp dụng" } as const;
const statusTones = { MATCH: "green", MISMATCH: "amber", MISSING: "red", VERIFY: "amber", NOT_APPLICABLE: "gray" } as const;
const riskLabels = { ERROR: "Nghiêm trọng", WARNING: "Cảnh báo", INFO: "Tham khảo" } as const;
const scopeLabels = { INTERNAL: "Nội bộ chứng từ", WITHIN_FILE: "Trong cùng file", ACROSS_FILES: "Giữa các file" } as const;
const pairOrder = [
  ["SALES_CONTRACT_PO", "COMMERCIAL_INVOICE"],
  ["COMMERCIAL_INVOICE", "PACKING_LIST"],
  ["PACKING_LIST", "TRANSPORT_DOCUMENT"],
  ["TRANSPORT_DOCUMENT", "ARRIVAL_NOTICE"],
];

function findingStatus(finding: ConsistencyFinding): ConsistencyStatus {
  return finding.status ?? (finding.severity === "ERROR" ? "MISMATCH" : "VERIFY");
}

function priority(finding: ConsistencyFinding) {
  if (finding.dismissed) return 6;
  if (finding.severity === "ERROR") return 0;
  if (finding.severity === "WARNING") return 1;
  return { MISMATCH: 2, MISSING: 2, VERIFY: 3, MATCH: 4, NOT_APPLICABLE: 5 }[findingStatus(finding)];
}

function sourceName(source: ConsistencySource) {
  const pages = source.page
    ? ` · tr.${source.page}${source.page_end && source.page_end > source.page ? `–${source.page_end}` : ""}`
    : "";
  return `${source.title ?? documentTypeLabel(source.doc_type)} · ${source.filename}${pages}`;
}

interface ComparisonGroup {
  key: string;
  sources: ConsistencySource[];
  findings: ConsistencyFinding[];
}

function valueSourceId(value: ConsistencyValue) {
  return value.source_id ?? `${value.document_id}:0`;
}

function groupingSources(finding: ConsistencyFinding): ConsistencySource[] {
  if (finding.sources?.length) return finding.sources;
  return finding.values.map((value) => ({
    id: valueSourceId(value), document_id: value.document_id, section_id: null, page: value.page,
    filename: value.filename, doc_type: value.doc_type ?? "OTHER", status: "EXTRACTED",
  }));
}

function comparisonGroups(findings: ConsistencyFinding[]): ComparisonGroup[] {
  const groups = new Map<string, ComparisonGroup>();
  for (const finding of findings) {
    const sources = [...new Map(groupingSources(finding).map((source) => [source.id, source])).values()]
      .sort((a, b) => a.document_id - b.document_id || (a.page ?? 0) - (b.page ?? 0) || a.id.localeCompare(b.id));
    const key = JSON.stringify(sources.map((source) => source.id));
    const order = pairOrder.find((pair) => sources.length === 2 && pair.every((type) => sources.some((source) => source.doc_type === type)));
    if (order) sources.sort((a, b) => order.indexOf(a.doc_type) - order.indexOf(b.doc_type));
    const group = groups.get(key) ?? { key, sources, findings: [] };
    group.findings.push(finding);
    groups.set(key, group);
  }
  for (const group of groups.values()) group.findings.sort((a, b) => priority(a) - priority(b));
  return [...groups.values()].sort((left, right) =>
    Number(right.sources.length === 2) - Number(left.sources.length === 2) || priority(left.findings[0]) - priority(right.findings[0]));
}

export default function ConsistencyPanel({
  shipmentId,
  bundle,
  onValueClick,
  onSourceClick,
  onToggleMaximize,
  maximized = false,
}: {
  shipmentId: number;
  bundle?: { id: number; filename: string; confirmed: boolean };
  onValueClick: (value: ConsistencyValue) => void;
  onSourceClick?: (source: ConsistencySource) => void;
  onToggleMaximize?: () => void;
  maximized?: boolean;
}) {
  const [status, setStatus] = useState<ConsistencyStatus | "ALL">("ALL");
  const [view, setView] = useState<"comparison" | "readiness">("comparison");
  const [groupId, setGroupId] = useState("");
  const [search, setSearch] = useState("");
  const resultsRef = useRef<HTMLDivElement>(null);
  const queryClient = useQueryClient();
  const queryKey = ["consistency", shipmentId];
  const query = useQuery({ queryKey, queryFn: () => api.getConsistency(shipmentId), staleTime: 30_000 });

  const store = (report: ConsistencyReport) => queryClient.setQueryData(queryKey, report);
  const runMutation = useMutation({
    mutationFn: () => api.runConsistency(shipmentId),
    onSuccess: (result) => {
      store(result);
      setView("comparison");
      setStatus("ALL");
      setGroupId("");
    },
  });
  const bundleMutation = useMutation({
    mutationFn: (selection: NonNullable<typeof bundle>) => api.setBundleScope(shipmentId, selection.id, !selection.confirmed),
    onSuccess: (report) => {
      store(report);
      void queryClient.invalidateQueries({ queryKey: ["extractions", shipmentId] });
    },
  });
  const dismissMutation = useMutation({
    mutationFn: (findingId: number) => api.dismissFinding(findingId, undefined),
    onSuccess: store,
  });

  const report = query.data;
  const counts = report?.counts ?? { error: 0, warning: 0 };
  const groups = report?.groups ?? [];
  const activeGroup = groups.find((group) => group.id === groupId);
  const groupFindings = (report?.findings ?? []).filter((finding) => !activeGroup || finding.group_id === activeGroup.id);
  const matchesSearch = reviewSearch(search);
  const searchedFindings = matchesSearch ? groupFindings.filter((finding) => matchesSearch(
    finding.title, finding.subject, reviewFieldTerms(finding.field_key ?? finding.category), finding.explanation,
    finding.recommendation, finding.calculated_value, statusLabels[findingStatus(finding)], riskLabels[finding.severity],
    ...Object.values(finding.comparison_values ?? {}),
    ...(finding.sources ?? []).flatMap((source) => [sourceName(source), documentTypeLabel(source.doc_type)]),
    ...finding.values.flatMap((value) => [value.label, value.value, value.raw_value, value.normalized_value, value.filename,
      reviewFieldTerms(value.field_key), value.cell_ref, value.page ? `Trang ${value.page}` : null]),
  )) : groupFindings;
  const findings = searchedFindings.filter((finding) => {
    const value = findingStatus(finding);
    return status === "ALL" || (status === "VERIFY" ? value === "MISMATCH" || value === "VERIFY" : value === status);
  });
  const comparisons = comparisonGroups(findings);
  const firstMatch = matchesSearch ? comparisons[0]?.findings[0] : undefined;
  const crossCheckCount = report?.findings.filter((finding) => new Set(groupingSources(finding).map((source) => source.id)).size > 1).length ?? 0;

  return (
    <section
      aria-label="Kiểm tra chéo"
      className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden rounded-lg border border-hairline bg-canvas"
    >
      <header className="flex shrink-0 items-center justify-between gap-2 border-b border-divider px-3 py-2">
        <div className="flex min-w-0 items-baseline gap-2">
          <h2 className="type-caption-strong shrink-0 text-ink">Kiểm tra chéo</h2>
          <p className="type-fine-print truncate text-ink-48">
            {report?.run?.status === "DONE" && !report.stale ? <span>{crossCheckCount} mục đối chiếu · </span> : null}
            <span>{counts.error} lỗi · {counts.warning} cảnh báo</span>
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {onToggleMaximize ? <Button variant="secondary" size="sm" onClick={onToggleMaximize}>
            {maximized ? "Thu gọn" : "Mở rộng bảng"}
          </Button> : null}
          <Button variant="secondary" size="sm" onClick={() => runMutation.mutate()} disabled={runMutation.isPending}>
            {runMutation.isPending ? "Đang kiểm tra…" : "Kiểm tra lại"}
          </Button>
        </div>
      </header>

      {report?.readiness ? (
        <nav aria-label="Nội dung kiểm tra" className="flex shrink-0 flex-wrap gap-1.5 border-b border-divider px-3 py-2">
          <button type="button" aria-pressed={view === "comparison"} onClick={() => setView("comparison")}
            className="type-caption rounded-pill border border-hairline px-3 py-1 aria-pressed:border-action aria-pressed:bg-[#e8f2fc]">
            Đối chiếu trọng yếu
          </button>
          <button type="button" aria-pressed={view === "readiness"} onClick={() => setView("readiness")}
            className="type-caption rounded-pill border border-hairline px-3 py-1 aria-pressed:border-action aria-pressed:bg-[#e8f2fc]">
            Sẵn sàng khai báo
          </button>
        </nav>
      ) : null}

      {view === "comparison" && report?.run?.status === "DONE" && !report.stale ? (
        <ReviewSearch label="Tìm trong kết quả đối chiếu" value={search} count={matchesSearch ? findings.length : null}
          onChange={(value) => { setSearch(value); if (resultsRef.current) resultsRef.current.scrollTop = 0; }}
          onFirstResult={firstMatch ? () => {
            const row = resultsRef.current?.querySelector(`#consistency-finding-${firstMatch.id}`);
            const group = row?.closest("details");
            if (group) group.open = true;
            row?.scrollIntoView?.({ block: "nearest" });
          } : undefined} />
      ) : null}

      <div key={view} ref={resultsRef} className="min-h-0 flex-1 space-y-3 overflow-auto px-3 py-3">
        {bundle ? (
          <label className="type-caption flex items-start gap-2">
            <input type="checkbox" className="mt-1" checked={bundle.confirmed}
              disabled={bundleMutation.isPending} onChange={() => bundleMutation.mutate(bundle)} />
            <span>Các chứng từ trong {bundle.filename} cùng một lô</span>
          </label>
        ) : null}
        {bundleMutation.error ? <Callout tone="critical">{bundleMutation.error.message}</Callout> : null}
        {query.isPending ? <Spinner /> : null}
        {query.isError ? (
          <Callout tone="critical" title="Không tải được kết quả kiểm tra chéo">{query.error.message}</Callout>
        ) : null}
        {runMutation.isError ? (
          <Callout tone="critical" title="Không chạy được kiểm tra chéo">{runMutation.error.message}</Callout>
        ) : null}
        {report?.stale && report.run?.status !== "FAILED" ? (
          <Callout tone="info" title="Chứng từ đã thay đổi sau lần kiểm tra gần nhất">
            Bấm “Kiểm tra lại” để đối chiếu với dữ liệu và quy tắc hiện tại.
          </Callout>
        ) : null}
        {report?.run?.status === "FAILED" ? (
          <Callout tone="warning" title="Lần kiểm tra gần nhất thất bại">
            {report.run.error ?? "Không rõ lỗi."}
          </Callout>
        ) : null}
        {view === "readiness" && report?.readiness ? <CustomsReadinessPanel
          readiness={report.readiness}
          shipmentId={shipmentId}
          onValueClick={onValueClick}
          onUpdated={store}
          onFindingClick={(id) => {
            setGroupId("");
            setStatus("ALL");
            setSearch("");
            setView("comparison");
            requestAnimationFrame(() => document.getElementById(`consistency-finding-${id}`)?.scrollIntoView?.({ block: "center" }));
          }}
        /> : null}
        {view === "comparison" ? <div className="space-y-3">
        {report?.status_counts && report.run && !report.stale ? (
          <div className="space-y-2 border-b border-divider pb-2">
            <div role="group" aria-label="Lọc theo kết quả" className="flex flex-wrap gap-1.5">
              {(["ALL", "MATCH", "VERIFY", "MISSING", "NOT_APPLICABLE"] as const).map((key) => (
                <button key={key} type="button" aria-pressed={status === key} onClick={() => setStatus(key)}
                  className="type-fine-print rounded-pill border border-hairline px-2 py-1 aria-pressed:bg-pearl">
                  {key === "ALL" ? `Tất cả · ${searchedFindings.length}` : `${statusLabels[key]} · ${searchedFindings.filter((finding) => {
                    const outcome = findingStatus(finding);
                    return outcome === key || (key === "VERIFY" && outcome === "MISMATCH");
                  }).length}`}
                </button>
              ))}
            </div>
            {groups.length > 0 ? (
              <details className="type-caption">
                <summary className="cursor-pointer">Nhóm chứng từ · {groups.length}</summary>
                <label className="mt-2 flex items-center gap-2">
                  <span>Hiển thị</span>
                  <select value={activeGroup?.id ?? ""} onChange={(event) => setGroupId(event.target.value)}
                    className="min-w-0 rounded-md border border-hairline bg-canvas px-1.5 py-1">
                    <option value="">Tất cả nhóm</option>
                    {groups.map((group, index) => (
                      <option key={group.id} value={group.id}>
                        Nhóm {index + 1} · {group.status === "LINKED" ? `${group.documents.length} chứng từ` : "Chưa có liên kết"}
                      </option>
                    ))}
                  </select>
                </label>
                <ul className="mt-2 space-y-1 text-ink-80">
                  {(activeGroup ? [activeGroup] : groups).map((group) => (
                    <li key={group.id}>
                      <strong>Nhóm {groups.indexOf(group) + 1}</strong>{" "}
                      <ul className="ml-3">
                        {group.documents.map((doc) => <li key={doc.id}>{sourceName(doc)}</li>)}
                      </ul>
                      {group.links.length > 0 ? (
                        <p className="type-fine-print text-ink-48">{[...new Set(group.links.flatMap((link) => link.signals))].join(" · ")}</p>
                      ) : null}
                    </li>
                  ))}
                </ul>
              </details>
            ) : null}
            {report.matrix?.length ? (
              <details className="type-caption">
                <summary className="cursor-pointer">Ma trận đối chiếu</summary>
                <dl className="mt-2 max-h-64 divide-y divide-divider overflow-auto">
                  {report.matrix.map((rule) => (
                    <div key={`${rule.field_key}:${rule.document_types.join(",")}`} className="py-1.5">
                      <dt className="font-semibold">{rule.label}</dt>
                      <dd className="type-fine-print">{rule.document_types.map(documentTypeLabel).join(" · ") || "Trong cùng chứng từ"}</dd>
                      <dd>{rule.basis}</dd>
                    </div>
                  ))}
                </dl>
              </details>
            ) : null}
          </div>
        ) : null}
        {report && findings.length === 0 && report.run?.status !== "FAILED" && !report.stale ? (
          <EmptyState
            title={!report.run ? "Chưa chạy kiểm tra chéo" : matchesSearch ? "Không tìm thấy kết quả đối chiếu" : groupFindings.length ? "Không có kết quả theo bộ lọc"
              : "Chưa có dữ liệu đủ điều kiện đối chiếu"}
            description={!report.run ? "Bấm “Kiểm tra lại” để đối chiếu các chứng từ."
              : matchesSearch ? "Thử từ khóa khác hoặc đổi bộ lọc trạng thái và nhóm chứng từ."
              : groupFindings.length ? "Chọn “Tất cả” để xem toàn bộ kết quả."
              : "Kiểm tra dữ liệu đã trích xuất và mối liên hệ giữa các chứng từ trong hồ sơ."}
          />
        ) : null}
        {comparisons.map((comparison) => {
          const common = {
            onValueClick,
            onDismiss: (id: number) => dismissMutation.mutate(id),
            dismissingId: dismissMutation.isPending ? dismissMutation.variables : undefined,
          };
          if (comparison.sources.length === 2) {
            return <PairComparison key={`${comparison.key}:${Boolean(matchesSearch)}`} comparison={comparison} onSourceClick={onSourceClick} {...common} />;
          }
          return (
            <section key={comparison.key} className="space-y-2">
              <h3 className="type-caption-strong text-ink">
                {comparison.sources.length === 1 ? `Kiểm tra nội bộ · ${sourceName(comparison.sources[0])}`
                  : comparison.sources.length ? "Đối chiếu nhiều chứng từ" : "Kết quả kiểm tra"}
              </h3>
              {comparison.findings.map((finding) => (
                <FindingCard key={finding.id} finding={finding} onValueClick={onValueClick}
                  onDismiss={() => common.onDismiss(finding.id)} dismissing={common.dismissingId === finding.id} />
              ))}
            </section>
          );
        })}
        </div> : null}
      </div>
    </section>
  );
}

function PairComparison({ comparison, onValueClick, onSourceClick, onDismiss, dismissingId }: {
  comparison: ComparisonGroup;
  onValueClick: (value: ConsistencyValue) => void;
  onSourceClick?: (source: ConsistencySource) => void;
  onDismiss: (id: number) => void;
  dismissingId?: number;
}) {
  const {sources, findings} = comparison;
  const summary = sources.map((source) => source.title ?? documentTypeLabel(source.doc_type)).join(" ↔ ");
  const tableId = `doi-chieu-${sources.map((source) => source.id.replace(":", "-")).join("-")}`;
  const attention = findings.filter((finding) => !finding.dismissed && priority(finding) < 4).length;
  return (
    <details open className="overflow-hidden rounded-lg border border-[#cadcf0]">
      <summary id={tableId} className="type-caption-strong cursor-pointer bg-[#e8f2fc] px-3 py-2.5 text-[#123a60]">
        {summary} <span className="type-fine-print ml-1 font-normal text-ink-80">· {findings.length} kết quả</span>
        {attention > 0 ? <span className="type-fine-print ml-2 font-normal text-warning">{attention} cần xem</span> : null}
      </summary>
      <div aria-labelledby={tableId} role="region" className="px-3 pt-3">
        <Table minWidth={880} head={(
          <tr>
            <TableHeadCell>STT</TableHeadCell>
            <TableHeadCell>Nội dung đối chiếu</TableHeadCell>
            {sources.map((source, index) => (
              <TableHeadCell key={source.id}>
                <strong className="block">Giá trị <span>chứng từ {index === 0 ? "A" : "B"}</span></strong>
                {onSourceClick ? <button type="button" onClick={() => onSourceClick(source)}
                  className="block max-w-52 break-words pr-2 text-left text-action underline">{sourceName(source)}</button>
                  : <span className="block max-w-52 break-words pr-2">{sourceName(source)}</span>}
              </TableHeadCell>
            ))}
            <TableHeadCell>Kết quả</TableHeadCell>
            <TableHeadCell>Mức độ ảnh hưởng</TableHeadCell>
            <TableHeadCell>Phân tích sai lệch</TableHeadCell>
            <TableHeadCell>Đề xuất xử lý</TableHeadCell>
          </tr>
        )}>
          {findings.map((finding, index) => {
            const status = findingStatus(finding);
            return (
              <tr key={finding.id} id={`consistency-finding-${finding.id}`} className={`border-t border-divider align-top ${finding.dismissed ? "opacity-60" : ""}`}>
                <td className="type-fine-print py-2.5 pr-2 text-ink-48">{index + 1}</td>
                <th scope="row" className="type-caption-strong w-[15%] py-2.5 pr-3 text-left text-ink">
                  {finding.title}
                  {finding.subject ? <span className="type-fine-print mt-1 block font-medium text-[#123a60]">{finding.subject}</span> : null}
                  {finding.scope ? <span className="type-fine-print mt-1 block font-normal text-ink-48">{scopeLabels[finding.scope]}</span> : null}
                </th>
                {sources.map((source) => (
                  <td className="w-[15%] py-2.5 pr-3" key={source.id}>
                    <PairValue finding={finding} source={source} onValueClick={onValueClick} />
                  </td>
                ))}
                <td className="py-2.5 pr-3">
                  <LocalizedStatus tone={statusTones[status]} className="!whitespace-normal">{statusLabels[status]}</LocalizedStatus>
                </td>
                <td className={`type-fine-print py-2.5 pr-3 ${finding.severity === "ERROR" ? "font-semibold text-critical" : "text-ink-80"}`}>
                  {riskLabels[finding.severity]}
                </td>
                <td className="type-fine-print w-[17%] py-2.5 pr-3 text-ink-80">
                  {finding.explanation || "—"}
                  {finding.calculated_value ? <p className="mt-1">Giá trị tính · {finding.calculated_value}</p> : null}
                </td>
                <td className="type-fine-print w-[16%] py-2.5 text-ink-80">
                  {finding.recommendation || "—"}
                  {finding.dismissed ? <span className="type-fine-print mt-1 block text-ink-48">Đã bỏ qua</span>
                    : finding.severity !== "INFO" ? (
                      <button type="button" onClick={() => onDismiss(finding.id)} disabled={dismissingId === finding.id}
                        aria-label={`Bỏ qua: ${finding.title}`}
                        className="type-fine-print mt-1 block rounded-full border border-hairline px-2 py-0.5 text-ink-48 hover:bg-pearl disabled:opacity-40">
                        Bỏ qua
                      </button>
                    ) : null}
                  {finding.dismissed && finding.dismiss_note ? <p className="type-fine-print mt-1">{finding.dismiss_note}</p> : null}
                </td>
              </tr>
            );
          })}
        </Table>
      </div>
    </details>
  );
}

function PairValue({ finding, source, onValueClick }: {
  finding: ConsistencyFinding;
  source: ConsistencySource;
  onValueClick: (value: ConsistencyValue) => void;
}) {
  const values = [...new Map(finding.values.filter((value) => valueSourceId(value) === source.id)
    .map((value) => [value.field_id, value])).values()];
  const isCargoTotal = ["transport.volume_cbm", "transport.gross_weight_kg", "transport.packages"].includes(finding.field_key ?? "");
  const headerValues = values.filter((value) => value.field_key === finding.field_key);
  const relatedPort = finding.field_key === "transport.discharge_port" && findingStatus(finding) === "MISSING" &&
    !headerValues.some((value) => value.raw_value || value.value)
    ? values.find((value) => ["transport.destination_port", "transport.delivery_place", "transport.route_to"].includes(value.field_key))
    : undefined;
  const first = relatedPort ?? headerValues[0] ?? (isCargoTotal ? undefined : values[0]);
  const compared = finding.comparison_values?.[source.id];
  const raw = (value: ConsistencyValue) => value.raw_value ?? value.value;
  const showTotal = isCargoTotal && compared != null;
  const primary = showTotal && headerValues.length !== 1 ? undefined : first;
  const extraValues = values.filter((value) => value !== primary);
  const sourceLink = (value: ConsistencyValue, display?: string) => (
    <button type="button" onClick={() => onValueClick(value)} title="Bấm để xem nguồn"
      className="block max-w-full rounded-sm text-left hover:bg-pearl focus-visible:outline-2 focus-visible:outline-action" key={value.field_id}>
      <span className="type-caption-strong break-words text-ink">{display ?? raw(value) ?? "Chưa có dữ liệu"}</span>
      {value.cell_ref || value.page || value.trusted === false ? (
        <span className="type-fine-print block text-ink-48">
          {[value.cell_ref ?? (value.page ? `Tr. ${value.page}` : ""), value.trusted === false ? "Chưa xác thực" : ""].filter(Boolean).join(" · ")}
        </span>
      ) : null}
    </button>
  );
  return (
    <>
      {relatedPort ? <p className="type-fine-print mb-1 text-ink-48">Chưa có POD · {relatedPort.label}</p> : null}
      {primary ? sourceLink(primary, showTotal ? compared : undefined)
        : compared && showTotal ? <span className="type-caption-strong text-ink">{compared}</span>
        : <span className="type-fine-print text-ink-48">Chưa có dữ liệu</span>}
      {!showTotal && compared && compared !== (first && raw(first)) ? (
        <p className="type-fine-print mt-1 break-words text-ink-48">Giá trị dùng để so · {compared}</p>
      ) : null}
      {extraValues.length ? (
        <details className="type-fine-print mt-1 text-ink-80">
          <summary className="cursor-pointer">{primary ? "Nguồn bổ sung" : "Dữ liệu nguồn"} · {extraValues.length}</summary>
          {extraValues.map((value) => sourceLink(value))}
        </details>
      ) : null}
    </>
  );
}

function FindingCard({
  finding,
  onValueClick,
  onDismiss,
  dismissing,
}: {
  finding: ConsistencyFinding;
  onValueClick: (value: ConsistencyValue) => void;
  onDismiss: () => void;
  dismissing: boolean;
}) {
  const status = findingStatus(finding);
  const isError = finding.severity === "ERROR";
  const isWarning = finding.severity === "WARNING";
  const sources = finding.sources ?? [];
  const valueRow = (value: ConsistencyValue) => (
    <li key={value.field_id}>
      <button
        type="button"
        onClick={() => onValueClick(value)}
        title="Bấm để xem nguồn"
        className="type-caption flex w-full min-w-0 items-baseline justify-between gap-2 rounded-sm px-2 py-1 text-left hover:bg-pearl focus:outline-none focus-visible:outline-2 focus-visible:outline-action"
      >
        <span className="min-w-0 flex-1 text-ink-48">
          {sources.length ? value.label ?? value.field_key : value.filename}
          {value.page ? ` · tr.${value.page}` : ""}
          {value.cell_ref ? ` · ${value.cell_ref}` : ""}
          {value.trusted === false && value.value ? " · Chưa xác thực" : ""}
          {value.confidence != null ? ` · Độ tin cậy ${Math.round(value.confidence * 100)}%` : ""}
        </span>
        <span className="max-w-[60%] break-words text-right">
          <span className="type-caption-strong block text-ink">{value.raw_value ?? value.value ?? "Chưa có dữ liệu"}</span>
          {value.normalized_value && value.normalized_value !== (value.raw_value ?? value.value) ? (
            <span className="type-fine-print block text-ink-48">Chuẩn hóa · {value.normalized_value}</span>
          ) : null}
        </span>
      </button>
    </li>
  );

  return (
    <article id={`consistency-finding-${finding.id}`} className={`rounded-md border px-3 py-2 ${
      finding.dismissed ? "border-hairline opacity-60" : isError ? "border-critical-line" : isWarning ? "border-warning-line" : "border-hairline"
    }`}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="type-caption-strong text-ink">{finding.title}</p>
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <LocalizedStatus tone={statusTones[status]}>{statusLabels[status]}</LocalizedStatus>
            <span className="type-fine-print text-ink-48">{riskLabels[finding.severity]}</span>
            {finding.scope ? <span className="type-fine-print text-ink-48">{scopeLabels[finding.scope]}</span> : null}
          </div>
          {finding.explanation ? <p className="type-caption mt-0.5 text-ink-80">{finding.explanation}</p> : null}
          {finding.recommendation ? <p className="type-caption mt-1 text-ink-80"><strong>Xử lý đề xuất</strong> {finding.recommendation}</p> : null}
        </div>
        {finding.dismissed ? (
          <span className="type-fine-print shrink-0 text-ink-48">Đã bỏ qua</span>
        ) : finding.severity !== "INFO" ? (
          <button
            type="button"
            onClick={onDismiss}
            disabled={dismissing}
            aria-label={`Bỏ qua: ${finding.title}`}
            className="type-fine-print shrink-0 rounded-full border border-hairline px-2 py-0.5 text-ink-48 hover:bg-pearl focus:outline-none focus-visible:outline-2 focus-visible:outline-action disabled:opacity-40"
          >
            Bỏ qua
          </button>
        ) : null}
      </div>
      {sources.length ? sources.map((source, index) => {
        const values = finding.values.filter((value) => value.source_id === source.id);
        return (
          <div key={source.id} className="mt-2 border-t border-divider pt-1">
            <p className="type-fine-print break-words text-ink-80">
              <strong>Chứng từ {index < 26 ? String.fromCharCode(65 + index) : index + 1}</strong> · {sourceName(source)}
              {source.title ? ` · ${documentTypeLabel(source.doc_type)}` : ""}
            </p>
            {values.length ? <ul>{values.map(valueRow)}</ul> : <p className="type-fine-print text-ink-48">Chưa có dữ liệu nguồn cho trường này.</p>}
            {finding.comparison_values?.[source.id] ? (
              <p className="type-fine-print text-ink-48">Giá trị dùng để so · {finding.comparison_values[source.id]}</p>
            ) : null}
          </div>
        );
      }) : <ul className="mt-2 space-y-1">{finding.values.map(valueRow)}</ul>}
      {finding.calculated_value != null ? <p className="type-caption mt-1"><strong>Giá trị tính từ nguồn</strong> {finding.calculated_value}</p> : null}
      {finding.dismissed && finding.dismiss_note ? (
        <p className="type-fine-print mt-1 text-ink-48">Ghi chú: {finding.dismiss_note}</p>
      ) : null}
    </article>
  );
}
