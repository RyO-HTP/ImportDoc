import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ConsistencyReport, ExtractionsResponse, ReadinessCriterion, ShipmentDetail } from "../api/types";
import ReviewPage from "./ReviewPage";
import { api } from "../api/client";

vi.mock("../api/client", () => ({
  api: {
    getExtractions: vi.fn(),
    getShipment: vi.fn(),
    listTemplates: vi.fn(),
    templatePreview: vi.fn(),
    templateFileUrl: vi.fn((version: string) => `/api/v1/templates/${version}/file`),
    documentGrid: vi.fn(),
    getConsistency: vi.fn(),
    runConsistency: vi.fn(),
    dismissFinding: vi.fn(),
    documentFileUrl: vi.fn((id: number) => `/api/v1/documents/${id}/file`),
  },
}));

vi.mock("pdfjs-dist", () => ({ getDocument: vi.fn(), GlobalWorkerOptions: {} }));
vi.mock("pdfjs-dist/build/pdf.worker.min.mjs?url", () => ({ default: "worker.js" }));

const getExtractions = vi.mocked(api.getExtractions);
const getShipment = vi.mocked(api.getShipment);
const listTemplates = vi.mocked(api.listTemplates);
const templatePreview = vi.mocked(api.templatePreview);
const documentGrid = vi.mocked(api.documentGrid);

const extractions: ExtractionsResponse = {
  shipment_id: 1,
  documents: [
    {
      document: {
        id: 10,
        filename: "packing-list.pdf",
        doc_type: "PACKING_LIST",
        doc_type_source: "EXTRACTED",
        classification_confidence: 0.98,
        status: "EXTRACTED",
        page_count: 1,
        has_text_layer: true,
        duplicate_of_id: null,
        version_note: null,
        error: null,
        created_at: "2026-10-30T08:00:00Z",
      },
      fields: [
        {
          id: 100,
          document_id: 10,
          line_item_id: null,
          field_key: "transport.gross_weight_kg",
          label_vi: "Trọng lượng cả bì",
          raw_value: "1.250",
          normalized_value: null,
          unit: "kg",
          page: 1,
          bbox: null,
          cell_ref: null,
          confidence: 0.95,
          provenance_type: "TEXT_LAYER",
          grounding_verified: true,
          review_status: "UNREVIEWED",
          critical: true,
        },
      ],
      line_items: [],
    },
    {
      document: {
        id: 11,
        filename: "to-khai.xlsx",
        doc_type: "CUSTOMS_DECLARATION",
        doc_type_source: "USER",
        classification_confidence: null,
        status: "EXTRACTED",
        page_count: 1,
        has_text_layer: true,
        duplicate_of_id: null,
        version_note: null,
        error: null,
        created_at: "2026-10-30T08:01:00Z",
      },
      fields: [],
      line_items: [],
    },
  ],
};

