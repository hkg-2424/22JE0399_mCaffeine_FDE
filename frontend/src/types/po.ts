export type POStatus = "DRAFT" | "SUBMITTED" | "APPROVED" | "REJECTED";

export interface User {
  id: number;
  username: string;
  full_name?: string | null;
  email: string | null;
  is_creator: boolean;
  is_approver: boolean;
  is_admin: boolean;
  is_active: boolean;
  roles: string[];
  protected?: boolean;
  created_at?: string | null;
  created_at_ist?: string;
}

export interface AccessRequestRecord {
  id: number;
  full_name: string;
  username: string;
  reason: string | null;
  status: "PENDING" | "APPROVED" | "REJECTED";
  assigned_role: string | null;
  reviewed_by_username: string | null;
  review_remark: string | null;
  created_at: string | null;
  created_at_ist: string;
  reviewed_at: string | null;
  reviewed_at_ist: string;
}

export interface AdminAuditRecord {
  id: number;
  actor_id: number;
  actor_username: string | null;
  action: string;
  target_user_id: number | null;
  target_username: string | null;
  access_request_id: number | null;
  target_po_id: number | null;
  details: string | null;
  remark: string | null;
  server_timestamp: string | null;
  server_timestamp_ist: string;
}

export interface AdminPOOverviewItem {
  id: number;
  po_number: string | null;
  po_date_display: string;
  vendor_name: string | null;
  document_total_formatted: string;
  status: POStatus;
  is_deleted: boolean;
  creator_username: string | null;
  extraction_method: string;
  updated_at_ist: string;
}

export interface AdminOverviewResponse {
  counts: {
    pending_requests: number;
    approved_requests: number;
    rejected_requests: number;
    active_employees: number;
    deactivated_employees: number;
  };
  access_requests: AccessRequestRecord[];
  employees: User[];
  audit_history: AdminAuditRecord[];
  po_overview: AdminPOOverviewItem[];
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
  can_delete?: boolean;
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
  has_cached_ocr?: boolean;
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
