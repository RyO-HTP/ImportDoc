const documentTypes: Record<string, string> = {
  COMMERCIAL_INVOICE: "Hóa đơn thương mại (Invoice)",
  PACKING_LIST: "Phiếu đóng gói (Packing List)",
  SALES_CONTRACT_PO: "Hợp đồng / Đơn đặt hàng",
  TRANSPORT_DOCUMENT: "Vận đơn đường biển (B/L)",
  AIR_WAYBILL: "Vận đơn hàng không (AWB)",
  ARRIVAL_NOTICE: "Giấy báo hàng đến",
  CARGO_MANIFEST: "Bản khai hàng hóa (Manifest)",
  DELIVERY_ORDER: "Lệnh giao hàng (D/O)",
  CERTIFICATE_OF_ORIGIN: "Giấy chứng nhận xuất xứ (C/O)",
  CUSTOMS_DECLARATION_SCAN: "Tờ khai nhập khẩu",
  CUSTOMS_DECLARATION: "Tờ khai nhập khẩu",
  EXPORT_DECLARATION: "Tờ khai xuất khẩu",
  IMPORT_LICENSE: "Giấy phép nhập khẩu",
  QUALITY_CERTIFICATE: "Giấy chứng nhận chất lượng (C/Q)",
  FUMIGATION_CERTIFICATE: "Chứng thư hun trùng",
  SAFETY_DATA_SHEET: "Phiếu an toàn hóa chất (MSDS)",
  SPECIALIZED_CERTIFICATE: "Chứng từ chuyên ngành",
  PHYTOSANITARY_CERTIFICATE: "Chứng thư kiểm dịch thực vật",
  LETTER_OF_CREDIT: "Tín dụng thư (L/C)",
  PAYMENT_PROOF: "Chứng từ thanh toán",
  INSURANCE_POLICY: "Chứng từ bảo hiểm",
  SERVICE_CONTRACT: "Hợp đồng dịch vụ",
  OTHER: "Chưa xác định loại",
  UNKNOWN: "Chưa xác định loại",
};

export function documentTypeLabel(type?: string | null): string {
  return type ? documentTypes[type] ?? type : documentTypes.UNKNOWN;
}

export const documentTypeOptions = Object.entries(documentTypes).flatMap(([value, label]) =>
  value === "UNKNOWN" || value === "CUSTOMS_DECLARATION" ? [] : [{ value, label }],
);
