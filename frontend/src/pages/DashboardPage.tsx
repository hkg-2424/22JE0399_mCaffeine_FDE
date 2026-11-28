import { useCallback, useEffect, useMemo, useState } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowUpDown,
  CheckCircle2,
  Clock,
  FileSearch,
  FileText,
  IndianRupee,
  Lock,
  Plus,
  ShieldAlert,
  Sparkles,
  Trash2,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";
import { AppShell } from "@/components/AppShell";
import { DecisionDialogs } from "@/components/DecisionDialogs";
import { DeleteDraftDialog } from "@/components/DeleteDraftDialog";
import { PdfUploadDropzone } from "@/components/PdfUploadDropzone";
import { StatusBadge } from "@/components/StatusBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/context/AuthContext";
import {
  api,
  ApiError,
  formatExtractionMethod,
  formatINRFromPaise,
} from "@/lib/api";
import { cn } from "@/lib/utils";
import type { DashboardResponse, POStatus, PurchaseOrder } from "@/types/po";

type StatusFilter = "ALL" | POStatus;
type SortMode = "updated_desc" | "amount_desc" | "date_asc";

export function DashboardPage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const activeTab = searchParams.get("tab") || "overview";
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("ALL");
  const [searchQuery, setSearchQuery] = useState("");
  const [sortMode, setSortMode] = useState<SortMode>("updated_desc");
  const [showUploadZone, setShowUploadZone] = useState(true);

  const [data, setData] = useState<DashboardResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [creatingManual, setCreatingManual] = useState(false);

  const [dialogPO, setDialogPO] = useState<PurchaseOrder | null>(null);
  const [dialogMode, setDialogMode] = useState<"approve" | "reject" | null>(null);
  const [deleteDraftTarget, setDeleteDraftTarget] = useState<PurchaseOrder | null>(null);

  const fetchDashboard = useCallback(async () => {
    try {
      const res = await api.listPOs({ q: searchQuery.trim() || undefined });
      setData(res);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Failed to load purchase orders.");
    } finally {
      setLoading(false);
    }
  }, [searchQuery]);

  useEffect(() => {
    const timer = setTimeout(() => {
      void fetchDashboard();
    }, 150);
    return () => clearTimeout(timer);
  }, [fetchDashboard]);

  const setActiveTab = (tab: string) => {
    setSearchParams({ tab });
  };

  const handleManualCreate = async () => {
    setCreatingManual(true);
    try {
      const po = await api.createManualPO();
      toast.info("Created blank manual DRAFT purchase order.");
      navigate(`/pos/${po.id}/review`);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Failed to create draft PO.");
    } finally {
      setCreatingManual(false);
    }
  };

  const sortPOs = useCallback(
    (items: PurchaseOrder[]) => {
      const copy = [...items];
      if (sortMode === "amount_desc") {
        copy.sort((a, b) => (b.document_total_paise || 0) - (a.document_total_paise || 0));
      } else if (sortMode === "date_asc") {
        copy.sort((a, b) => (a.po_date || "9999").localeCompare(b.po_date || "9999"));
      }
      return copy;
    },
    [sortMode]
  );

  const filteredMyPOs = useMemo(() => {
    const list = data?.my_pos ?? [];
    const byStatus =
      statusFilter === "ALL" ? list : list.filter((p) => p.status === statusFilter);
    return sortPOs(byStatus);
  }, [data?.my_pos, sortPOs, statusFilter]);

  const sortedQueue = useMemo(
    () => sortPOs(data?.approval_queue ?? []),
    [data?.approval_queue, sortPOs]
  );

  const sortedDecided = useMemo(
    () => sortPOs(data?.decided_pos ?? []),
    [data?.decided_pos, sortPOs]
  );

  const metrics = useMemo(() => {
    const mine = data?.my_pos ?? [];
    const queue = data?.approval_queue ?? [];
    const decided = data?.decided_pos ?? [];

    const totalMyValuePaise = mine.reduce(
      (sum, p) => sum + (p.document_total_paise || 0),
      0
    );
    const approvedValuePaise = mine
      .filter((p) => p.status === "APPROVED")
      .reduce((sum, p) => sum + (p.document_total_paise || 0), 0);

    const actionableQueue = queue.filter((p) => !p.permissions.self_approval_blocked);
    const selfBlockedQueue = queue.filter((p) => p.permissions.self_approval_blocked);
    const queueValuePaise = actionableQueue.reduce(
      (sum, p) => sum + (p.document_total_paise || 0),
      0
    );

    return {
      totalMine: mine.length,
      totalMyValuePaise,
      approvedValuePaise,
      actionableQueueCount: actionableQueue.length,
      selfBlockedCount: selfBlockedQueue.length,
      queueValuePaise,
      decidedCount: decided.length,
    };
  }, [data]);

  const counts = data?.status_counts ?? {
    DRAFT: 0,
    SUBMITTED: 0,
    APPROVED: 0,
    REJECTED: 0,
  };

  const showCreatorSection =
    user?.is_creator && (activeTab === "overview" || activeTab === "mine");
  const showQueueSection =
    user?.is_approver && (activeTab === "overview" || activeTab === "queue");
  const showDecidedSection =
    user?.is_approver && (activeTab === "overview" || activeTab === "decided");

  if (user?.is_admin && !user?.is_creator && !user?.is_approver) {
    return <Navigate to="/admin" replace />;
  }

  return (
    <AppShell
      activeTab={activeTab}
      onSelectTab={setActiveTab}
      queueCount={metrics.actionableQueueCount}
      rejectedCount={counts.REJECTED}
      searchQuery={searchQuery}
      onSearchChange={setSearchQuery}
    >
      <div className="mx-auto max-w-7xl space-y-6 animate-enter">
        {/* Top Greeting Header */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-display font-bold tracking-tight">
              Welcome back, {user?.username}
            </h1>
            <p className="text-sm text-[var(--text-muted)]">
              {user?.is_creator && user?.is_approver
                ? "Dual-role procurement workspace — manage your own POs and review team submissions."
                : user?.is_approver
                  ? "Finance approval workspace — inspect submitted purchase orders and record decisions."
                  : "Operations workspace — upload digital POs, verify totals, and submit for approval."}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {user?.is_creator && (
              <>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setShowUploadZone((v) => !v)}
                >
                  {showUploadZone ? "Hide Dropzone" : "Upload PDF"}
                </Button>
                <Button size="sm" onClick={handleManualCreate} disabled={creatingManual}>
                  <Plus className="h-4 w-4" />
                  New Manual PO
                </Button>
              </>
            )}
          </div>
        </div>

        {/* KPI Cards Row (100% live DB metrics) */}
        {loading ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
            {[1, 2, 3, 4].map((i) => (
              <Skeleton key={i} className="h-28 w-full" />
            ))}
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
            {user?.is_creator && (
              <>
                <Card>
                  <CardContent className="p-5">
                    <div className="flex items-center justify-between text-xs font-medium text-[var(--text-muted)]">
                      <span>My Total POs</span>
                      <FileText className="h-4 w-4 text-[var(--accent)]" />
                    </div>
                    <div className="mt-2 flex items-baseline justify-between gap-2">
                      <span className="text-2xl font-display font-bold font-mono-num">
                        {metrics.totalMine}
                      </span>
                      <span className="text-xs font-mono-num text-[var(--text-muted)]">
                        {formatINRFromPaise(metrics.totalMyValuePaise)}
                      </span>
                    </div>
                    <div className="mt-3 h-1.5 w-full rounded-full bg-[var(--surface-muted)] overflow-hidden flex">
                      <div
                        className="bg-emerald-500 h-full"
                        style={{
                          width: `${metrics.totalMine ? (counts.APPROVED / metrics.totalMine) * 100 : 0}%`,
                        }}
                      />
                      <div
                        className="bg-amber-500 h-full"
                        style={{
                          width: `${metrics.totalMine ? (counts.SUBMITTED / metrics.totalMine) * 100 : 0}%`,
                        }}
                      />
                      <div
                        className="bg-rose-500 h-full"
                        style={{
                          width: `${metrics.totalMine ? (counts.REJECTED / metrics.totalMine) * 100 : 0}%`,
                        }}
                      />
                    </div>
                  </CardContent>
                </Card>

                <Card>
                  <CardContent className="p-5">
                    <div className="flex items-center justify-between text-xs font-medium text-[var(--text-muted)]">
                      <span>Pending Review</span>
                      <Clock className="h-4 w-4 text-amber-500" />
                    </div>
                    <div className="mt-2 text-2xl font-display font-bold font-mono-num">
                      {counts.SUBMITTED}
                    </div>
                    <div className="mt-1 text-xs text-[var(--text-muted)]">
                      {counts.DRAFT} draft(s) still unsubmitted
                    </div>
                  </CardContent>
                </Card>

                <Card className={cn(counts.REJECTED > 0 && "border-rose-500/40")}>
                  <CardContent className="p-5">
                    <div className="flex items-center justify-between text-xs font-medium text-[var(--text-muted)]">
                      <span>Rejected (Action Needed)</span>
                      <AlertTriangle
                        className={cn(
                          "h-4 w-4",
                          counts.REJECTED > 0 ? "text-rose-500" : "text-[var(--text-muted)]"
                        )}
                      />
                    </div>
                    <div
                      className={cn(
                        "mt-2 text-2xl font-display font-bold font-mono-num",
                        counts.REJECTED > 0 && "text-[var(--danger)]"
                      )}
                    >
                      {counts.REJECTED}
                    </div>
                    <div className="mt-1 text-xs text-[var(--text-muted)]">
                      {counts.REJECTED > 0
                        ? "Fix & resubmit the same PO"
                        : "No rejected orders"}
                    </div>
                  </CardContent>
                </Card>

                <Card>
                  <CardContent className="p-5">
                    <div className="flex items-center justify-between text-xs font-medium text-[var(--text-muted)]">
                      <span>Approved Value</span>
                      <IndianRupee className="h-4 w-4 text-emerald-500" />
                    </div>
                    <div className="mt-2 text-xl font-display font-bold font-mono-num">
                      {formatINRFromPaise(metrics.approvedValuePaise)}
                    </div>
                    <div className="mt-1 text-xs text-[var(--text-muted)]">
                      {counts.APPROVED} PO(s) finalized
                    </div>
                  </CardContent>
                </Card>
              </>
            )}

            {user?.is_approver && !user?.is_creator && (
              <>
                <Card>
                  <CardContent className="p-5">
                    <div className="flex items-center justify-between text-xs font-medium text-[var(--text-muted)]">
                      <span>Awaiting Decision</span>
                      <Clock className="h-4 w-4 text-amber-500" />
                    </div>
                    <div className="mt-2 text-2xl font-display font-bold font-mono-num">
                      {metrics.actionableQueueCount}
                    </div>
                    <div className="mt-1 text-xs text-[var(--text-muted)]">
                      Submitted POs ready to review
                    </div>
                  </CardContent>
                </Card>

                <Card>
                  <CardContent className="p-5">
                    <div className="flex items-center justify-between text-xs font-medium text-[var(--text-muted)]">
                      <span>Pending Queue Value</span>
                      <IndianRupee className="h-4 w-4 text-[var(--accent)]" />
                    </div>
                    <div className="mt-2 text-xl font-display font-bold font-mono-num">
                      {formatINRFromPaise(metrics.queueValuePaise)}
                    </div>
                    <div className="mt-1 text-xs text-[var(--text-muted)]">
                      Across actionable submissions
                    </div>
                  </CardContent>
                </Card>

                <Card>
                  <CardContent className="p-5">
                    <div className="flex items-center justify-between text-xs font-medium text-[var(--text-muted)]">
                      <span>Decided by You</span>
                      <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                    </div>
                    <div className="mt-2 text-2xl font-display font-bold font-mono-num">
                      {metrics.decidedCount}
                    </div>
                    <div className="mt-1 text-xs text-[var(--text-muted)]">
                      Read-only audit records
                    </div>
                  </CardContent>
                </Card>

                <Card>
                  <CardContent className="p-5">
                    <div className="flex items-center justify-between text-xs font-medium text-[var(--text-muted)]">
                      <span>Role Guard</span>
                      <Lock className="h-4 w-4 text-[var(--accent)]" />
                    </div>
                    <div className="mt-2 text-sm font-semibold">Approver Only</div>
                    <div className="mt-1 text-xs text-[var(--text-muted)]">
                      PO content editing is locked
                    </div>
                  </CardContent>
                </Card>
              </>
            )}
          </div>
        )}

        {/* Drag-and-drop PDF Upload Dropzone */}
        {user?.is_creator && showUploadZone && activeTab !== "queue" && activeTab !== "decided" && (
          <PdfUploadDropzone
            onUploaded={(po) => navigate(`/pos/${po.id}/review`)}
            onManualCreate={handleManualCreate}
            creatingManual={creatingManual}
          />
        )}

        {/* Finance Approval Queue Section (Approvers & Dual-Role lead1) */}
        {showQueueSection && (
          <section className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-lg font-display font-bold flex items-center gap-2">
                  Finance Approval Queue
                  <Badge variant="submitted">{sortedQueue.length}</Badge>
                </h2>
                <p className="text-xs text-[var(--text-muted)]">
                  Submitted POs from all creators. Self-created orders are automatically locked against self-approval.
                </p>
              </div>
              {user?.is_creator && metrics.selfBlockedCount > 0 && (
                <Badge variant="accent">
                  <ShieldAlert className="h-3 w-3" />
                  {metrics.selfBlockedCount} own PO(s) self-approval blocked
                </Badge>
              )}
            </div>

            {loading ? (
              <Skeleton className="h-36 w-full" />
            ) : sortedQueue.length === 0 ? (
              <Card>
                <CardContent className="p-8 text-center text-sm text-[var(--text-muted)]">
                  No submitted purchase orders are currently waiting for Finance review.
                </CardContent>
              </Card>
            ) : (
              <div className="grid grid-cols-1 gap-3">
                {sortedQueue.map((po) => (
                  <Card
                    key={po.id}
                    className={cn(
                      "transition-all hover:shadow-[var(--shadow-md)]",
                      po.permissions.self_approval_blocked && "opacity-90 border-dashed"
                    )}
                  >
                    <CardContent className="p-4 sm:p-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
                      <div className="space-y-1.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono-num text-base font-bold">
                            {po.po_number || `PO #${po.id}`}
                          </span>
                          <StatusBadge status={po.status} />
                          <Badge>
                            {formatExtractionMethod(po.extraction_method, po.extraction_method_label)}
                          </Badge>
                          {po.permissions.self_approval_blocked && (
                            <Badge variant="rejected">
                              <Lock className="h-3 w-3" />
                              Your PO — Self-Approval Blocked
                            </Badge>
                          )}
                        </div>
                        <div className="text-sm text-[var(--text-muted)] flex flex-wrap items-center gap-x-3 gap-y-1">
                          <span className="font-medium text-[var(--text)]">
                            {po.vendor_name || "Unknown Vendor"}
                          </span>
                          <span>· Date: {po.po_date_display || "—"}</span>
                          <span>· Creator: <strong>{po.creator_username}</strong></span>
                          <span>· {po.line_items.length} line item(s)</span>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center justify-between lg:justify-end gap-3">
                        <div className="text-left lg:text-right mr-2">
                          <div className="font-mono-num text-lg font-bold">
                            {po.document_total_formatted}
                          </div>
                          <div className="text-[11px] text-[var(--text-muted)]">
                            {po.validation.summary_label}
                          </div>
                        </div>

                        <div className="flex items-center gap-2">
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => navigate(`/pos/${po.id}`)}
                          >
                            <FileSearch className="h-3.5 w-3.5" />
                            Inspect
                          </Button>
                          {!po.permissions.self_approval_blocked && (
                            <>
                              <Button
                                variant="success"
                                size="sm"
                                onClick={() => {
                                  setDialogPO(po);
                                  setDialogMode("approve");
                                }}
                              >
                                <CheckCircle2 className="h-3.5 w-3.5" />
                                Approve
                              </Button>
                              <Button
                                variant="outline"
                                size="sm"
                                className="text-rose-600 border-rose-500/30 hover:bg-[var(--danger-bg)]"
                                onClick={() => {
                                  setDialogPO(po);
                                  setDialogMode("reject");
                                }}
                              >
                                <XCircle className="h-3.5 w-3.5" />
                                Reject
                              </Button>
                            </>
                          )}
                        </div>
                      </div>
                    </CardContent>
                  </Card>
                ))}
              </div>
            )}
          </section>
        )}

        {/* My Purchase Orders Table (Creators & Dual-Role lead1) */}
        {showCreatorSection && (
          <section className="space-y-3">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-1.5">
                {(
                  [
                    ["ALL", "All", metrics.totalMine],
                    ["DRAFT", "Draft", counts.DRAFT],
                    ["SUBMITTED", "Submitted", counts.SUBMITTED],
                    ["REJECTED", "Rejected", counts.REJECTED],
                    ["APPROVED", "Approved", counts.APPROVED],
                  ] as const
                ).map(([key, label, count]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setStatusFilter(key)}
                    className={cn(
                      "rounded-full px-3 py-1 text-xs font-medium transition-all cursor-pointer border",
                      statusFilter === key
                        ? "bg-[var(--primary)] text-[var(--primary-fg)] border-[var(--primary)]"
                        : "bg-[var(--surface)] text-[var(--text-muted)] border-[var(--border)] hover:text-[var(--text)]"
                    )}
                  >
                    {label} ({count})
                  </button>
                ))}
              </div>

              <div className="flex items-center gap-2">
                <ArrowUpDown className="h-3.5 w-3.5 text-[var(--text-muted)]" />
                <select
                  value={sortMode}
                  onChange={(e) => setSortMode(e.target.value as SortMode)}
                  className="h-8 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 text-xs text-[var(--text)] focus-visible:outline-none"
                >
                  <option value="updated_desc">Recently Updated</option>
                  <option value="amount_desc">Highest Amount</option>
                  <option value="date_asc">PO Date (Oldest)</option>
                </select>
              </div>
            </div>

            <Card className="overflow-hidden">
              {loading ? (
                <div className="p-5 space-y-3">
                  {[1, 2, 3].map((i) => (
                    <Skeleton key={i} className="h-12 w-full" />
                  ))}
                </div>
              ) : filteredMyPOs.length === 0 ? (
                <div className="p-10 text-center space-y-2">
                  <Sparkles className="h-8 w-8 mx-auto text-[var(--accent)] opacity-80" />
                  <div className="font-semibold">No purchase orders match this view</div>
                  <p className="text-xs text-[var(--text-muted)]">
                    Upload a PO PDF above or clear your search/status filters.
                  </p>
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="border-b border-[var(--border)] bg-[var(--surface-muted)]/60 text-left text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                      <tr>
                        <th className="px-4 py-3">PO Number</th>
                        <th className="px-4 py-3">Date</th>
                        <th className="px-4 py-3">Vendor</th>
                        <th className="px-4 py-3 text-right">Total</th>
                        <th className="px-4 py-3">Checks</th>
                        <th className="px-4 py-3">Status</th>
                        <th className="px-4 py-3 text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border)]">
                      {filteredMyPOs.map((po) => (
                        <tr
                          key={po.id}
                          className="hover:bg-[var(--surface-muted)]/40 transition-colors"
                        >
                          <td className="px-4 py-3">
                            <div className="font-mono-num font-semibold">
                              {po.po_number || `Draft #${po.id}`}
                            </div>
                            <div className="text-[11px] text-[var(--text-muted)]">
                              {formatExtractionMethod(po.extraction_method, po.extraction_method_label)} ·{" "}
                              {po.line_items.length} item(s)
                            </div>
                          </td>
                          <td className="px-4 py-3 whitespace-nowrap text-xs">
                            {po.po_date_display || "—"}
                          </td>
                          <td className="px-4 py-3 max-w-[200px] truncate font-medium">
                            {po.vendor_name || "—"}
                          </td>
                          <td className="px-4 py-3 text-right font-mono-num font-semibold whitespace-nowrap">
                            {po.document_total_formatted}
                          </td>
                          <td className="px-4 py-3">
                            {!po.validation.line_items_checked ? (
                              <Badge>Line items not checked</Badge>
                            ) : po.validation.is_valid ? (
                              <Badge variant="approved">Passed</Badge>
                            ) : (
                              <Badge variant="rejected">Needs fix</Badge>
                            )}
                          </td>
                          <td className="px-4 py-3">
                            <StatusBadge status={po.status} />
                          </td>
                          <td className="px-4 py-3 text-right whitespace-nowrap">
                            <div className="inline-flex items-center gap-1.5">
                              {po.permissions.can_edit && (
                                <Button
                                  size="sm"
                                  onClick={() => navigate(`/pos/${po.id}/review`)}
                                >
                                  {po.status === "REJECTED" ? "Fix & Resubmit" : "Review"}
                                </Button>
                              )}
                              {po.permissions.can_delete && (
                                <Button
                                  variant="destructive"
                                  size="sm"
                                  title="Delete Draft PO"
                                  onClick={() => setDeleteDraftTarget(po)}
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </Button>
                              )}
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => navigate(`/pos/${po.id}`)}
                              >
                                Details
                              </Button>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </section>
        )}

        {/* My Previously Decided POs (Approvers) */}
        {showDecidedSection && (
          <section className="space-y-3">
            <h2 className="text-lg font-display font-bold flex items-center gap-2">
              My Decided POs (Read-Only)
              <Badge>{sortedDecided.length}</Badge>
            </h2>
            <Card className="overflow-hidden">
              {sortedDecided.length === 0 ? (
                <div className="p-6 text-sm text-[var(--text-muted)] text-center">
                  You have not approved or rejected any purchase orders yet.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="border-b border-[var(--border)] bg-[var(--surface-muted)]/60 text-left text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                      <tr>
                        <th className="px-4 py-3">PO Number</th>
                        <th className="px-4 py-3">Date</th>
                        <th className="px-4 py-3">Vendor</th>
                        <th className="px-4 py-3">Creator</th>
                        <th className="px-4 py-3 text-right">Amount</th>
                        <th className="px-4 py-3">Status</th>
                        <th className="px-4 py-3 text-right">View</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border)]">
                      {sortedDecided.map((po) => (
                        <tr key={po.id} className="hover:bg-[var(--surface-muted)]/40">
                          <td className="px-4 py-3 font-mono-num font-semibold">
                            {po.po_number || `PO #${po.id}`}
                          </td>
                          <td className="px-4 py-3 text-xs">{po.po_date_display || "—"}</td>
                          <td className="px-4 py-3">{po.vendor_name || "—"}</td>
                          <td className="px-4 py-3 text-xs">{po.creator_username}</td>
                          <td className="px-4 py-3 text-right font-mono-num font-semibold">
                            {po.document_total_formatted}
                          </td>
                          <td className="px-4 py-3">
                            <StatusBadge status={po.status} />
                          </td>
                          <td className="px-4 py-3 text-right">
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => navigate(`/pos/${po.id}`)}
                            >
                              Details
                            </Button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </section>
        )}
      </div>

      <DecisionDialogs
        po={dialogPO}
        mode={dialogMode}
        onClose={() => {
          setDialogPO(null);
          setDialogMode(null);
        }}
        onDecided={() => void fetchDashboard()}
      />
      <DeleteDraftDialog
        po={deleteDraftTarget}
        open={Boolean(deleteDraftTarget)}
        onClose={() => setDeleteDraftTarget(null)}
        onDeleted={() => void fetchDashboard()}
      />
    </AppShell>
  );
}
