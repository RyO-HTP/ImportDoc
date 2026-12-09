export type ShipmentStatus = "DRAFT" | "PROCESSING" | "NEEDS_REVIEW" | "READY_TO_EXPORT" | "EXPORTED";

export interface ShipmentSummary {
  id: number;
  code: string;
  customer_name: string | null;
  status: ShipmentStatus;
  created_at: string;
  document_count: number;
  extracted_count: number;
  failed_count: number;
  critical_unreviewed: number;
}

export interface DocumentSummary {
  id: number;
  filename: string;
  doc_type: string | null;
  doc_type_source: string | null;
  classification_confidence: number | null;
  status: string;
  page_count: number;
  has_text_layer: boolean;
  duplicate_of_id: number | null;
  version_note: string | null;
  same_lot_confirmed?: boolean;
  error: string | null;
  created_at: string;
  pages?: { page: number; doc_type: string; title: string | null; confidence?: number | null }[];
}

export interface ShipmentDetail extends ShipmentSummary {
  documents: DocumentSummary[];
  document_duplicates?: {
    ignored_uploads: DocumentDuplicate[];
    possible_versions: DocumentDuplicate[];
  };
}

export interface DocumentDuplicate {
  document_id: number;
  filename: string;
  existing_filename: string;
}

export type ProcessingStage =
  | "PARSING"
  | "CLASSIFYING"
  | "EXTRACTING"
  | "PERSISTING"
  | "FINALIZING"
  | null;

export interface JobProgress {
  document_total: number;
  document_done: number;
  current_document_id: number | null;
  current_stage: ProcessingStage;
  document_stages: Record<string, string>;
  stages: string[];
  final_stage: string;
}

export interface JobStatus {
  id: number;
  status: string;
  error: string | null;
  attempts: number;
  progress: JobProgress;
}

export interface ShipmentProgress {
  shipment_status: ShipmentStatus;
  job: JobStatus | null;
}

export interface VerifyRow {
  field_key: string;
  label_vi: string;
  value: string | null;
  unit: string | null;
  page: number | null;
  cell_ref: string | null;
  bbox: number[] | null;
  provenance_type: string;
  review_status: string;
  critical: boolean;
}

export interface VerifyDocument {
  id: number;
  filename: string;
  doc_type: string | null;
  status: string;
  error: string | null;
  page_count: number;
  has_text_layer: boolean;
  pages?: DocumentSummary["pages"];
  fields: VerifyRow[];
}

export interface VerifyPreviewResponse {
  shipment: { id: number; code: string; status: ShipmentStatus };
  documents: VerifyDocument[];
  field_count: number;
  critical_open: number;
  rows: (VerifyRow & { filename: string; doc_type: string | null; provenance: string })[];
}

export interface FieldRow {
  id: number;
  document_id: number;
  line_item_id: number | null;
  field_key: string;
  label_vi: string;
  raw_value: string | null;
  normalized_value: string | null;
  unit: string | null;
  page: number | null;
  bbox: number[] | null;
  cell_ref: string | null;
  confidence: number | null;
  provenance_type: "TEXT_LAYER" | "IMAGE" | "CELL";
  grounding_verified: boolean;
  review_status: "UNREVIEWED" | "CONFIRMED" | "EDITED" | "NEEDS_REVIEW";
  critical: boolean;
  source_row_index?: number | null;
  section_id?: number | null;
  section_type?: string | null;
}

export interface LineItemRow {
  id: number;
  seq: number;
  description: string | null;
  raw_description: string | null;
  spec: string | null;
  quantity: string | null;
  unit: string | null;
  unit_price: string | null;
  amount: string | null;
  fields: FieldRow[];
}

export interface DocumentExtraction {
  document: DocumentSummary;
  sections?: DocumentSection[];
  table_headings?: { page: number; title: string; bbox: number[] }[];
  printed_hs_codes?: { value: string; page: number; bbox: number[] }[];
  fields: FieldRow[];
  line_items: LineItemRow[];
}

export interface DocumentSection {
  id: number;
  doc_type: string;
  title: string | null;
  page_start: number;
  page_end: number;
}

export interface ExtractionsResponse {
  shipment_id: number;
  documents: DocumentExtraction[];
}

export interface PartyRow {
  id: number;
  raw_name: string;
  canonical_name: string | null;
  roles: string[];
  documents: { document_id: number; filename: string | null; role: string }[];
}

export interface GridSheet {
  name: string;
  rows: unknown[][];
  merges?: string[];
}

export interface GridResponse {
  sheets: GridSheet[];
}

export interface TemplateEvidence {
  document_id: number;
  filename: string;
  page: number | null;
  bbox: number[] | null;
  cell_ref: string | null;
  provenance_type: "TEXT_LAYER" | "IMAGE" | "CELL";
  review_status: string;
  critical: boolean;
  label_vi: string;
}

export interface TemplateCell {
  field: string;
  value: string;
  evidence: TemplateEvidence | null;
}

