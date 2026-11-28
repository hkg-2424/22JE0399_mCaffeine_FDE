import type {
  AccessRequestRecord,
  AdminOverviewResponse,
  DashboardResponse,
  PurchaseOrder,
  User,
} from "@/types/po";

export class ApiError extends Error {
  status: number;
  data: Record<string, unknown> | null;

  constructor(message: string, status: number, data: Record<string, unknown> | null = null) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

let cachedCsrfToken: string | null = null;

function readMetaCsrf(): string | null {
  const meta = document.querySelector('meta[name="csrf-token"]');
  const val = meta?.getAttribute("content")?.trim();
  return val || null;
}

export async function getCsrfToken(forceRefresh = false): Promise<string> {
  if (!forceRefresh) {
    const meta = readMetaCsrf();
    if (meta) {
      cachedCsrfToken = meta;
      return meta;
    }
    if (cachedCsrfToken) return cachedCsrfToken;
  }
  const res = await fetch("/api/csrf-token", { credentials: "same-origin" });
  const data = (await res.json()) as { csrf_token: string };
  cachedCsrfToken = data.csrf_token;
  const meta = document.querySelector('meta[name="csrf-token"]');
  if (meta) meta.setAttribute("content", data.csrf_token);
  return data.csrf_token;
}

async function request<T>(
  url: string,
  options: RequestInit = {},
  retryOnCsrf = true
): Promise<T> {
  const method = (options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers);
  if (method !== "GET" && method !== "HEAD") {
    const token = await getCsrfToken();
    headers.set("X-CSRFToken", token);
  }
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(url, {
    ...options,
    headers,
    credentials: "same-origin",
  });

  const contentType = res.headers.get("content-type") || "";
  const isJson = contentType.includes("application/json");
  const payload = isJson ? ((await res.json()) as Record<string, unknown>) : null;

  if (!res.ok) {
    if (res.status === 400 && retryOnCsrf && payload?.error && String(payload.error).toLowerCase().includes("csrf")) {
      await getCsrfToken(true);
      return request<T>(url, options, false);
    }
    const msg =
      (payload?.error as string | undefined) ||
      `Request failed with status ${res.status}`;
    throw new ApiError(msg, res.status, payload);
  }

  return (payload ?? {}) as T;
}

export const api = {
  me: () => request<{ user: User }>("/api/me"),
  login: async (username: string, password: string) => {
    const res = await request<{ user: User }>("/api/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    // Flask rotates/clears session on login; refresh CSRF token cleanly
    await getCsrfToken(true);
    return res;
  },
  logout: async () => {
    const res = await request<{ message: string }>("/api/logout", { method: "POST" });
    await getCsrfToken(true);
    return res;
  },
  listPOs: (params?: { q?: string; status?: string }) => {
    const qs = new URLSearchParams();
    if (params?.q) qs.set("q", params.q);
    if (params?.status && params.status !== "ALL") qs.set("status", params.status);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<DashboardResponse>(`/api/pos${suffix}`);
  },
  getPO: (id: number) => request<PurchaseOrder>(`/api/pos/${id}`),
  uploadPDF: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<PurchaseOrder>("/api/pos/upload", {
      method: "POST",
      body: fd,
    });
  },
  createManualPO: () =>
    request<PurchaseOrder>("/api/pos", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  updatePO: (
    id: number,
    data: {
      po_number: string | null;
      po_date: string | null;
      vendor_name: string | null;
      document_total: string | null;
      line_items: Array<{
        sku: string;
        description: string;
        quantity: string;
        unit_price: string;
        line_total: string;
      }>;
    }
  ) =>
    request<PurchaseOrder>(`/api/pos/${id}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  reextractPO: (id: number) =>
    request<PurchaseOrder>(`/api/pos/${id}/reextract`, { method: "POST" }),
  runNvidiaOcr: (id: number, forceRescan = false) =>
    request<
      PurchaseOrder & {
        ocr_succeeded?: boolean;
        fallback_to_manual?: boolean;
        used_cached_ocr?: boolean;
        llm_invoked?: boolean;
      }
    >(`/api/pos/${id}/ocr`, {
      method: "POST",
      body: JSON.stringify({ consent: true, force_rescan: forceRescan }),
    }),
  submitPO: (id: number, remark?: string) =>
    request<PurchaseOrder>(`/api/pos/${id}/submit`, {
      method: "POST",
      body: JSON.stringify({ remark: remark || "" }),
    }),
  approvePO: (id: number, remark?: string) =>
    request<PurchaseOrder>(`/api/pos/${id}/approve`, {
      method: "POST",
      body: JSON.stringify({ remark: remark || "" }),
    }),
  rejectPO: (id: number, reason: string) =>
    request<PurchaseOrder>(`/api/pos/${id}/reject`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  getPdfSignedUrl: (id: number) =>
    request<{ signed_url?: string }>(`/api/pos/${id}/pdf?mode=url`),
  deleteDraftPO: (id: number, reason?: string) =>
    request<{ id: number; is_deleted: boolean; message: string }>(`/api/pos/${id}`, {
      method: "DELETE",
      body: JSON.stringify({ reason: reason || "" }),
    }),
  submitAccessRequest: (payload: {
    full_name: string;
    username: string;
    password: string;
    confirm_password: string;
    reason?: string;
  }) =>
    request<{ id: number; full_name: string; username: string; status: string; message: string }>(
      "/api/access-requests",
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),
  adminOverview: (q?: string) => {
    const qs = q ? `?q=${encodeURIComponent(q)}` : "";
    return request<AdminOverviewResponse>(`/api/admin/overview${qs}`);
  },
  adminApproveRequest: (id: number, role: "creator" | "approver" | "lead", remark?: string) =>
    request<{ request: AccessRequestRecord; employee: User }>(
      `/api/admin/access-requests/${id}/approve`,
      {
        method: "POST",
        body: JSON.stringify({ role, remark: remark || "" }),
      }
    ),
  adminRejectRequest: (id: number, reason: string) =>
    request<{ request: AccessRequestRecord }>(`/api/admin/access-requests/${id}/reject`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  adminUpdateRoles: (
    userId: number,
    roles: { is_creator: boolean; is_approver: boolean; is_admin?: boolean; remark?: string }
  ) =>
    request<{ employee: User }>(`/api/admin/users/${userId}/roles`, {
      method: "PATCH",
      body: JSON.stringify(roles),
    }),
  adminSetUserStatus: (userId: number, is_active: boolean, remark?: string) =>
    request<{ employee: User }>(`/api/admin/users/${userId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ is_active, remark: remark || "" }),
    }),
  health: () => request<{ status: string; database: string }>("/health"),
};