const shipment: ShipmentDetail = {
  id: 1,
  code: "UI-TEST-2026",
  customer_name: "GiaBao",
  status: "PROCESSING",
  created_at: "2026-10-30T08:00:00Z",
  document_count: 2,
  extracted_count: 2,
  failed_count: 0,
  critical_unreviewed: 1,
  documents: extractions.documents.map((d) => d.document),
};

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/shipments/1/review"]}>
        <Routes>
          <Route path="/shipments/:id/review" element={<ReviewPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("ReviewPage", () => {
  it("shows a failed extraction status when the document timed out", async () => {
    const first = extractions.documents[0];
    const error = "Model không phản hồi trong 300s";
    getExtractions.mockResolvedValue({
      ...extractions,
      documents: [{ ...first, document: { ...first.document, status: "FAILED", error }, fields: [] }],
    });

    renderPage();

    const panel = await screen.findByRole("region", { name: "Giá trị trích xuất" });
    expect(within(panel).getByText("Trích xuất thất bại")).toBeTruthy();
    expect(within(panel).getByText(error)).toBeTruthy();
    expect(within(panel).queryByText("Đã xử lý xong")).toBeNull();
  });

  beforeEach(() => {
    vi.clearAllMocks();
    getExtractions.mockResolvedValue(extractions);
    getShipment.mockResolvedValue(shipment);
    vi.mocked(api.getConsistency).mockResolvedValue({ run: null, stale: false, findings: [], counts: { error: 0, warning: 0 } });
    listTemplates.mockResolvedValue([
      {
        version: "tokhai_import_v1",
        name: "Tờ khai hải quan nhập khẩu (TKN / HANG)",
        sheets: ["TKN", "HANG"],
        file_code_prefix: "TOKHAI",
      },
      {
        version: "uandi_import_v1",
        name: "U&I Import Template v1",
        sheets: ["PACKING LIST"],
        file_code_prefix: "UANDI",
      },
    ]);
    templatePreview.mockResolvedValue({
      version: "tokhai_import_v1",
      name: "Tờ khai hải quan nhập khẩu (TKN / HANG)",
      has_data: true,
      cells: {
        TKN: {
          C1: {
            field: "declaration.declaration_no",
            value: "108299395961",
            evidence: {
              document_id: 10,
              filename: "packing-list.pdf",
              page: 1,
              bbox: [0.1, 0.1, 0.4, 0.2],
              cell_ref: "TKN!C1",
              provenance_type: "TEXT_LAYER",
              review_status: "CONFIRMED",
              critical: true,
              label_vi: "Số tờ khai",
            },
          },
        },
      },
      sheets: [
        {
          name: "TKN",
          rows: [
            [null, null, "Tờ khai hàng hóa nhập khẩu"],
            ["Số tờ khai", 108299395961],
          ],
          merges: ["A1:C1"],
        },
        {
          name: "HANG",
          rows: [["Mã hàng"], ["85176210"]],
          merges: [],
        },
      ],
    });
    documentGrid.mockResolvedValue({ sheets: [{ name: "Sheet1", rows: [["A1"]], merges: [] }] });
  });

  it("shows the source documents on the left and the extracted values on the right", async () => {
    const [packingList, ...others] = extractions.documents;
    getExtractions.mockResolvedValueOnce({
      ...extractions,
      documents: [{
        ...packingList,
        fields: packingList.fields.map((field) => ({ ...field, review_status: "NEEDS_REVIEW" })),
      }, ...others],
    });
    renderPage();

    expect(await screen.findByText("UI-TEST-2026")).toBeTruthy();
    expect(screen.getByRole("group", { name: "Chọn chứng từ" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "packing-list.pdf" })).toBeTruthy();

    const valuePanel = await screen.findByRole("region", { name: "Giá trị trích xuất" });
    expect(valuePanel).toBeTruthy();
    expect(await within(valuePanel).findByText("Tổng khối lượng cả bì (Gross)")).toBeTruthy();
    expect(within(valuePanel).getByText("transport.gross_weight_kg")).toBeTruthy();
    expect(within(valuePanel).getByText("1.250")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Mẫu tờ khai cuối" })).toBeNull();

    expect(await screen.findAllByText("1 cần xem lại")).toBeTruthy();
  });

  it("marks the source document when an extracted value is clicked", async () => {
    renderPage();

    const valuePanel = await screen.findByRole("region", { name: "Giá trị trích xuất" });
    fireEvent.click(await within(valuePanel).findByText("transport.gross_weight_kg"));

    expect(await screen.findByText(/Đang đánh dấu: Tổng khối lượng cả bì/)).toBeTruthy();
  });

  it("shows each source-printed HS code once and locates its value on the PDF", async () => {
    const first = extractions.documents[0];
    getExtractions.mockResolvedValue({ ...extractions, documents: [{ ...first, printed_hs_codes: [
      { value: "4407.97.0072", page: 1, bbox: [.4, .3, .5, .32] },
      { value: "4407.97.0072", page: 1, bbox: [.4, .5, .5, .52] },
    ] }] });
    renderPage();

    const panel = await screen.findByRole("region", { name: "Giá trị trích xuất" });
    expect(await within(panel).findByText("Mã HS ghi trên chứng từ")).toBeTruthy();
    const search = within(panel).getByRole("searchbox");
    fireEvent.change(search, { target: { value: "4407970072" } });
    expect(within(panel).getAllByRole("button", { name: /4407\.97\.0072.*Trang 1/ })).toHaveLength(1);
    fireEvent.keyDown(search, { key: "Enter" });
    expect(await screen.findByText(/Đang đánh dấu: Mã HS 4407\.97\.0072/)).toBeTruthy();
  });

  it("finds extracted fields without accents and opens the first source on Enter", async () => {
    const first = extractions.documents[0];
    getExtractions.mockResolvedValue({ ...extractions, documents: [{ ...first, fields: [...first.fields,
      { ...first.fields[0], id: 108, field_key: "transport.loading_port", label_vi: "Cảng xếp hàng", raw_value: "Norfolk" },
    ] }] });
    renderPage();

    const panel = await screen.findByRole("region", { name: "Giá trị trích xuất" });
    const input = await within(panel).findByRole("searchbox", { name: "Tìm trong giá trị trích xuất" });
    fireEvent.change(input, { target: { value: "tong khoi luong" } });
    expect(within(panel).getByText("1.250")).toBeTruthy();
    expect(within(panel).queryByText("Norfolk")).toBeNull();
    fireEvent.keyDown(input, { key: "Enter" });
    expect(await screen.findByText(/Đang đánh dấu: Tổng khối lượng cả bì/)).toBeTruthy();
    fireEvent.change(input, { target: { value: "POL" } });
    expect(within(panel).getByText("Norfolk")).toBeTruthy();
    fireEvent.change(input, { target: { value: "khong co gia tri nay" } });
    expect(within(panel).getByText("Không tìm thấy giá trị phù hợp")).toBeTruthy();
    fireEvent.keyDown(input, { key: "Escape" });
    expect(within(panel).getByText("1.250")).toBeTruthy();
    expect(within(panel).getByText("Norfolk")).toBeTruthy();
  });

  it("puts the title of each document before its fields and opens its first page", async () => {
    const first = extractions.documents[0];
    const field = first.fields[0];
    getExtractions.mockResolvedValue({
      ...extractions,
      documents: [{
        ...first,
        document: { ...first.document, filename: "bundle.pdf", page_count: 4 },
        sections: [
          { id: 21, title: "PURCHASE CONTRACT", doc_type: "SALES_CONTRACT_PO", page_start: 1, page_end: 1 },
          { id: 22, title: "COMMERCIAL INVOICE", doc_type: "COMMERCIAL_INVOICE", page_start: 2, page_end: 2 },
          { id: 23, title: "PACKING LIST", doc_type: "PACKING_LIST", page_start: 3, page_end: 4 },
        ],
        fields: [
          { ...field, id: 101, section_id: 21, page: 1, field_key: "document.doc_number", label_vi: "Số chứng từ", raw_value: "CT-001", unit: null },
          { ...field, id: 102, section_id: 22, page: 2, field_key: "document.doc_number", label_vi: "Số chứng từ", raw_value: "INV-001", unit: null },
          { ...field, id: 103, section_id: 23, page: 4 },
        ],
      }],
    });
    renderPage();

    const panel = within(await screen.findByRole("region", { name: "Giá trị trích xuất" }));
    const contract = await panel.findByRole("heading", { name: "PURCHASE CONTRACT" });
    const invoice = panel.getByRole("heading", { name: "COMMERCIAL INVOICE" });
    const packing = panel.getByRole("heading", { name: "PACKING LIST" });
    const contractRow = panel.getByRole("row", { name: "Số chứng từ: CT-001" });
    const invoiceRow = panel.getByRole("row", { name: "Số chứng từ: INV-001" });
    const packingRow = panel.getByRole("row", { name: "Tổng khối lượng cả bì (Gross): 1.250" });
    const displayedRows = panel.getAllByRole("row");
    const totalHeading = panel.getByRole("heading", { name: "Tổng cộng trên chứng từ" });
    expect(displayedRows.slice(1)).toEqual([
      contract.closest("tr"), contractRow, invoice.closest("tr"), invoiceRow, packing.closest("tr"), totalHeading.closest("tr"), packingRow,
    ]);
    fireEvent.click(invoiceRow);
    expect(invoiceRow.getAttribute("aria-current")).toBe("true");
    expect(contractRow.getAttribute("aria-current")).toBeNull();
    fireEvent.click(panel.getByRole("button", { name: "PACKING LIST" }));
    expect(await screen.findByText(/Đang đánh dấu: PACKING LIST · trang 3/)).toBeTruthy();
  });

  it("keeps the invoice table above printed totals and shipping details", async () => {
    const first = extractions.documents[0];
    const field = (id: number, label: string, y: number, x: number) => ({
      ...first.fields[0], id, label_vi: label, field_key: label, raw_value: label, unit: null,
      bbox: [x, y, x + .05, y + .01],
    });
    getExtractions.mockResolvedValue({
      shipment_id: 1,
      documents: [{
        ...first,
        table_headings: [{ page: 1, title: "DESCRIPTION – QUANTITY – PRICE", bbox: [.1, .2, .6, .23] }],
        fields: [field(102, "Tàu", .48, .2), field(100, "Bên phát hành", .1, .2), field(101, "Tổng trị giá", .4, .5)],
        line_items: [{
          id: 201, seq: 1, description: null, raw_description: null, spec: null,
          quantity: null, unit: null, unit_price: null, amount: null,
          fields: [{ ...field(104, "Thành tiền", .302, .7), line_item_id: 201 },
                   { ...field(103, "Mô tả hàng", .306, .3), line_item_id: 201 }],
        }],
      }],
    });
    renderPage();
    await screen.findByRole("row", { name: "Bên phát hành: Bên phát hành" });
    const panel = within(screen.getByRole("region", { name: "Giá trị trích xuất" }));
    expect(panel.getAllByRole("row").slice(1).map((row) => row.getAttribute("aria-label") ?? row.textContent)).toEqual([
      "Bên phát hành: Bên phát hành", "DESCRIPTION – QUANTITY – PRICE", "Mô tả hàng: Mô tả hàng", "Thành tiền: Thành tiền",
      "Tổng trị giá: Tổng trị giá", "Tàu: Tàu",
    ]);
  });

  it("marks the evidence from the keyboard as well", async () => {
    renderPage();

    const valuePanel = await screen.findByRole("region", { name: "Giá trị trích xuất" });
    const row = await within(valuePanel).findByRole("row", { name: /Tổng khối lượng cả bì/ });
    expect(row.getAttribute("tabindex")).toBe("0");
    row.focus();
    fireEvent.keyDown(row, { key: "Enter" });

    expect(await screen.findByText(/Đang đánh dấu: Tổng khối lượng cả bì/)).toBeTruthy();
  });

  it("keeps party details beside their name and renders transportation totals under a heading", async () => {
    const first = extractions.documents[0];
    const field = (id: number, field_key: string, label_vi: string, raw_value: string, bbox: number[] | null) => ({
      ...first.fields[0], id, field_key, label_vi, raw_value, bbox, unit: null,
    });
    getExtractions.mockResolvedValue({
      shipment_id: 1,
      documents: [{
        ...first, document: {...first.document, doc_type: "ARRIVAL_NOTICE"},
        fields: [
          field(1, "party.shipper", "Người gửi hàng", "SHIPPER LLC", [.06, .1, .2, .12]),
          field(2, "transport.arrival_date", "ETA", "09 Jun", [.38, .26, .52, .28]),
          field(3, "party.shipper.address", "Địa chỉ", "317 Libbey Ave", null),
          field(4, "party.shipper.phone", "Điện thoại", "781-000-0000", null),
          field(5, "party.consignee.country_code", "Mã nước", "VN", [.57, .31, .59, .32]),
          field(6, "party.consignee", "Người nhận hàng", "IMPORTER CO", null),
          field(7, "transport.gross_weight_kg", "Khối lượng gross", "45911", [.55, .55, .61, .56]),
          field(8, "transport.gross_weight_unit", "Đơn vị gross", "KG", [.56, .55, .61, .56]),
          field(9, "transport.volume_cbm", "Thể tích", "86.678", [.55, .56, .61, .58]),
        ],
      }],
    });
    renderPage();
    const panel = within(await screen.findByRole("region", { name: "Giá trị trích xuất" }));
    const ordered = panel.getAllByRole("row").map((row) => row.getAttribute("aria-label") ?? row.textContent);
    expect(ordered.slice(1, 8)).toEqual([
      "Người gửi hàng: SHIPPER LLC", "Địa chỉ: 317 Libbey Ave", "Điện thoại: 781-000-0000",
      "Người nhận hàng: IMPORTER CO", "Mã nước: VN", "ETA: 09 Jun", "Tổng cộng trên chứng từ",
    ]);
    const gross = panel.getByRole("row", {name: "Tổng khối lượng cả bì (Gross): 45911"});
    expect(within(gross).getByText("KG")).toBeTruthy();
    expect(panel.getByRole("row", {name: "Tổng thể tích hàng: 86.678"})).toBeTruthy();
  });

  it("puts a customs address beneath its party name and opens the original page", async () => {
    const first = extractions.documents[0];
    const field = first.fields[0];
    getExtractions.mockResolvedValue({ ...extractions, documents: [{
      ...first,
      document: { ...first.document, page_count: 3 },
      sections: [
        { id: 21, title: "TỜ KHAI", doc_type: "CUSTOMS_DECLARATION", page_start: 1, page_end: 2 },
        { id: 22, title: "TỜ KHAI KHÁC", doc_type: "CUSTOMS_DECLARATION", page_start: 3, page_end: 3 },
      ],
      fields: [
        { ...field, id: 103, section_id: 21, page: 2, field_key: "declaration.importer_address", label_vi: "Địa chỉ người nhập khẩu",
          raw_value: "42 Main Street", unit: null, bbox: [.1, .2, .2, .3] },
        { ...field, id: 101, section_id: 21, page: 1, field_key: "declaration.importer_name", label_vi: "Người nhập khẩu",
          raw_value: "IMPORT CO", unit: null, bbox: [.1, .1, .2, .12] },
        { ...field, id: 102, section_id: 21, page: 1, field_key: "declaration.declaration_no", label_vi: "Số tờ khai",
          raw_value: "1234", unit: null, bbox: [.1, .3, .2, .35] },
        { ...field, id: 104, section_id: 22, page: 3, field_key: "declaration.importer_address", label_vi: "Địa chỉ người nhập khẩu",
          raw_value: "111 Other Street", unit: null },
      ],
    }] });
    renderPage();
    const panel = within(await screen.findByRole("region", {name: "Giá trị trích xuất"}));
    const name = await panel.findByRole("row", {name: "Người nhập khẩu: IMPORT CO"});
    const address = panel.getByRole("row", {name: "Địa chỉ người nhập khẩu: 42 Main Street"});
    const otherAddress = panel.getByRole("row", {name: "Địa chỉ người nhập khẩu: 111 Other Street"});
    expect(name.nextElementSibling).toBe(address);
    expect(address.nextElementSibling?.getAttribute("aria-label")).toBe("Số tờ khai: 1234");
    expect(otherAddress.previousElementSibling?.textContent).toContain("TỜ KHAI KHÁC");
    fireEvent.click(address);
    expect(await screen.findByText(/Đang đánh dấu: Địa chỉ người nhập khẩu · trang 2/)).toBeTruthy();
  });

  it("shows each packing tally's port labels and container below its totals", async () => {
    const first = extractions.documents[0];
    const fields = [3, 4].flatMap((page) => {
      const field = (id: number, field_key: string, label_vi: string, raw_value: string, top: number) => ({
        ...first.fields[0], id: page * 10 + id, field_key, label_vi, raw_value,
        page, section_id: 23, unit: null, bbox: [.1, top, .2, top + .008],
      });
      return [field(1, "packing.bundle_order_no", "Số đơn hàng", `5329-10${page - 2}`, .2),
        field(2, "packing.total_bundles", "Tổng số bó", "14", .6),
        field(3, "transport.container_no", "Số container", `TXGU410110${page}`, .65),
        field(4, "transport.loading_port", "Cảng xếp hàng", "NORFOLK", .68),
        field(5, "transport.delivery_place", "Nơi giao hàng", "HO CHI MINH CITY", .7)];
    });
    getExtractions.mockResolvedValue({ ...extractions, documents: [{ ...first,
      document: { ...first.document, page_count: 4 },
      sections: [{ id: 23, title: "PACKING LIST", doc_type: "PACKING_LIST", page_start: 3, page_end: 4 }], fields,
    }] });
    renderPage();
    const panel = within(await screen.findByRole("region", {name: "Giá trị trích xuất"}));
    const loading = await panel.findAllByRole("row", {name: "Cảng xếp hàng (POL): NORFOLK"});
    const delivery = panel.getAllByRole("row", {name: "Nơi giao hàng (Port of Delivery): HO CHI MINH CITY"});
    expect(panel.getAllByRole("heading", {name: "Tuyến vận chuyển của bảng kê"})).toHaveLength(2);
    for (let i = 0; i < loading.length; i += 1) {
      const container = loading[i].previousElementSibling!;
      expect(container.getAttribute("aria-label")).toBe(`Số container: TXGU410110${3 + i}`);
      expect(container.previousElementSibling?.previousElementSibling?.getAttribute("aria-label")).toBe("Tổng số bó: 14");
      expect(loading[i].nextElementSibling).toBe(delivery[i]);
    }
    fireEvent.click(delivery[1]);
    expect(await screen.findByText(/Đang đánh dấu: Nơi giao hàng \(Port of Delivery\) · trang 4/)).toBeTruthy();
  });

  it("switches to the final template and back to the extracted values", async () => {
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Mẫu tờ khai cuối" }));

    const templatePanel = (await screen.findByRole("heading", { name: "Mẫu tờ khai cuối" })).closest("section");
    expect(templatePanel).toBeTruthy();
    expect(await within(templatePanel as HTMLElement).findByText("Số tờ khai")).toBeTruthy();
    expect(await within(templatePanel as HTMLElement).findByText("108299395961")).toBeTruthy();
    expect(within(templatePanel as HTMLElement).getByRole("link", { name: "Mở tệp mẫu" }).getAttribute("href")).toBe(
      "/api/v1/templates/tokhai_import_v1/file",
    );
    expect(templatePreview).toHaveBeenCalledWith(1, "tokhai_import_v1");

    fireEvent.click(within(templatePanel as HTMLElement).getByRole("button", { name: "← Giá trị trích xuất" }));
    expect(await screen.findByRole("region", { name: "Giá trị trích xuất" })).toBeTruthy();
  });

  it("switches the template sheet when a tab is chosen", async () => {
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Mẫu tờ khai cuối" }));

    const tabs = await screen.findByRole("tablist", { name: "Chọn sheet mẫu" });
    const hangTab = within(tabs).getByRole("tab", { name: "HANG" });
    fireEvent.click(hangTab);

    expect(await screen.findByText("85176210")).toBeTruthy();
    expect(hangTab.getAttribute("aria-selected")).toBe("true");
  });

  it("exposes an adjustable split separator with keyboard controls", async () => {
    renderPage();

    const separator = await screen.findByRole("separator", { name: "Điều chỉnh độ rộng khung" });
    expect(separator.getAttribute("aria-valuenow")).toBe("50");

    fireEvent.keyDown(separator, { key: "End" });
    await waitFor(() => expect(separator.getAttribute("aria-valuenow")).toBe("85"));

    fireEvent.keyDown(separator, { key: "Home" });
    await waitFor(() => expect(separator.getAttribute("aria-valuenow")).toBe("15"));

    fireEvent.keyDown(separator, { key: "ArrowRight" });
    await waitFor(() => expect(separator.getAttribute("aria-valuenow")).toBe("17"));
  });

  it("shows the spreadsheet viewer for an Excel source document", async () => {
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "to-khai.xlsx" }));

    expect(await screen.findByText("A1")).toBeTruthy();
    expect(documentGrid).toHaveBeenCalledWith(11);
  });

  it("switches to the cross-check pane", async () => {
    vi.mocked(api.getConsistency).mockResolvedValue({
      run: { id: 1, status: "DONE", error: null, finding_count: 0, created_at: "2026-11-23T08:00:00Z" },
      stale: false,
      findings: [],
      counts: { error: 0, warning: 0 },
    });
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Kiểm tra chéo" }));
    expect(await screen.findByText("Chưa có dữ liệu đủ điều kiện đối chiếu")).toBeTruthy();
    expect(api.getConsistency).toHaveBeenCalledWith(1);
  });

  it("flags missing required documents, ignored duplicates and business mismatches", async () => {
    const invoice: ReadinessCriterion = {
      key: "document.invoice", group: "Chứng từ", label: "Hóa đơn thương mại hoặc chứng từ tương đương",
      method: "Chứng từ", required: true, status: "MISSING", status_label: "Thiếu", value: null,
      sources: [], document_sources: [], basis: "", basis_url: "", comparison: "", finding_ids: [],
      editable: true, document: "STANDARD", decision: null, reason: null,
    };
    const report: ConsistencyReport = {
      run: null, stale: false, counts: { error: 1, warning: 0 },
      findings: [{
        id: 10, category: "weight", title: "Tổng khối lượng không khớp",
        explanation: "Hai chứng từ cùng phạm vi ghi tổng khác nhau.", severity: "ERROR",
        dismissed: false, dismiss_note: null, values: [],
      }],
      readiness: {
        ready: false, snapshot: "test", check_current: true, scope_issue: null,
        criteria: [invoice, { ...invoice, key: "document.origin", label: "C/O", required: false, document: "CONDITIONAL" }],
        missing: 1, verify: 0, blocking_findings: [10],
      },
    };
    getShipment.mockResolvedValue({
      ...shipment, document_duplicates: {
        ignored_uploads: [{ document_id: 10, filename: "packing-copy.pdf", existing_filename: "packing-list.pdf" }],
        possible_versions: [],
      },
    });
    vi.mocked(api.getConsistency).mockResolvedValue(report);
    const first = renderPage();
    const alerts = (await screen.findByText("Cảnh báo hồ sơ chứng từ")).closest("details")!;
    fireEvent.click(alerts.querySelector("summary")!);
    expect(await within(alerts).findByText(invoice.label)).toBeTruthy();
    expect(within(alerts).getByText(/packing-copy.pdf trùng nội dung/)).toBeTruthy();
    expect(within(alerts).getByText(/Tổng khối lượng không khớp/)).toBeTruthy();
    expect(within(alerts).queryByText("C/O")).toBeNull();
    first.unmount();

    const { document } = extractions.documents[0];
    getExtractions.mockResolvedValue({
      ...extractions, documents: [{ ...extractions.documents[0], document: { ...document, status: "FAILED" } }],
    });
    renderPage();
    const failed = (await screen.findByText("Cảnh báo hồ sơ chứng từ")).closest("details")!;
    expect(within(failed).getByText(/Tệp xử lý thất bại/)).toBeTruthy();
    expect(within(failed).queryByText(invoice.label)).toBeNull();
  });
});

