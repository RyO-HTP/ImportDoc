import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ConsistencyReport } from "../api/types";
import ConsistencyPanel from "./ConsistencyPanel";
import { api } from "../api/client";

vi.mock("../api/client", () => ({
  api: {
    getConsistency: vi.fn(),
    runConsistency: vi.fn(),
    dismissFinding: vi.fn(),
    reviewReadiness: vi.fn(),
    readinessFileUrl: (id: number) => `/api/v1/shipments/${id}/consistency/readiness.xlsx`,
  },
}));

const getConsistency = vi.mocked(api.getConsistency);
const runConsistency = vi.mocked(api.runConsistency);
const dismissFinding = vi.mocked(api.dismissFinding);

const report: ConsistencyReport = {
  run: { id: 1, status: "DONE", error: null, finding_count: 1, created_at: "2026-11-23T08:00:00Z" },
  stale: false,
  counts: { error: 1, warning: 0 },
  findings: [
    {
      id: 7,
      severity: "ERROR",
      category: "weight",
      title: "Gross lệch",
      explanation: "Trọng lượng gross khác nhau giữa PL và B/L",
      dismissed: false,
      dismiss_note: null,
      values: [
        {
          field_id: 100, document_id: 10, filename: "packing-list.pdf", doc_type: "PACKING_LIST",
          page: 1, bbox: null, cell_ref: null, field_key: "transport.gross_weight_kg", value: "26400",
        },
        {
          field_id: 200, document_id: 20, filename: "bill.pdf", doc_type: "TRANSPORT_DOCUMENT",
          page: 2, bbox: null, cell_ref: null, field_key: "transport.gross_weight_kg", value: "26040",
        },
      ],
    },
  ],
};

function renderPanel(onValueClick = vi.fn()) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <ConsistencyPanel shipmentId={1} onValueClick={onValueClick} />
    </QueryClientProvider>,
  );
  return onValueClick;
}