export function formatINRFromPaise(paise: number | null | undefined): string {
  if (paise === null || paise === undefined || !Number.isFinite(paise)) return "—";
  const sign = paise < 0 ? "-" : "";
  const rupees = Math.abs(paise) / 100;
  return (
    sign +
    "₹" +
    rupees.toLocaleString("en-IN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })
  );
}

export function formatINRPlainFromNumber(val: number): string {
  if (!Number.isFinite(val)) return "—";
  const sign = val < 0 ? "-" : "";
  return (
    sign +
    "₹" +
    Math.abs(val).toLocaleString("en-IN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })
  );
}

export function formatQuantityPlain(raw: string | number | null | undefined): string {
  if (raw === null || raw === undefined) return "";
  const s = String(raw).trim();
  if (!s) return "";
  if (s.includes(".")) {
    return s.replace(/(\.\d*?[1-9])0+$/, "$1").replace(/\.0+$/, "");
  }
  return s;
}

export function parseNumericInput(val: string | number | null | undefined): number {
  if (val === null || val === undefined) return NaN;
  const cleaned = String(val)
    .replace(/₹|INR|RS\.?/gi, "")
    .replace(/,/g, "")
    .trim();
  if (!cleaned) return NaN;
  const num = Number(cleaned);
  return Number.isFinite(num) ? num : NaN;
}

export function formatExtractionMethod(
  method: string | null | undefined,
  label?: string | null
): string {
  if (label && label.trim()) return label;
  switch (method) {
    case "text_layer":
      return "Text Layer — PyMuPDF";
    case "nvidia_ocr":
    case "ocr":
      return "AI OCR — NVIDIA Nemotron";
    case "nvidia_ocr_llm":
      return "AI OCR + LLM — NVIDIA Nemotron";
    case "manual":
      return "Manual Entry";
    default:
      return method || "Manual Entry";
  }
}
