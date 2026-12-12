import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useIsMutating, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { DocumentSummary, SavedDeclarationComparison, VerifyDocument, VerifyRow } from "../api/types";
import { APP_NAME } from "../brand";
import { DocumentSource } from "../components/DocumentViewer";
import ReviewSearch, { reviewFieldTerms, reviewSearch } from "../components/ReviewSearch";
import {
  Button,
  ButtonLink,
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

interface EvidenceTarget {
  documentId: number;
  page: number | null;
  bbox: number[] | null;
  cellRef: string | null;
  label: string;
  searchText?: string | null;
  fieldKey?: string | null;
}

const VERIFY_TEMPLATE = "tokhai_import_v1";
const CARD = "rounded-lg border border-hairline bg-canvas";
const CELL = "py-2.5 pr-4 align-top";

function toSummary(doc: VerifyDocument): DocumentSummary {
  return {
    id: doc.id,
    filename: doc.filename,
    doc_type: doc.doc_type,
    doc_type_source: null,
    classification_confidence: null,
    status: doc.status,
    page_count: doc.page_count,
    has_text_layer: doc.has_text_layer,
    pages: doc.pages,
    duplicate_of_id: null,
    version_note: null,
    error: doc.error,
    created_at: "",
  };
}

function reviewTone(row: VerifyRow): "green" | "red" | "gray" {
  if (row.review_status === "CONFIRMED") return "green";
  if (row.critical) return "red";
  return "gray";
}

function reviewLabel(row: VerifyRow): string {
  if (row.review_status === "CONFIRMED") return "Đã xác nhận";
  if (row.critical) return "Cần xem lại";
  return "Chưa xem";
}

function evidenceOf(doc: VerifyDocument, row: VerifyRow): EvidenceTarget {
  return { documentId: doc.id, page: row.page, bbox: row.bbox, cellRef: row.cell_ref,
    label: row.label_vi, searchText: row.value, fieldKey: row.field_key };
}

function orderVerifyRows(fields: VerifyRow[]) {
  const byPage = [...fields].sort((a, b) =>
    (a.page ?? Number.MAX_SAFE_INTEGER) - (b.page ?? Number.MAX_SAFE_INTEGER));
  const parties = new Map<string, VerifyRow[]>();
  const partyKey = (row: VerifyRow) => {
    const role = /^party\.([^.]+)/.exec(row.field_key);
    if (!role) return null;
    const sheet = row.cell_ref?.includes("!") ? row.cell_ref.split("!")[0] : "";
    return `${row.page ?? sheet}:${role[0]}`;
  };
  for (const row of byPage) {
    const key = partyKey(row);
    if (key) {
      if (!parties.has(key)) parties.set(key, []);
      parties.get(key)?.push(row);
    }
  }
  return byPage.flatMap((row) => {
    const key = partyKey(row);
    if (!key) return [row];
    const group = parties.get(key);
    if (!group) return [];
    parties.delete(key);
    return [...group].sort((a, b) =>
      Number(a.field_key.split(".").length > 2) - Number(b.field_key.split(".").length > 2));
  });
}

function VerifyResult({ exportId, shipmentId }: { exportId?: number; shipmentId: number }) {
  const [isDragging, setIsDragging] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  const [comparisonSearch, setComparisonSearch] = useState("");
  const declarationInput = useRef<HTMLInputElement>(null);
  const declarationDropzone = useRef<HTMLButtonElement>(null);
  const declarationDetails = useRef<HTMLDetailsElement>(null);
  const restorePickerFocus = useRef(false);
  const cache = useQueryClient();
  const key = ["declaration-comparison", shipmentId] as const;
  const savedQuery = useQuery({ queryKey: key, queryFn: () => api.getDeclarationComparison(shipmentId) });
  const saved = savedQuery.data;
  const uploadId = saved?.upload_id;
  const runKey = [...key, "run", uploadId];
  const isComparing = useIsMutating({ mutationKey: runKey, exact: true }) > 0;
  const reloadSaved = () => cache.invalidateQueries({ queryKey: key });
  const upload = useMutation({
    mutationFn: (file: File) => api.saveDeclarationComparison(shipmentId, file),
    onSuccess: async (snapshot) => {
      await cache.cancelQueries({ queryKey: key });
      cache.setQueryData(key, snapshot);
    },
    onError: reloadSaved,
  });
  const comparison = useMutation({
    mutationKey: runKey,
    mutationFn: (id: string) => api.compareDeclaration(shipmentId, id),
    onSuccess: async (snapshot) => {
      await cache.cancelQueries({ queryKey: key });
      cache.setQueryData<SavedDeclarationComparison | null>(key, (current) =>
        current?.upload_id === snapshot.upload_id ? snapshot : current);
    },
    onError: reloadSaved,
  });
  const deletion = useMutation({
    mutationFn: (id: string) => api.deleteDeclarationComparison(shipmentId, id),
    onSuccess: async (_, id) => {
      await cache.cancelQueries({ queryKey: key });
      cache.setQueryData<SavedDeclarationComparison | null>(key, (current) =>
        current?.upload_id === id ? null : current);
      await reloadSaved();
    },
  });
  useEffect(() => {
    if (uploadId && declarationDetails.current) declarationDetails.current.open = true;
  }, [uploadId]);
  useEffect(() => {
    if (!uploadId && !deletion.isPending && restorePickerFocus.current) {
      restorePickerFocus.current = false;
      declarationDropzone.current?.focus();
    }
  }, [uploadId, deletion.isPending]);

  const canChoose = savedQuery.isSuccess && !saved && !upload.isPending && !deletion.isPending;
  const result = saved?.result;
  const resultRows = result ? [
    ...result.differences.map((row) => ({ ...row, status: "Sai lệch", tone: "red" as const })),
    ...(result.needs_review ?? []).map((row) => ({ ...row, status: "Cần xác minh", tone: "amber" as const })),
    ...(result.matches ?? []).map((row) => ({ ...row, status: "Khớp", tone: "green" as const })),
  ] : [];
  const matchesSearch = reviewSearch(comparisonSearch);
  const position = (row: { cell_ref?: string | null; page?: number | null }) =>
    row.cell_ref ?? (row.page ? `Trang ${row.page}` : null);
  const visibleRows = resultRows.filter((row) => !matchesSearch || matchesSearch(
    row.label, row.shipment_value, row.shipment_source, row.declaration_value,
    row.status, row.reason, position(row),
  ));
  const skippedRows = (result?.skip_details ?? []).filter((row) => !matchesSearch || matchesSearch(
    row.label, row.shipment_value, row.declaration_value, "Bỏ qua", row.reason, position(row),
  ));

  function removeDeclaration() {
    if (!uploadId || deletion.isPending) return;
    restorePickerFocus.current = true;
    setFileError(null);
    setComparisonSearch("");
    comparison.reset();
    if (declarationInput.current) {
      declarationInput.current.value = "";
    }
    deletion.mutate(uploadId);
  }

  function chooseDeclaration(files: FileList | null) {
    if (!canChoose || !files?.length) return;
    if (files.length !== 1 || !/\.(pdf|xls|xlsx|xlsm)$/i.test(files[0].name)) {
      if (declarationInput.current) declarationInput.current.value = "";
      setFileError(files.length > 1 ? "Chỉ chọn một tệp tờ khai mỗi lần." : "Hãy chọn tờ khai PDF hoặc Excel.");
      return;
    }
    setFileError(null);
    setComparisonSearch("");
    comparison.reset();
    deletion.reset();
    upload.mutate(files[0]);
  }
  return (
    <div className={`${CARD} relative p-6`}>
      <div className="mb-3 sm:absolute sm:left-6 sm:top-6 sm:mb-0">
        {exportId !== undefined ? (
          <ButtonLink href={api.exportDownloadUrl(exportId)} variant="primary" download>
            Tải file Excel
          </ButtonLink>
        ) : <Button variant="primary" type="button" disabled>Tải file Excel</Button>}
      </div>
      <details ref={declarationDetails} onToggle={(event) => {
        if (event.currentTarget.open && canChoose) declarationDropzone.current?.focus({ preventScroll: true });
      }}>
        <summary className="inline-flex min-h-11 cursor-pointer list-none items-center rounded-pill border border-action px-[22px] text-body text-action outline-offset-2 active:scale-95 sm:ml-40 [&::-webkit-details-marker]:hidden">
          Đối chiếu với tờ khai
        </summary>
        <div id="declaration-comparison" className="mt-5 border-t border-divider pt-5">
          <form className="grid gap-4" onSubmit={(event) => {
            event.preventDefault();
            if (uploadId && !isComparing && !deletion.isPending) {
              comparison.mutate(uploadId);
            }
          }}>
            <input ref={declarationInput} id="declaration-file" type="file" accept=".pdf,.xls,.xlsx,.xlsm"
              aria-label="Chọn tờ khai PDF hoặc Excel" hidden disabled={!canChoose}
              onChange={(event) => {
                chooseDeclaration(event.currentTarget.files);
                event.currentTarget.value = "";
              }} />
            <button ref={declarationDropzone} type="button" disabled={!canChoose}
              aria-label="Kéo thả hoặc chọn tệp tờ khai"
              className={`${CARD} flex w-full cursor-pointer flex-col items-center justify-center gap-2 px-5 py-10 text-center transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-action disabled:cursor-wait sm:py-14 [&>span]:pointer-events-none ${isDragging ? "border-action bg-[#eaf2fd]" : "hover:bg-pearl"}`}
              onClick={() => declarationInput.current?.click()}
              onDragOver={(event) => {
                event.preventDefault();
                event.dataTransfer.dropEffect = canChoose ? "copy" : "none";
                if (canChoose) setIsDragging(true);
              }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={(event) => {
                event.preventDefault();
                setIsDragging(false);
                chooseDeclaration(event.dataTransfer.files);
              }}>
              <span className="type-tagline max-w-full break-words text-ink">
                {saved?.filename ?? "Kéo thả tờ khai vào đây"}
              </span>
              <span className="type-body text-ink-48">
                {saved ? "Tờ khai đã lưu cho lô hàng này" : "hoặc nhấn để chọn tệp"}
              </span>
              <span className="type-caption mt-2 text-ink-48">PDF, XLS, XLSX, XLSM</span>
            </button>
            {fileError ? <Callout tone="warning">{fileError}</Callout> : null}
            {savedQuery.isPending ? <Spinner label="Đang tải dữ liệu đối chiếu đã lưu…" /> : null}
            {savedQuery.isError ? (
              <Callout tone="critical" title="Không tải được dữ liệu đối chiếu đã lưu">
                <Button variant="secondary" size="sm" type="button" onClick={() => void savedQuery.refetch()}>Thử lại</Button>
              </Callout>
            ) : null}
            {upload.isPending ? <Spinner label="Đang lưu tệp tờ khai…" /> : null}
            {upload.isError ? <Callout tone="critical" title="Không lưu được tệp tờ khai">{upload.error.message}</Callout> : null}
            {deletion.isError ? <Callout tone="critical" title="Không xóa được tệp tờ khai">{deletion.error.message}</Callout> : null}
            <div className="flex flex-wrap items-center gap-3">
              <Button variant="primary" type="submit" disabled={!uploadId || isComparing || deletion.isPending}>
                {result ? "Đối chiếu lại" : "Bắt đầu đối chiếu"}
              </Button>
              {uploadId ? (
                <Button variant="secondary" type="button" disabled={deletion.isPending} onClick={removeDeclaration}>
                  {deletion.isPending ? "Đang xóa…" : "Xóa tệp"}
                </Button>
              ) : null}
            </div>
          </form>
          <div className="mt-4" aria-live="polite">
            {isComparing ? <Spinner label="Đang đọc và đối chiếu tờ khai…" /> : null}
            {comparison.isError && comparison.variables === uploadId ? (
              <Callout tone="critical" title="Không thể đối chiếu tờ khai">{comparison.error.message}</Callout>
            ) : null}
            {result ? (
              <>
                <p className="type-caption break-words text-ink-80">{result.filename}</p>
                <p className="my-2 flex flex-wrap gap-x-5 gap-y-1 type-caption text-ink">
                  <span>Đã đối chiếu {result.compared}</span>
                  <span>Trùng khớp {result.matched}</span>
                  <span>Sai lệch {result.mismatched}</span>
                  {result.review_count ? <span>Cần xác minh {result.review_count}</span> : null}
                  <span>Bỏ qua {result.skipped}</span>
                </p>
                <ReviewSearch label="Tìm trong kết quả đối chiếu tờ khai" value={comparisonSearch}
                  count={matchesSearch ? visibleRows.length + skippedRows.length : null} onChange={setComparisonSearch} />
                {matchesSearch && visibleRows.length + skippedRows.length === 0 ? (
                  <p className="px-3 py-4 type-caption text-ink-48">Không tìm thấy kết quả đối chiếu phù hợp.</p>
                ) : null}
                {visibleRows.length ? (
                  <Table minWidth={840} head={<tr>
                    <TableHeadCell>Trường thông tin</TableHeadCell>
                    <TableHeadCell>{APP_NAME}</TableHeadCell>
                    <TableHeadCell>Tờ khai</TableHeadCell>
                    <TableHeadCell>Vị trí trên tờ khai</TableHeadCell>
                    <TableHeadCell>Kết quả</TableHeadCell>
                    <TableHeadCell>Nội dung cần kiểm tra</TableHeadCell>
                  </tr>}>
                    {visibleRows.map((row, index) => (
                      <tr key={index} className="border-t border-divider">
                        <td className={CELL}>{row.label}</td>
                        <td className={CELL}>
                          {row.shipment_value}
                          {row.shipment_source ? <span className="type-fine-print block text-ink-48">{row.shipment_source}</span> : null}
                        </td>
                        <td className={CELL}>{row.declaration_value}</td>
                        <td className={CELL}>{row.cell_ref ?? (row.page ? `Trang ${row.page}` : "Chưa xác định")}</td>
                        <td className={CELL}>
                          <LocalizedStatus tone={row.tone}>
                            {row.status}
                          </LocalizedStatus>
                        </td>
                        <td className={CELL}>{row.reason ?? "—"}</td>
                      </tr>
                    ))}
                  </Table>
                ) : null}
                {!matchesSearch && result.mismatched === 0 && !result.review_count ? (
                  <p className="mt-3">
                    {result.compared > 0
                      ? "Không phát hiện sai lệch trong các trường thông tin đã đối chiếu"
                      : "Chưa có trường thông tin đủ căn cứ để đối chiếu."}
                  </p>
                ) : null}
                {skippedRows.length ? (
                  <details key={matchesSearch ? "filtered" : "all"} open={matchesSearch ? true : undefined} className="mt-4 text-ink-80">
                    <summary className="cursor-pointer text-action">Xem lý do bỏ qua</summary>
                    <ul className="mt-2 grid list-disc gap-1 pl-5 type-caption">
                      {skippedRows.map((row, index) => (
                        <li key={index}>
                          <strong>{row.label}</strong> · {row.reason}
                          {row.shipment_value || row.declaration_value ? (
                            <span className="block break-words text-ink-48">
                              {APP_NAME} {row.shipment_value ?? "—"} · Tờ khai {row.declaration_value ?? "—"}
                              {row.cell_ref ? ` · ${row.cell_ref}` : row.page ? ` · Trang ${row.page}` : ""}
                            </span>
                          ) : null}
                        </li>
                      ))}
                    </ul>
                  </details>
                ) : null}
              </>
            ) : null}
          </div>
        </div>
      </details>
    </div>
  );
}

export default function VerifyPage() {
  const { id } = useParams<{ id: string }>();
  const shipmentId = Number(id ?? "");
  return <VerifyShipmentPage key={shipmentId} shipmentId={shipmentId} />;
}

function VerifyShipmentPage({ shipmentId }: { shipmentId: number }) {
  const validId = Number.isFinite(shipmentId) && shipmentId > 0;
  const queryClient = useQueryClient();
  const [activeDocId, setActiveDocId] = useState<number | null>(null);
  const [evidence, setEvidence] = useState<EvidenceTarget | null>(null);
  const [extractionSearch, setExtractionSearch] = useState("");
  const generatedRef = useRef(false);

  const previewQuery = useQuery({
    queryKey: ["verify-preview", shipmentId],
    queryFn: () => api.verifyPreview(shipmentId),
    enabled: validId,
  });

  const documents = previewQuery.data?.documents ?? [];
  const activeDoc = documents.find((doc) => doc.id === activeDocId) ?? documents[0] ?? null;
  const orderedFields = useMemo(() => orderVerifyRows(activeDoc?.fields ?? []), [activeDoc]);
  const matchesExtraction = reviewSearch(extractionSearch);
  const visibleFields = orderedFields.flatMap((row, index) => {
    const location = row.cell_ref ?? (row.page ? `Trang ${row.page}` : null);
    return !matchesExtraction || matchesExtraction(row.label_vi, reviewFieldTerms(row.field_key),
      row.value, row.unit, location, reviewLabel(row)) ? [{ row, index }] : [];
  });

  const generate = useMutation({
    mutationFn: () => api.createExport(shipmentId, VERIFY_TEMPLATE),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["exports", shipmentId] });
    },
  });

  // The verify step ends in a final xlsx: build it once when the page opens.
  useEffect(() => {
    if (generatedRef.current) return;
    if (!previewQuery.data || previewQuery.data.rows.length === 0) return;
    generatedRef.current = true;
    generate.mutate();
  }, [shipmentId, previewQuery.data, generate]);

  if (!validId) {
    return (
      <Section tone="light">
        <Container width="content">
          <Callout tone="critical" title="Mã lô hàng không hợp lệ">
            Không xác định được lô hàng từ đường dẫn.
          </Callout>
        </Container>
      </Section>
    );
  }

  const preview = previewQuery.data;
  const incomplete = (preview?.critical_open ?? 0) > 0;

  return (
    <Section tone="light">
      <Container width="wide">
        <header className="flex flex-col gap-4 pb-8 sm:flex-row sm:items-end sm:justify-between">
          <div className="flex min-w-0 flex-col gap-2">
            <p className="type-caption uppercase tracking-[0.06em] text-ink-48">
              <Link to="/" className="text-action active:opacity-70">
                Lô hàng
              </Link>
              <span className="mx-2">/</span>
              <Link to={`/shipments/${shipmentId}/review`} className="text-action active:opacity-70">
                Lô #{shipmentId}
              </Link>
              <span className="mx-2">/</span>
              Đối chiếu
            </p>
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="type-display-md text-ink">{preview?.shipment.code ?? `Lô #${shipmentId}`}</h1>
              {preview ? <StatusBadge status={preview.shipment.status} /> : null}
            </div>
            <p className="type-body max-w-[720px] text-ink-48">
              Đối chiếu từng giá trị trích xuất với chứng từ gốc ở cột trái, rồi tải file Excel cuối cùng ở cột
              phải.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {preview ? incomplete ? (
              <LocalizedStatus tone="red">{preview.critical_open} trường cần xem lại</LocalizedStatus>
            ) : (
              <LocalizedStatus tone="green">Đủ dữ liệu</LocalizedStatus>
            ) : null}
            <ButtonLink to={`/shipments/${shipmentId}/review`} variant="secondary">
              Sửa dữ liệu
            </ButtonLink>
          </div>
        </header>

        <div className="mb-6 flex flex-col gap-4">
          <VerifyResult key={shipmentId} exportId={generate.data?.id} shipmentId={shipmentId} />
          {generate.isPending ? (
            <div className={`${CARD} flex items-center gap-3 px-6 py-5`}>
              <Spinner label="Đang tạo file Excel từ dữ liệu trích xuất…" />
            </div>
          ) : null}
          {generate.isError ? (
            <Callout tone="critical" title="Không tạo được file Excel">
              {generate.error.message}
              <div className="mt-3">
                <Button variant="secondary" size="sm" onClick={() => generate.mutate()}>
                  Thử lại
                </Button>
              </div>
            </Callout>
          ) : null}
        </div>

        {previewQuery.isPending ? <Spinner label="Đang tải chứng từ gốc…" /> : null}
        {previewQuery.isError ? (
          <Callout tone="critical" title="Không tải được dữ liệu đối chiếu">{previewQuery.error.message}</Callout>
        ) : null}
        {preview && documents.length === 0 ? (
          <EmptyState title="Chưa có chứng từ để đối chiếu"
            description="Hãy tải lên và xử lý chứng từ trước khi kiểm tra file xuất."
            action={<ButtonLink to={`/shipments/${shipmentId}/upload`} variant="primary">Tải lên chứng từ</ButtonLink>}
          />
        ) : null}
        {documents.length > 0 ? (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
          <section
            aria-label="Chứng từ gốc"
            className={`${CARD} flex min-h-[420px] flex-col overflow-hidden lg:h-[calc(100dvh-6rem)] lg:sticky lg:top-4`}
          >
            <div className="flex shrink-0 items-center justify-between gap-2 border-b border-divider px-4 py-3">
              <h2 className="type-caption-strong text-ink">Chứng từ gốc</h2>
              <p className="type-fine-print truncate text-ink-48">
                {activeDoc ? activeDoc.filename : "Chưa chọn chứng từ"}
              </p>
            </div>
            <div
              role="group"
              aria-label="Chọn chứng từ để đối chiếu"
              className="scrollbar-none flex shrink-0 items-center gap-1.5 overflow-x-auto border-b border-divider px-3 py-2"
            >
              {documents.map((doc) => (
                <Chip
                  key={doc.id}
                  active={doc.id === activeDoc?.id}
                  className="!inline-flex max-w-[200px] justify-start"
                  title={doc.filename}
                  onClick={() => setActiveDocId(doc.id)}
                >
                  <span className="block truncate">{doc.filename}</span>
                </Chip>
              ))}
            </div>
            <div className="min-h-0 flex-1 overflow-auto bg-parchment p-3">
              {evidence && evidence.documentId === activeDoc?.id ? (
                <p className="type-fine-print mb-2 truncate rounded-sm border border-[#c8dbf5] bg-[#eaf2fd] px-2 py-1 text-action">
                  Đang đánh dấu: {evidence.label}
                  {evidence.cellRef ? ` · ${evidence.cellRef}` : evidence.page ? ` · trang ${evidence.page}` : null}
                </p>
              ) : null}
              {activeDoc ? (
                <div className="border border-hairline bg-canvas">
                  <DocumentSource doc={toSummary(activeDoc)} evidence={evidence} />
                </div>
              ) : null}
            </div>
          </section>

          <section aria-label="Giá trị trích xuất" className={`${CARD} overflow-hidden`}>
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-divider px-4 py-3">
              <h2 className="type-caption-strong text-ink">
                {activeDoc ? `Giá trị trích xuất · ${activeDoc.filename}` : "Giá trị trích xuất"}
              </h2>
              <p className="type-fine-print text-ink-48">
                {activeDoc?.fields.length ?? 0} trường · bấm để xem nguồn
              </p>
            </div>
            <ReviewSearch label="Tìm trong giá trị trích xuất" value={extractionSearch}
              count={matchesExtraction ? visibleFields.length : null} onChange={setExtractionSearch}
              onFirstResult={() => {
                const first = visibleFields[0]?.row;
                if (activeDoc && first) setEvidence(evidenceOf(activeDoc, first));
              }} />
            {activeDoc && activeDoc.error ? (
              <div className="px-4 py-3">
                <Callout tone="critical">{activeDoc.error}</Callout>
              </div>
            ) : null}
            {!activeDoc || activeDoc.fields.length === 0 ? (
              <div className="px-4 py-4">
                <EmptyState
                  title="Chưa có dữ liệu trích xuất"
                  description="Chứng từ này chưa được trích xuất thành công."
                />
              </div>
            ) : visibleFields.length === 0 ? (
              <p className="px-4 py-4 type-caption text-ink-48">Không tìm thấy trường trích xuất phù hợp trong chứng từ này.</p>
            ) : (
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
                  {visibleFields.map(({ row, index }) => {
                    const active = evidence?.documentId === activeDoc.id && evidence.fieldKey === row.field_key
                      && evidence.page === row.page && evidence.cellRef === row.cell_ref && evidence.searchText === row.value;
                    return (
                      <tr
                        key={`${row.field_key}-${index}`}
                        className={`cursor-pointer border-t border-divider transition-colors hover:bg-pearl ${
                          active ? "bg-[#eaf2fd]" : ""
                        }`}
                        onClick={() => {
                          setActiveDocId(activeDoc.id);
                          setEvidence(evidenceOf(activeDoc, row));
                        }}
                      >
                        <td className={CELL}>
                          <span className="type-caption-strong text-ink">{row.label_vi}</span>
                          <code className="type-fine-print mt-0.5 block text-ink-48">{row.field_key}</code>
                        </td>
                        <td className={`${CELL} type-body tabular-nums text-ink-80`}>
                          {row.value?.trim() ? row.value : <span className="text-warning">—</span>}
                          {row.unit ? <span className="type-caption ml-1 text-ink-48">{row.unit}</span> : null}
                        </td>
                        <td className={`${CELL} type-caption whitespace-nowrap text-ink-48`}>
                          {row.cell_ref ?? (row.page ? `Trang ${row.page}` : "—")}
                        </td>
                        <td className={CELL}>
                          <LocalizedStatus tone={reviewTone(row)}>{reviewLabel(row)}</LocalizedStatus>
                        </td>
                      </tr>
                    );
                  })}
                </Table>
              </div>
            )}
          </section>
        </div>
        ) : null}
      </Container>
    </Section>
  );
}