describe("ReviewPage — template values and evidence", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getExtractions.mockResolvedValue(extractions);
    getShipment.mockResolvedValue(shipment);
    listTemplates.mockResolvedValue([
      {
        version: "tokhai_import_v1",
        name: "Tờ khai hải quan nhập khẩu (TKN / HANG)",
        sheets: ["TKN", "HANG"],
        file_code_prefix: "TOKHAI",
      },
    ]);
    documentGrid.mockResolvedValue({
      sheets: [
        {
          name: "TKN",
          rows: [
            [null, null, null, null],
            [null, null, null, null],
            [null, null, null, null],
            [null, null, null, null, "108299395961"],
          ],
          merges: [],
        },
      ],
    });
    templatePreview.mockResolvedValue({
      version: "tokhai_import_v1",
      name: "Tờ khai hải quan nhập khẩu",
      has_data: true,
      sheets: [{ name: "TKN", rows: [[null, "Số tờ khai"]], merges: [] }],
      cells: {
        TKN: {
          A1: {
            field: "declaration.declaration_no",
            value: "108299395961",
            evidence: {
              document_id: 11,
              filename: "to-khai.xlsx",
              page: null,
              bbox: null,
              cell_ref: "TKN!E4",
              provenance_type: "CELL",
              review_status: "CONFIRMED",
              critical: true,
              label_vi: "Số tờ khai",
            },
          },
          B1: {
            field: "declaration.registered_at",
            value: "02/06/2026",
            evidence: null,
          },
        },
      },
    });
  });

  it("highlights the evidence cell in the left panel when a filled value is clicked", async () => {
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Mẫu tờ khai cuối" }));
    const value = await screen.findByRole("button", { name: /108299395961/ });
    fireEvent.click(value);

    // The source document switches to the evidence's document (the Excel one).
    expect(await screen.findByText("Đang đánh dấu: Số tờ khai · TKN!E4")).toBeTruthy();
    expect(await screen.findByTestId("excel-highlight")).toBeTruthy();
    expect(documentGrid).toHaveBeenCalledWith(11);
  });

  it("shows a notice when a value has no stored evidence", async () => {
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Mẫu tờ khai cuối" }));
    const value = await screen.findByRole("button", { name: /02\/06\/2026/ });
    fireEvent.click(value);

    expect(await screen.findByText(/Không có chứng cứ để đánh dấu/)).toBeTruthy();
    expect(screen.queryByTestId("excel-highlight")).toBeNull();
  });
});