export interface TemplatePreviewResponse {
  version: string;
  name: string;
  has_data: boolean;
  sheets: GridSheet[];
  cells: Record<string, Record<string, TemplateCell>>;
}

export interface ExportSummary {
  id: number;
  mode: "DRAFT" | "FINAL";
  template_version: string;
  status: string;
  created_at: string;
  filename: string | null;
  warnings: string[];
}

export interface ConsistencyValue {
  field_id: number;
  document_id: number;
  filename: string;
  doc_type: string | null;
  page: number | null;
  bbox: number[] | null;
  cell_ref: string | null;
  field_key: string;
  label?: string;
  value: string | null;
  raw_value?: string | null;
  normalized_value?: string | null;
  confidence?: number | null;
  source_id?: string;
  trusted?: boolean;
  line?: number | null;
}

export type ConsistencyStatus = "MATCH" | "MISMATCH" | "MISSING" | "VERIFY" | "NOT_APPLICABLE";
export type ConsistencySeverity = "ERROR" | "WARNING" | "INFO";

export interface ConsistencySource {
  id: string;
  document_id: number;
  section_id: number | null;
  filename: string;
  doc_type: string;
  page: number | null;
  page_end?: number | null;
  title?: string | null;
  same_lot_confirmed?: boolean;
  status: string;
}

export interface ConsistencyGroup {
  id: string;
  status: "LINKED" | "UNLINKED";
  documents: ConsistencySource[];
  links: { left: string; right: string; signals: string[] }[];
}

export interface ConsistencyRule {
  field_key: string;
  label: string;
  basis: string;
  document_types: string[];
  mismatch_risk: ConsistencySeverity;
  expected_on: string[];
}

export interface ConsistencyFinding {
  id: number;
  severity: ConsistencySeverity;
  category: string;
  title: string;
  explanation: string;
  dismissed: boolean;
  dismiss_note: string | null;
  values: ConsistencyValue[];
  status?: ConsistencyStatus;
  field_key?: string;
  recommendation?: string;
  subject?: string | null;
  group_id?: string | null;
  sources?: ConsistencySource[];
  calculated_value?: string | null;
  comparison_values?: Record<string, string> | null;
  scope?: "INTERNAL" | "WITHIN_FILE" | "ACROSS_FILES";
}

export interface ConsistencyRunInfo {
  id: number;
  status: "DONE" | "FAILED";
  error: string | null;
  finding_count: number;
  created_at: string | null;
}

export interface ConsistencyReport {
  run: ConsistencyRunInfo | null;
  /** Documents or values changed since the last run: findings may be out of date. */
  stale: boolean;
  findings: ConsistencyFinding[];
  counts: { error: number; warning: number };
  status_counts?: Partial<Record<ConsistencyStatus, number>>;
  groups?: ConsistencyGroup[];
  matrix?: ConsistencyRule[];
  readiness?: CustomsReadiness;
}

export type ReadinessDecision = "CONFIRM" | "REQUIRE" | "NOT_APPLICABLE" | "REOPEN";
export type ReadinessStatus = "COMPLETE" | "VERIFY" | "MISSING" | "NOT_APPLICABLE" | "CUSTOMS_AUTO";

export interface ReadinessCriterion {
  key: string;
  group: string;
  label: string;
  method: string;
  required: boolean;
  status: ReadinessStatus;
  status_label: string;
  value: string | null;
  sources: ConsistencyValue[];
  document_sources: ConsistencySource[];
  basis: string;
  basis_url: string;
  comparison: string;
  finding_ids: number[];
  editable: boolean;
  document: "STANDARD" | "CONDITIONAL" | null;
  decision: ReadinessDecision | null;
  reason: string | null;
}

export interface CustomsReadiness {
  blocking_findings?: number[];
  ready: boolean;
  snapshot: string;
  check_current: boolean;
  scope_issue: string | null;
  scope_ambiguous?: boolean;
  criteria: ReadinessCriterion[];
  missing: number;
  verify: number;
}

export interface ReadinessReview {
  key: string;
  snapshot: string;
  decision: ReadinessDecision;
  value?: string;
  reason: string;
}
interface DeclarationComparisonRow {
  label: string;
  shipment_value: string;
  shipment_source?: string | null;
  declaration_value: string;
  page: number | null;
  cell_ref: string | null;
}

export interface DeclarationComparison {
  filename: string;
  compared: number;
  matched: number;
  mismatched: number;
  skipped: number;
  skip_details?: {
    label: string;
    reason: string;
    shipment_value?: string | null;
    declaration_value?: string | null;
    cell_ref?: string | null;
    page?: number | null;
  }[];
  review_count?: number;
  needs_review?: (DeclarationComparisonRow & { reason: string })[];
  matches: (DeclarationComparisonRow & { reason?: string })[];
  differences: (DeclarationComparisonRow & { reason: string })[];
}

export interface SavedDeclarationComparison {
  upload_id: string;
  filename: string;
  result: DeclarationComparison | null;
}
