import { useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../api/client";
import { documentTypeLabel } from "../api/documentTypes";
import type { ConsistencyReport, ConsistencyValue, CustomsReadiness, ReadinessDecision, ReadinessReview, ReadinessStatus } from "../api/types";
import ReviewSearch, { reviewFieldTerms, reviewSearch } from "./ReviewSearch";
import { Button, Callout, LocalizedStatus, Table, TableHeadCell } from "./ui";

const tones = { COMPLETE: "green", VERIFY: "amber", MISSING: "red", NOT_APPLICABLE: "gray", CUSTOMS_AUTO: "blue" } as const;
const filters = {
  TODO: "Cần hoàn thiện", ALL: "Tất cả", COMPLETE: "Đã xác minh", VERIFY: "Cần xác minh",
  MISSING: "Thiếu thông tin", NOT_APPLICABLE: "Không áp dụng", CUSTOMS_AUTO: "Hải quan tự xác định",
};

interface Props {
  readiness: CustomsReadiness;
  shipmentId: number;
  onValueClick: (value: ConsistencyValue) => void;
  onFindingClick: (id: number) => void;
  onUpdated: (report: ConsistencyReport) => void;
}

export default function CustomsReadinessPanel({ readiness, shipmentId, onValueClick, onFindingClick, onUpdated }: Props) {
  const [filter, setFilter] = useState<"TODO" | "ALL" | ReadinessStatus>("TODO");
  const [search, setSearch] = useState("");
  const [edit, setEdit] = useState<ReadinessReview | null>(null);
  const firstResult = useRef<HTMLTableRowElement>(null);
  const blockers = readiness.blocking_findings ?? [];
  const save = useMutation({
    mutationFn: (review: ReadinessReview) => api.reviewReadiness(shipmentId, review),
    onSuccess: (report) => { onUpdated(report); setEdit(null); },
  });
  const matchesSearch = reviewSearch(search);
  const filtered = readiness.criteria.filter((row) => filter === "ALL" || (filter === "TODO"
    ? row.status === "MISSING" || row.status === "VERIFY" || (row.document === "CONDITIONAL" && row.decision === null)
    : row.status === filter));
  const shown = matchesSearch ? filtered.filter((row) => matchesSearch(
    row.label, reviewFieldTerms(row.key), row.group, row.method, row.value, row.status_label, row.comparison,
    ...row.sources.flatMap((source) => [source.filename, source.label, reviewFieldTerms(source.field_key),
      source.value, source.raw_value, source.normalized_value, source.cell_ref]),
    ...row.document_sources.flatMap((source) => [source.filename, source.title, documentTypeLabel(source.doc_type)]),
  )) : filtered;
  return (
    <section aria-label="Kết quả rà soát khai báo" className="rounded-lg border border-hairline bg-canvas">
      <header className="type-caption-strong rounded-t-lg bg-[#e8f2fc] px-3 py-2.5 text-[#123a60]">
          {readiness.ready ? "Đủ thông tin đã xác minh" : `Chưa sẵn sàng · ${readiness.missing} thiếu · ${readiness.verify} cần xác minh`}
      </header>
      <ReviewSearch label="Tìm trong chỉ tiêu khai báo" value={search} count={matchesSearch ? shown.length : null}
        onChange={(value) => {
          if (filter === "TODO" && !matchesSearch && reviewSearch(value)) setFilter("ALL");
          setSearch(value);
        }}
        onFirstResult={matchesSearch && shown.length ? () => firstResult.current?.scrollIntoView?.({ block: "nearest" }) : undefined} />
      <div className="space-y-2 px-3 py-3">
        {readiness.scope_issue ? <Callout tone="warning">{readiness.scope_issue}</Callout> : null}
        {blockers.length ? <Callout tone="warning">
          Có {blockers.length} sai lệch ảnh hưởng lớn cần xử lý trước khi khai.
          <button type="button" className="ml-2 text-action underline" onClick={() => onFindingClick(blockers[0])}>Mở kết quả đối chiếu</button>
        </Callout> : null}
        {!readiness.check_current ? <p className="type-caption text-ink-80">Bấm “Kiểm tra lại” để cập nhật đối chiếu trước khi xác nhận.</p> : null}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label className="type-caption flex items-center gap-2">
            Hiển thị
            <select aria-label="Lọc mức độ sẵn sàng" className="rounded border border-hairline bg-canvas px-2 py-1"
              value={filter} onChange={(event) => setFilter(event.target.value as typeof filter)}>
              {Object.entries(filters).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          <a className="type-caption text-action underline" href={api.readinessFileUrl(shipmentId)}>Tải bảng tổng hợp Excel</a>
        </div>
        {shown.length ? (
          <Table minWidth={520} head={<tr><TableHeadCell>Chỉ tiêu</TableHeadCell><TableHeadCell>Giá trị và nguồn</TableHeadCell><TableHeadCell>Mức độ đầy đủ</TableHeadCell></tr>}>
            {shown.map((row, index) => (
              <tr className="border-t border-divider align-top" key={row.key} ref={index === 0 ? firstResult : undefined}>
                <td className="type-caption py-2 pr-3">
                  <strong>{row.label}</strong>
                  <p className="type-fine-print text-ink-48">{row.group} · {row.method}</p>
                  <details className="type-fine-print mt-1">
                    <summary className="cursor-pointer text-action">Căn cứ</summary>
                    <p>{row.basis}</p>
                    <a className="text-action underline" href={row.basis_url} target="_blank" rel="noreferrer">Văn bản gốc</a>
                  </details>
                </td>
                <td className="type-caption py-2 pr-3">
                  {row.value ?? (row.document_sources.length ? row.document_sources[0].filename : "—")}
                  {row.sources.length || row.document_sources.length ? (
                    <details className="mt-1">
                      <summary className="type-fine-print cursor-pointer text-action">Nguồn chứng từ</summary>
                      {row.sources.map((source) => (
                        <button key={source.field_id} type="button" onClick={() => onValueClick(source)}
                          className="type-fine-print block text-left text-action underline">
                          {source.filename}{source.cell_ref ? ` · ${source.cell_ref}` : source.page ? ` · tr.${source.page}` : ""} · {source.raw_value ?? source.value}
                        </button>
                      ))}
                      {row.document_sources.map((source) => <p key={source.id} className="type-fine-print">{source.filename}</p>)}
                    </details>
                  ) : null}
                  {row.reason ? <p className="type-fine-print mt-1 text-ink-80">{row.reason}</p> : null}
                  {edit?.key === row.key ? (
                    <form className="mt-2 space-y-2" onSubmit={(event) => { event.preventDefault(); save.mutate(edit); }}>
                      <select aria-label="Kết quả rà soát" className="w-full rounded border border-hairline bg-canvas px-1.5 py-1"
                        value={edit.decision} onChange={(event) => setEdit({ ...edit, decision: event.target.value as ReadinessDecision })}>
                        <option value="CONFIRM">Xác nhận giá trị hoặc chứng từ</option>
                        {row.document ? <option value="REQUIRE">Chứng từ bắt buộc</option> : null}
                        {row.document ? <option value="NOT_APPLICABLE">Xác nhận không áp dụng</option> : null}
                        {row.decision ? <option value="REOPEN">Mở lại để rà soát</option> : null}
                      </select>
                      {edit.decision === "CONFIRM" ? (
                        <input className="w-full rounded border border-hairline px-1.5 py-1" aria-label="Giá trị xác nhận"
                          value={edit.value ?? ""} onChange={(event) => setEdit({ ...edit, value: event.target.value })}
                          placeholder={row.document ? "Số chứng từ hoặc mã tra cứu" : "Giá trị xác nhận"} maxLength={3000} />
                      ) : null}
                      <textarea required aria-label="Căn cứ xác nhận" placeholder="Ghi chứng từ, kết quả tra cứu hoặc căn cứ áp dụng"
                        className="w-full rounded border border-hairline px-1.5 py-1" value={edit.reason} maxLength={1000}
                        onChange={(event) => setEdit({ ...edit, reason: event.target.value })} />
                      {save.error ? <Callout tone="critical">{save.error.message}</Callout> : null}
                      <div className="flex gap-1">
                        <Button size="sm" type="submit" disabled={save.isPending}>Lưu</Button>
                        <Button size="sm" variant="secondary" onClick={() => setEdit(null)}>Hủy</Button>
                      </div>
                    </form>
                  ) : null}
                </td>
                <td className="py-2">
                  <LocalizedStatus tone={tones[row.status]}>{row.status_label}</LocalizedStatus>
                  {row.status !== "CUSTOMS_AUTO" && row.status !== "NOT_APPLICABLE" ? (
                    <p className="type-fine-print text-ink-80">{row.comparison}</p>
                  ) : null}
                  {row.finding_ids.length ? (
                    <button type="button" className="type-fine-print mt-1 block text-left text-action underline"
                      onClick={() => onFindingClick(row.finding_ids[0])}>Xem kết quả đối chiếu</button>
                  ) : null}
                  {row.editable && edit?.key !== row.key ? (
                    <button type="button" className="type-fine-print mt-1 block text-left text-action underline" onClick={() => {
                      save.reset();
                      setEdit({ key: row.key, snapshot: readiness.snapshot, decision: row.decision ?? "CONFIRM",
                        value: row.value ?? "", reason: row.reason ?? "" });
                    }}>Rà soát chỉ tiêu</button>
                  ) : null}
                </td>
              </tr>
            ))}
          </Table>
        ) : <p className="type-caption text-ink-80">{matchesSearch ? "Không tìm thấy chỉ tiêu phù hợp. Thử từ khóa khác hoặc đổi bộ lọc." : "Không có chỉ tiêu trong nhóm này."}</p>}
      </div>
    </section>
  );
}
