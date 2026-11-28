export type POStatus = "DRAFT" | "SUBMITTED" | "APPROVED" | "REJECTED";

export interface User {
  id: number;
  username: string;
  email: string | null;
  is_creator: boolean;
  is_approver: boolean;
  roles: string[];
}

export interface LineItem {
  id?: number;
  position: number;
  sku: string | null;
  description: string;
  quantity: string;
  unit_price_paise: number;
  unit_price_inr: string;
  line_total_paise: number;
  line_total_inr: string;
}

export interface LineValidationResult {
  position: number;
  valid: boolean;
  errors: string[];
  computed_line_total_inr: string | null;
  printed_line_total_inr: string | null;
}

export interface ValidationReport {
  is_valid: boolean;
  can_submit: boolean;
  field_errors: Record<string, string>;
  general_errors: string[];
  line_results: LineValidationResult[];
  printed_total_paise: number | null;
  printed_total_inr: string | null;
  calculated_total_paise: number | null;
  calculated_total_inr: string | null;
  discrepancy_paise: number | null;
  discrepancy_inr: string | null;
  line_items_checked: boolean;
  totals_match: boolean | null;
  duplicate_detected: boolean;
  summary_label: string;
}

export interface ActionHistoryEntry {
  id: number;
  action: "SUBMIT" | "APPROVE" | "REJECT" | "RESUBMIT";
  actor_id: number;
  actor_username: string | null;
  remark: string | null;
  server_timestamp: string | null;
  server_timestamp_ist: string;
}

export interface ExtractedJSONItem {
  sku: string | null;
  item_name: string;
  count: number | null;
  unit_price: number | null;
  line_total: number | null;
}

export interface ExtractedJSONPayload {
  po_number: string | null;
  po_date: string | null;
  vendor_name: string | null;
  document_total: number | null;
  line_items: ExtractedJSONItem[];
}

export interface POPermissions {
  can_edit: boolean;
  can_submit: boolean;
  can_approve: boolean;
  can_reject: boolean;
  self_approval_blocked: boolean;
}

export interface PurchaseOrder {
  id: number;
  po_number: string | null;
  po_date: string | null;
  po_date_display: string;
  vendor_name: string | null;
  document_total_paise: number | null;
  document_total_inr: string | null;
  document_total_formatted: string;
  status: POStatus;
  creator_id: number;
  creator_username: string | null;
  original_filename: string | null;
  has_pdf: boolean;
  extraction_method: string;
  extraction_method_label?: string;
  ocr_configured?: boolean;
  extracted_json?: ExtractedJSONPayload;
  ocr_json?: ExtractedJSONPayload;
  created_at: string | null;
  updated_at: string | null;
  updated_at_ist?: string;
  notice?: string;
  line_items: LineItem[];
  validation: ValidationReport;
  action_history: ActionHistoryEntry[];
  permissions: POPermissions;
}

export interface DashboardResponse {
  my_pos: PurchaseOrder[];
  approval_queue: PurchaseOrder[];
  decided_pos: PurchaseOrder[];
  status_counts: Record<POStatus, number>;
}