describe("ReviewPage — merged cells and drag", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getExtractions.mockResolvedValue(extractions);
    getShipment.mockResolvedValue(shipment);
    listTemplates.mockResolvedValue([
      { version: "tokhai_import_v1", name: "Tờ khai", sheets: ["TKN"], file_code_prefix: "TOKHAI" },
    ]);
    documentGrid.mockResolvedValue({ sheets: [{ name: "Sheet1", rows: [["A1"]], merges: [] }] });
    templatePreview.mockResolvedValue({
      version: "tokhai_import_v1",
      name: "Tờ khai",
      has_data: true,
      sheets: [
        {
          name: "TKN",
          // A1:B5 merges past the last row: the span must clamp to the rows that exist.
          rows: [
            ["Tờ khai", null],
            ["Số tờ khai", "108299395961"],
          ],
          merges: ["A1:B5"],
        },
      ],
      cells: {
        TKN: {
          B2: {
            field: "declaration.declaration_no",
            value: "108299395961",
            evidence: null,
          },
        },
      },
    });
  });

  it("clamps merged spans to the rendered rows and keeps the anchor value", async () => {
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Mẫu tờ khai cuối" }));
    const anchor = await screen.findByRole("cell", { name: "Tờ khai" });
    expect(anchor.getAttribute("rowspan")).toBe("2");
    expect(anchor.getAttribute("colspan")).toBe("2");
    // B1 is covered by the merge and must not be rendered as its own cell.
    expect(screen.queryByRole("cell", { name: "" })).toBeNull();
  });

  it("resizes with pointer drag and clamps to the min/max ratio", async () => {
    renderPage();

    const separator = await screen.findByRole("separator", { name: "Điều chỉnh độ rộng khung" });
    const container = separator.parentElement as HTMLElement;
    Object.defineProperty(container, "getBoundingClientRect", {
      value: () => ({ left: 0, width: 1000, top: 0, height: 600, right: 1000, bottom: 600, x: 0, y: 0, toJSON: () => ({}) }),
    });

    fireEvent.pointerDown(separator, { pointerId: 1, clientX: 420 });
    fireEvent.pointerMove(separator, { pointerId: 1, clientX: 600 });
    expect(separator.getAttribute("aria-valuenow")).toBe("60");

    fireEvent.pointerMove(separator, { pointerId: 1, clientX: 990 });
    expect(separator.getAttribute("aria-valuenow")).toBe("85");

    fireEvent.pointerMove(separator, { pointerId: 1, clientX: 10 });
    expect(separator.getAttribute("aria-valuenow")).toBe("15");

    fireEvent.pointerUp(separator, { pointerId: 1 });
    fireEvent.pointerMove(separator, { pointerId: 1, clientX: 500 });
    expect(separator.getAttribute("aria-valuenow")).toBe("15");
  });
});
