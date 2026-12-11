import type {
  ConsistencyReport,
  DocumentSummary,
  ExportSummary,
  ExtractionsResponse,
  FieldRow,
  GridResponse,
  JobStatus,
  PartyRow,
  ReadinessReview,
  SavedDeclarationComparison,
  ShipmentDetail,
  ShipmentProgress,
  ShipmentSummary,
  TemplatePreviewResponse,
  VerifyPreviewResponse,
} from "./types";

const BASE = "/api/v1";
export const SESSION_EXPIRED_EVENT = "importdoc:session-expired";

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export interface AccessSession {
  required: boolean;
  configured: boolean;
  authenticated: boolean;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: init?.body instanceof FormData ? undefined : { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    if (res.status === 401 && !path.startsWith("/access/")) {
      window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
    }
    let message = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      message = body.detail || body.error || message;
    } catch {
      /* keep default */
    }
    throw new ApiError(res.status, message);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  accessSession: () => request<AccessSession>("/access/session", { cache: "no-store" }),
  login: (code: string) => request<{ authenticated: boolean }>("/access/login", {
    method: "POST",
    body: JSON.stringify({ code }),
  }),
  logout: () => request<void>("/access/logout", { method: "POST" }),
  listShipments: (params: { q?: string; status?: string } = {}) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.status) qs.set("status", params.status);
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<ShipmentSummary[]>(`/shipments${suffix}`);
  },
  deleteShipment: (id: number) => request<void>(`/shipments/${id}`, { method: "DELETE" }),
  getShipment: (id: number) => request<ShipmentDetail>(`/shipments/${id}`),
  createShipment: (body: { code: string; customer_name?: string }) =>
    request<{ id: number; code: string; status: string }>("/shipments", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  uploadDocuments: (shipmentId: number, files: File[]) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    return request<{ documents: { filename: string; status: string; document_id?: number; error?: string }[] }>(
      `/shipments/${shipmentId}/documents`,
      { method: "POST", body: form },
    );
  },
  deleteUploadedDocument: (shipmentId: number, documentId: number) =>
    request<void>(`/shipments/${shipmentId}/documents/${documentId}`, { method: "DELETE" }),
  process: (shipmentId: number, documentIds?: number[], force = false) =>
    request<{ job_id: number; status: string; reused?: boolean }>(`/shipments/${shipmentId}/process`, {
      method: "POST",
      body: JSON.stringify({ ...(documentIds ? { document_ids: documentIds } : {}), force }),
    }),
  getJob: (id: number) => request<JobStatus>(`/jobs/${id}`),
  getProgress: (shipmentId: number) => request<ShipmentProgress>(`/shipments/${shipmentId}/progress`),
  getExtractions: (shipmentId: number) => request<ExtractionsResponse>(`/shipments/${shipmentId}/extractions`),
  verifyPreview: (shipmentId: number) =>
    request<VerifyPreviewResponse>(`/shipments/${shipmentId}/verify-preview`),
  getDeclarationComparison: (shipmentId: number) =>
    request<SavedDeclarationComparison | null>(`/shipments/${shipmentId}/compare-declaration`),
  saveDeclarationComparison: (shipmentId: number, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<SavedDeclarationComparison>(`/shipments/${shipmentId}/compare-declaration`, {
      method: "PUT",
      body: form,
    });
  },
  compareDeclaration: (shipmentId: number, uploadId: string) =>
    request<SavedDeclarationComparison>(`/shipments/${shipmentId}/compare-declaration/${uploadId}`, { method: "POST" }),
  deleteDeclarationComparison: (shipmentId: number, uploadId: string) =>
    request<void>(`/shipments/${shipmentId}/compare-declaration/${uploadId}`, { method: "DELETE" }),
  getConsistency: (shipmentId: number) => request<ConsistencyReport>(`/shipments/${shipmentId}/consistency`),
  runConsistency: (shipmentId: number) =>
    request<ConsistencyReport>(`/shipments/${shipmentId}/consistency/run`, { method: "POST" }),
  reviewReadiness: (shipmentId: number, review: ReadinessReview) =>
    request<ConsistencyReport>(`/shipments/${shipmentId}/consistency/readiness`, {
      method: "PUT", body: JSON.stringify(review),
    }),
  readinessFileUrl: (shipmentId: number) => `${BASE}/shipments/${shipmentId}/consistency/readiness.xlsx`,
  setBundleScope: (shipmentId: number, documentId: number, sameLot: boolean) =>
    request<ConsistencyReport>(`/shipments/${shipmentId}/consistency/bundles/${documentId}`, {
      method: "PUT",
      body: JSON.stringify({ same_lot: sameLot }),
    }),
  dismissFinding: (findingId: number, note?: string) =>
    request<ConsistencyReport>(`/consistency-findings/${findingId}/dismiss`, {
      method: "POST",
      body: JSON.stringify({ note: note ?? null }),
    }),
  getParties: (shipmentId: number) => request<PartyRow[]>(`/shipments/${shipmentId}/parties`),
  patchField: (shipmentId: number, fieldId: number, value: string, reason?: string) =>
    request<FieldRow>(`/shipments/${shipmentId}/fields/${fieldId}`, {
      method: "PATCH",
      body: JSON.stringify({ value, reason }),
    }),
  confirmField: (shipmentId: number, fieldId: number) =>
    request<FieldRow>(`/shipments/${shipmentId}/fields/${fieldId}/confirm`, { method: "POST" }),
  fieldHistory: (shipmentId: number, fieldId: number) =>
    request<{ id: number; old_value: string | null; new_value: string | null; reason: string | null; created_at: string }[]>(
      `/shipments/${shipmentId}/fields/${fieldId}/history`,
    ),
  reclassify: (documentId: number, docType: string) =>
    request<{ id: number; doc_type: string; status: string }>(`/documents/${documentId}/reclassify`, {
      method: "POST",
      body: JSON.stringify({ doc_type: docType }),
    }),
  resolveDuplicate: (documentId: number, keepThis: boolean, note?: string) =>
    request<{ id: number; status: string }>(`/documents/${documentId}/resolve-duplicate`, {
      method: "POST",
      body: JSON.stringify({ keep_this: keepThis, note }),
    }),
  documentGrid: (documentId: number) => request<GridResponse>(`/documents/${documentId}/grid`),
  documentFileUrl: (documentId: number) => `${BASE}/documents/${documentId}/file`,
  listExports: (shipmentId: number) => request<ExportSummary[]>(`/shipments/${shipmentId}/exports`),
  createExport: (shipmentId: number, templateVersion = "uandi_import_v1") =>
    request<{ id: number; mode: string; filled: number; missing: string[]; warnings: string[]; filename: string }>(
      `/shipments/${shipmentId}/exports`,
      { method: "POST", body: JSON.stringify({ template_version: templateVersion }) },
    ),
  exportDownloadUrl: (exportId: number) => `${BASE}/exports/${exportId}/download`,
  exportReportUrl: (exportId: number) => `${BASE}/exports/${exportId}/report`,
  listTemplates: () =>
    request<{ version: string; name: string; sheets: string[]; file_code_prefix: string }[]>("/templates"),
  templateGrid: (version: string) => request<GridResponse>(`/templates/${version}/grid`),
  templateFileUrl: (version: string) => `${BASE}/templates/${version}/file`,
  templatePreview: (shipmentId: number, version: string) =>
    request<TemplatePreviewResponse>(
      `/shipments/${shipmentId}/template-preview?version=${encodeURIComponent(version)}`,
    ),
};

export type { DocumentSummary };
