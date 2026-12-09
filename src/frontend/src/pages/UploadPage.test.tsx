import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { DocumentSummary, ShipmentSummary } from "../api/types";
import ShipmentsPage from "./ShipmentsPage";
import UploadPage from "./UploadPage";

vi.mock("../api/client", () => ({
  api: {
    listShipments: vi.fn(),
    getShipment: vi.fn(),
    uploadDocuments: vi.fn(),
    deleteUploadedDocument: vi.fn(),
    process: vi.fn(),
  },
}));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function document(id: number, filename: string, status: string): DocumentSummary {
  return {
    id, filename, status, doc_type: null, doc_type_source: null, classification_confidence: null,
    page_count: 1, has_text_layer: true, duplicate_of_id: null, version_note: null,
    error: null, created_at: "2026-12-01T01:00:00Z",
  };
}

it("removes a mistaken upload and queues only the pending document that was kept", async () => {
  const shipment: ShipmentSummary = {
    id: 24, code: "FCL-024", customer_name: null, status: "EXPORTED", created_at: "2026-12-01T01:00:00Z",
    document_count: 1, extracted_count: 1, failed_count: 0, critical_unreviewed: 0,
  };
  const existing = document(10, "hoa-don.pdf", "EXTRACTED");
  const added = document(11, "phieu-dong-goi.pdf", "UPLOADED");
  const wrong = document(12, "gui-nham.pdf", "UPLOADED");
  vi.mocked(api.listShipments).mockResolvedValue([shipment, { ...shipment, id: 25, code: "FCL-025" }]);
  vi.mocked(api.getShipment)
    .mockResolvedValueOnce({ ...shipment, documents: [existing] })
    .mockResolvedValueOnce({ ...shipment, document_count: 3, documents: [existing, added, wrong] })
    .mockResolvedValue({ ...shipment, document_count: 2, documents: [existing, added] });
  vi.mocked(api.uploadDocuments).mockResolvedValue({
    documents: [added, wrong].map((item) => ({ filename: item.filename, status: item.status, document_id: item.id })),
  });
  vi.mocked(api.deleteUploadedDocument).mockResolvedValue(undefined);
  const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValue(true);
  vi.mocked(api.process).mockResolvedValue({ job_id: 4, status: "PENDING" });
  const cache = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const { container } = render(
    <QueryClientProvider client={cache}>
      <MemoryRouter>
        <Routes>
          <Route path="/" element={<ShipmentsPage />} />
          <Route path="/shipments/:id/upload" element={<UploadPage />} />
          <Route path="/shipments/:id/processing" element={<p>Đang xử lý tệp</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );

  fireEvent.click(await screen.findByRole("link", { name: "Bổ sung tệp cho lô FCL-024" }));
  await screen.findByText(existing.filename);
  const processButton = screen.getByRole<HTMLButtonElement>("button", { name: "Xử lý tệp bổ sung" });
  expect(processButton.disabled).toBe(true);

  const file = new File(["example"], added.filename, { type: "application/pdf" });
  const wrongFile = new File(["wrong"], wrong.filename, { type: "application/pdf" });
  fireEvent.change(container.querySelector('input[type="file"]')!, { target: { files: [file, wrongFile] } });
  await screen.findByText("3 chứng từ");
  const deleteButton = screen.getAllByRole("button", { name: `Xóa tệp ${wrong.filename}` })[0];
  fireEvent.click(deleteButton);
  expect(api.deleteUploadedDocument).not.toHaveBeenCalled();
  fireEvent.click(deleteButton);
  await screen.findByText("2 chứng từ");
  expect(confirm).toHaveBeenCalledWith(`Xóa tệp “${wrong.filename}” khỏi lô hàng?`);
  expect(api.deleteUploadedDocument).toHaveBeenCalledWith(24, wrong.id);
  expect(screen.queryByText(wrong.filename)).toBeNull();
  expect(api.uploadDocuments).toHaveBeenCalledWith(24, [file, wrongFile]);
  expect(screen.getByText(existing.filename)).toBeTruthy();
  fireEvent.click(processButton);

  await screen.findByText("Đang xử lý tệp");
  expect(api.process).toHaveBeenCalledWith(24, [added.id], false);
});