describe("ConsistencyPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getConsistency.mockResolvedValue(report);
    runConsistency.mockResolvedValue(report);
  });

  it("lists findings with values per document and counts", async () => {
    renderPanel();
    expect(await screen.findByText("Gross lệch")).toBeTruthy();
    expect(screen.getByText("1 lỗi · 0 cảnh báo")).toBeTruthy();
    expect(screen.getByText(/packing-list\.pdf · tr\.1/)).toBeTruthy();
    expect(screen.getByText("26400")).toBeTruthy();
    expect(screen.getByText("26040")).toBeTruthy();
  });

  it("shows a readiness blocker and submits a documented customs review", async () => {
    const assessment: ConsistencyReport = { ...report, readiness: {
      ready: false, snapshot: "snapshot", scope_issue: null, check_current: true, missing: 1, verify: 0,
      criteria: [{ key: "declaration.declaration_kind", group: "Loại hình và địa điểm", label: "Mã loại hình",
        method: "Tra cứu và xác nhận", status: "MISSING", status_label: "Thiếu thông tin cần bổ sung", required: true,
        value: null, sources: [], document_sources: [], basis: "Mẫu số 01", basis_url: "https://example.test/",
        comparison: "Cần bổ sung từ chứng từ hoặc tra cứu", finding_ids: [], editable: true, document: null,
        decision: null, reason: null }, {
        key: "document.bill", group: "Chứng từ", label: "Vận đơn", method: "Hồ sơ",
        status: "COMPLETE", status_label: "Đã xác minh", required: true, value: "OOLU12345678",
        sources: [], document_sources: [{ id: "20:0", document_id: 20, section_id: null, page: 1,
          doc_type: "TRANSPORT_DOCUMENT", filename: "bill-source.pdf", status: "EXTRACTED" }],
        basis: "Mẫu số 01", basis_url: "https://example.test/", comparison: "Đã đối chiếu",
        finding_ids: [], editable: true, document: "STANDARD", decision: "CONFIRM", reason: null,
      }],
    } };
    getConsistency.mockResolvedValue(assessment);
    const save = vi.mocked(api.reviewReadiness).mockResolvedValue(assessment);
    renderPanel();
    fireEvent.click(await screen.findByRole("button", { name: /^Sẵn sàng khai báo$/ }));
    expect(screen.getByText(/Chưa sẵn sàng · 1 thiếu/)).toBeTruthy();
    expect(screen.getByRole("link", {name: "Tải bảng tổng hợp Excel"}).getAttribute("href")).toContain("readiness.xlsx");
    const search = screen.getByRole("searchbox", {name: "Tìm trong chỉ tiêu khai báo"});
    expect(screen.queryByText("OOLU12345678")).toBeNull();
    fireEvent.change(search, {target: {value: "B/L 12345678 bill-source"}});
    expect(screen.getByText("OOLU12345678")).toBeTruthy();
    expect(screen.queryByText("Mã loại hình")).toBeNull();
    fireEvent.change(search, {target: {value: "ma loai hinh"}});
    expect(screen.getByText("Mã loại hình")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", {name: "Rà soát chỉ tiêu"}));
    fireEvent.change(screen.getByLabelText("Giá trị xác nhận"), { target: { value: "A11" } });
    fireEvent.change(screen.getByLabelText("Căn cứ xác nhận"), { target: { value: "Đã tra danh mục" } });
    fireEvent.click(screen.getByRole("button", {name: "Lưu"}));
    await waitFor(() => expect(save).toHaveBeenCalledWith(1, { key: "declaration.declaration_kind", snapshot: "snapshot",
      decision: "CONFIRM", value: "A11", reason: "Đã tra danh mục" }));
  });

  it("calls onValueClick when a value is clicked", async () => {
    const onValueClick = renderPanel();
    fireEvent.click(await screen.findByText("26040"));
    expect(onValueClick).toHaveBeenCalledWith(report.findings[0].values[1]);
  });

  it("re-runs the check", async () => {
    renderPanel();
    fireEvent.click(await screen.findByRole("button", { name: "Kiểm tra lại" }));
    await waitFor(() => expect(runConsistency).toHaveBeenCalledWith(1));
  });

  it("dismisses a finding", async () => {
    const dismissed: ConsistencyReport = {
      ...report,
      counts: { error: 0, warning: 0 },
      findings: [{ ...report.findings[0], dismissed: true }],
    };
    dismissFinding.mockResolvedValue(dismissed);
    renderPanel();
    fireEvent.click(await screen.findByRole("button", { name: "Bỏ qua: Gross lệch" }));
    await waitFor(() => expect(dismissFinding).toHaveBeenCalledWith(7, undefined));
    expect(await screen.findByText("Đã bỏ qua")).toBeTruthy();
  });

  it("shows the failure notice when the last run failed", async () => {
    getConsistency.mockResolvedValue({ ...report, run: { ...report.run!, status: "FAILED", error: "timeout" } });
    renderPanel();
    expect(await screen.findByText(/Lần kiểm tra gần nhất thất bại/)).toBeTruthy();
  });

  it("shows an empty state when there are no findings", async () => {
    getConsistency.mockResolvedValue({ ...report, findings: [], counts: { error: 0, warning: 0 } });
    renderPanel();
    expect(await screen.findByText("Chưa có dữ liệu đủ điều kiện đối chiếu")).toBeTruthy();
  });

  it("tells the reviewer to re-run when the documents changed since the last check", async () => {
    getConsistency.mockResolvedValue({ ...report, stale: true });
    renderPanel();
    expect(await screen.findByText(/Chứng từ đã thay đổi sau lần kiểm tra gần nhất/)).toBeTruthy();
  });

  it("filters by outcome and keeps each A/B value linked to its PDF location", async () => {
    const mismatch = report.findings[0];
    const sources = mismatch.values.map((value, index) => ({
      id: `${value.document_id}:0`, document_id: value.document_id, filename: value.filename,
      doc_type: value.doc_type!, section_id: null, page: value.page, status: "EXTRACTED",
      title: index ? "OCEAN BILL OF LADING" : "PACKING LIST",
    }));
    const values = mismatch.values.map((value, index) => ({
      ...value, source_id: sources[index].id, bbox: [0.1, 0.2, 0.3, 0.4], label: "Khối lượng",
    }));
    getConsistency.mockResolvedValue({
      ...report,
      status_counts: { MATCH: 0, MISMATCH: 1, MISSING: 1, VERIFY: 0 },
      findings: [
        { ...mismatch, status: "MISMATCH", sources, values, recommendation: "Đọc lại chứng từ gốc." },
        { ...mismatch, id: 8, severity: "INFO", status: "MISSING", title: "Thiếu số seal", sources, values: [] },
      ],
    });
    const onValueClick = renderPanel();
    expect(await screen.findByRole("columnheader", { name: /Giá trị chứng từ A/ })).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: /Giá trị chứng từ B/ })).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Mức độ ảnh hưởng" })).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Phân tích sai lệch" })).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Đề xuất xử lý" })).toBeTruthy();
    expect(screen.getByText(/PACKING LIST · /)).toBeTruthy();
    expect(screen.getByText(/OCEAN BILL OF LADING · /)).toBeTruthy();
    expect(screen.getByText("Đọc lại chứng từ gốc.")).toBeTruthy();
    const search = screen.getByRole("searchbox", { name: "Tìm trong kết quả đối chiếu" });
    fireEvent.change(search, { target: { value: "khoi luong 26040" } });
    expect(screen.getByRole("status").textContent).toBe("1 kết quả");
    expect(screen.queryByText("Thiếu số seal")).toBeNull();
    const pair = screen.getByText("Gross lệch").closest("details")!;
    pair.open = false;
    fireEvent.keyDown(search, { key: "Enter" });
    expect(pair.open).toBe(true);
    fireEvent.click(screen.getByText("26040"));
    expect(onValueClick).toHaveBeenCalledWith(values[1]);
    fireEvent.change(search, { target: { value: "seal 999999" } });
    expect(screen.getByText("Không tìm thấy kết quả đối chiếu")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Xóa tìm trong kết quả đối chiếu" }));
    fireEvent.click(screen.getByRole("button", { name: "Thiếu dữ liệu · 1" }));
    expect(await screen.findByText("Thiếu số seal")).toBeTruthy();
    expect(screen.queryByText("Gross lệch")).toBeNull();
  });

  it("puts the comparable cargo totals above the underlying container measurements", async () => {
    const sources = report.findings[0].values.map((value, index) => ({
      id: `${value.document_id}:0`, filename: value.filename, document_id: value.document_id,
      doc_type: value.doc_type!, section_id: null, page: index + 1, status: "EXTRACTED",
    }));
    const values = report.findings[0].values.map((value, index) => ({
      ...value, source_id: sources[index].id, field_key: index ? "transport.volume_cbm" : "line.volume",
      value: index ? "86.678" : "44.108",
    }));
    const totalsReport: ConsistencyReport = {
      ...report, counts: { error: 0, warning: 0 }, status_counts: { MATCH: 1 },
      findings: [{ ...report.findings[0], field_key: "transport.volume_cbm", title: "Tổng thể tích hàng",
        status: "MATCH", severity: "INFO", sources, values,
        comparison_values: { [sources[0].id]: "86.678 m³", [sources[1].id]: "86.678 m³" },
      }],
    };
    getConsistency.mockResolvedValue(totalsReport);
    runConsistency.mockResolvedValue(totalsReport);
    const onValueClick = renderPanel();
    expect((await screen.findByRole("button", { name: "Tất cả · 1" })).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByText(/1 mục đối chiếu/)).toBeTruthy();
    const row = (await screen.findByText("Tổng thể tích hàng")).closest("tr")!;
    expect(within(row).getAllByText("86.678 m³")).toHaveLength(2);
    fireEvent.click(within(row).getByRole("button", { name: /86.678 m³/ }));
    expect(onValueClick).toHaveBeenCalledWith(values[1]);
    expect(within(row).getByText("44.108").closest("details")?.open).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Chênh lệch cần xác minh · 0" }));
    expect(await screen.findByText("Không có kết quả theo bộ lọc")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Kiểm tra lại" }));
    expect(await screen.findByText("Tổng thể tích hàng")).toBeTruthy();
  });

  it("labels a printed destination as context when the discharge port is missing", async () => {
    const original = report.findings[0];
    const extra = { ...original.values[0], field_key: "transport.destination_port",
      label: "Cảng đích ghi trên chứng từ", value: "CAT LAI, HCMC" };
    getConsistency.mockResolvedValue({ ...report, findings: [{ ...original, status: "MISSING", severity: "INFO",
      field_key: "transport.discharge_port", title: "Cảng dỡ hàng (POD)", values: [extra, original.values[1]],
    }] });
    const openSource = renderPanel();
    expect(await screen.findByText("Chưa có POD · Cảng đích ghi trên chứng từ")).toBeTruthy();
    fireEvent.click(screen.getByText("CAT LAI, HCMC"));
    expect(openSource).toHaveBeenCalledWith(extra);
  });

  it("puts fields from the same source pair in one table, keeping sections distinct", async () => {
    const original = report.findings[0];
    const sources = ["ARRIVAL NOTICE", "BILL OF LADING", "PACKING LIST"].map((title, index) => ({
      id: `10:${index + 1}`, document_id: 10, filename: "bundle.pdf", title,
      doc_type: ["ARRIVAL_NOTICE", "TRANSPORT_DOCUMENT", "PACKING_LIST"][index],
      section_id: index + 1, page: index + 1, status: "EXTRACTED",
    }));
    const value = (index: number, text: string) => ({
      ...original.values[0], field_id: 100 + index, source_id: sources[index].id,
      document_id: 10, page: index + 1, value: text,
    });
    getConsistency.mockResolvedValue({
      ...report,
      findings: [
        {...original, sources: [sources[0], sources[1]], title: "Số chuyến", values: [value(0, "AN-001"), value(1, "BL-002")]},
        {...original, id: 8, sources: [sources[1], sources[0]], title: "Khối lượng", values: [value(1, "100"), value(0, "200")]},
        {...original, id: 9, sources: [sources[0], sources[2]], title: "Số kiện", values: []},
      ],
    });
    renderPanel();
    const first = within(await screen.findByRole("region", { name: /BILL OF LADING ↔ ARRIVAL NOTICE/ }));
    expect(first.getAllByRole("row")).toHaveLength(3);
    const values = within(first.getByRole("row", { name: /Khối lượng/ })).getAllByRole("cell");
    expect(values[1].textContent).toContain("100");
    expect(values[2].textContent).toContain("200");
    const second = within(screen.getByRole("region", { name: /ARRIVAL NOTICE ↔ PACKING LIST/ }));
    expect(second.getByText("Số kiện")).toBeTruthy();
    expect(second.queryByText("Số chuyến")).toBeNull();
  });
});
