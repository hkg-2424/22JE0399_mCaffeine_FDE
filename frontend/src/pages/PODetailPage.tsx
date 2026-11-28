import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  Edit,
  ExternalLink,
  FileText,
  Lock,
  ShieldCheck,
  Trash2,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";
import { AppShell } from "@/components/AppShell";
import { DecisionDialogs } from "@/components/DecisionDialogs";
import { DeleteDraftDialog } from "@/components/DeleteDraftDialog";
import { StatusBadge } from "@/components/StatusBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  api,
  ApiError,
  formatExtractionMethod,
  formatINRFromPaise,
  formatQuantityPlain,
} from "@/lib/api";
import { cn } from "@/lib/utils";
import type { PurchaseOrder } from "@/types/po";

export function PODetailPage() {
  const { id } = useParams<{ id: string }>();
  const poId = Number(id);
  const navigate = useNavigate();

  const [po, setPO] = useState<PurchaseOrder | null>(null);
  const [loading, setLoading] = useState(true);
  const [dialogMode, setDialogMode] = useState<"approve" | "reject" | null>(null);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);

  const loadPO = useCallback(async () => {
    try {
      const data = await api.getPO(poId);
      setPO(data);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Purchase order not found.");
      navigate("/dashboard", { replace: true });
    } finally {
      setLoading(false);
    }
  }, [navigate, poId]);

  useEffect(() => {
    void loadPO();
  }, [loadPO]);

  const lastRejection = po?.action_history
    .slice()
    .reverse()
    .find((h) => h.action === "REJECT");

  return (
    <AppShell>
      <div className="mx-auto max-w-[1440px] space-y-5 animate-enter">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-1">
            <button
              type="button"
              onClick={() => navigate("/dashboard")}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--text-muted)] hover:text-[var(--text)] cursor-pointer"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Back to Dashboard
            </button>
            {loading || !po ? (
              <Skeleton className="h-8 w-64" />
            ) : (
              <div className="flex flex-wrap items-center gap-2.5">
                <h1 className="text-xl font-display font-bold font-mono-num">
                  {po.po_number || `Draft PO #${po.id}`}
                </h1>
                <StatusBadge status={po.status} />
                <Badge variant="accent">
                  {formatExtractionMethod(po.extraction_method, po.extraction_method_label)}
                </Badge>
                <span className="text-xs text-[var(--text-muted)]">
                  Created by <strong>{po.creator_username}</strong>
                </span>
              </div>
            )}
          </div>

          {!loading && po && (
            <div className="flex flex-wrap items-center gap-2">
              {po.permissions.can_edit && (
                <Button size="sm" onClick={() => navigate(`/pos/${po.id}/review`)}>
                  <Edit className="h-3.5 w-3.5" />
                  {po.status === "REJECTED" ? "Edit & Resubmit" : "Edit Draft"}
                </Button>
              )}
              {po.permissions.can_delete && (
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={() => setDeleteDialogOpen(true)}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Delete Draft
                </Button>
              )}
              {po.permissions.can_approve && (
                <>
                  <Button
                    variant="success"
                    size="sm"
                    onClick={() => setDialogMode("approve")}
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Approve PO
                  </Button>
                  <Button
                    variant="destructive"
                    size="sm"
                    onClick={() => setDialogMode("reject")}
                  >
                    <XCircle className="h-3.5 w-3.5" />
                    Reject PO
                  </Button>
                </>
              )}
              {po.has_pdf && (
                <Button variant="outline" size="sm" asChild>
                  <a
                    href={`/pos/${po.id}/pdf?signed=1`}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                    Open Original PDF
                  </a>
                </Button>
              )}
            </div>
          )}
        </div>

        {loading || !po ? (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
            <Skeleton className="lg:col-span-7 h-[540px]" />
            <Skeleton className="lg:col-span-5 h-[540px]" />
          </div>
        ) : (
          <>
            {po.status === "REJECTED" && lastRejection && (
              <div className="rounded-xl border border-rose-500/30 bg-[var(--danger-bg)] p-4 text-sm text-[var(--danger)] flex items-start gap-3">
                <AlertTriangle className="h-5 w-5 shrink-0 mt-0.5" />
                <div>
                  <div className="font-semibold">
                    Rejection Reason ({lastRejection.actor_username} ·{" "}
                    {lastRejection.server_timestamp_ist})
                  </div>
                  <div className="mt-0.5">{lastRejection.remark}</div>
                </div>
              </div>
            )}

            {po.permissions.self_approval_blocked && (
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-muted)] p-4 text-sm flex items-center gap-3">
                <Lock className="h-4 w-4 text-[var(--danger)] shrink-0" />
                <span>
                  <strong>Self-Approval Blocked:</strong> Because you created this purchase order, you cannot approve or reject it even with Approver permissions.
                </span>
              </div>
            )}

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
              <div className={cn("space-y-5", po.has_pdf ? "lg:col-span-7" : "lg:col-span-12")}>
                <Card>
                  <CardContent className="p-5 space-y-5">
                    <h2 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                      Purchase Order Summary
                    </h2>

                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
                      <div>
                        <div className="text-xs text-[var(--text-muted)]">PO Number</div>
                        <div className="font-mono-num font-semibold mt-0.5">
                          {po.po_number || "—"}
                        </div>
                      </div>
                      <div>
                        <div className="text-xs text-[var(--text-muted)]">PO Date</div>
                        <div className="font-mono-num font-semibold mt-0.5">
                          {po.po_date_display || "—"}
                        </div>
                      </div>
                      <div>
                        <div className="text-xs text-[var(--text-muted)]">Vendor</div>
                        <div className="font-semibold mt-0.5">{po.vendor_name || "—"}</div>
                      </div>
                      <div>
                        <div className="text-xs text-[var(--text-muted)]">Printed Total</div>
                        <div className="font-mono-num text-base font-bold mt-0.5">
                          {po.document_total_formatted}
                        </div>
                      </div>
                    </div>

                    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-muted)] p-3.5 flex flex-wrap items-center justify-between gap-2 text-xs">
                      <div className="flex items-center gap-2">
                        <ShieldCheck className="h-4 w-4 text-[var(--accent)]" />
                        <span className="font-semibold">Financial Validation:</span>
                        {!po.validation.line_items_checked ? (
                          <Badge>Line items not checked</Badge>
                        ) : po.validation.is_valid ? (
                          <Badge variant="approved">Passed</Badge>
                        ) : (
                          <Badge variant="rejected">Failed</Badge>
                        )}
                      </div>
                      <div className="font-mono-num">
                        Calculated:{" "}
                        <strong>
                          {po.validation.line_items_checked
                            ? formatINRFromPaise(po.validation.calculated_total_paise)
                            : "—"}
                        </strong>
                        {po.validation.discrepancy_paise !== null && (
                          <>
                            {" "}
                            · Discrepancy:{" "}
                            <strong
                              className={cn(
                                po.validation.totals_match === false
                                  ? "text-[var(--danger)]"
                                  : "text-[var(--success)]"
                              )}
                            >
                              {formatINRFromPaise(po.validation.discrepancy_paise)}
                            </strong>
                          </>
                        )}
                      </div>
                    </div>

                    <div>
                      <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-2.5">
                        Line Items ({po.line_items.length})
                      </h3>
                      {po.line_items.length === 0 ? (
                        <p className="text-xs text-[var(--text-muted)]">
                          No line items recorded (header-only PO).
                        </p>
                      ) : (
                        <div className="overflow-x-auto rounded-lg border border-[var(--border)]">
                          <table className="w-full text-xs">
                            <thead className="border-b border-[var(--border)] bg-[var(--surface-muted)] text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                              <tr>
                                <th className="px-3 py-2 text-left">SKU</th>
                                <th className="px-3 py-2 text-left">Item Name / Description</th>
                                <th className="px-3 py-2 text-right">Count (Qty)</th>
                                <th className="px-3 py-2 text-right">Unit Price</th>
                                <th className="px-3 py-2 text-right">Line Total</th>
                                <th className="px-3 py-2 text-right">Check</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-[var(--border)]">
                              {po.line_items.map((li, idx) => {
                                const lr = po.validation.line_results[idx];
                                return (
                                  <tr key={li.id ?? idx}>
                                    <td className="px-3 py-2 font-mono-num">{li.sku || "—"}</td>
                                    <td className="px-3 py-2">{li.description}</td>
                                    <td className="px-3 py-2 text-right font-mono-num">
                                      {formatQuantityPlain(li.quantity)}
                                    </td>
                                    <td className="px-3 py-2 text-right font-mono-num">
                                      {formatINRFromPaise(li.unit_price_paise)}
                                    </td>
                                    <td className="px-3 py-2 text-right font-mono-num font-semibold">
                                      {formatINRFromPaise(li.line_total_paise)}
                                    </td>
                                    <td className="px-3 py-2 text-right">
                                      {lr?.valid ? (
                                        <Badge variant="approved">OK</Badge>
                                      ) : (
                                        <Badge variant="rejected">Mismatch</Badge>
                                      )}
                                    </td>
                                  </tr>
                                );
                              })}
                            </tbody>
                          </table>
                        </div>
                      )}
                    </div>
                  </CardContent>
                </Card>

                {/* Append-Only Audit Timeline */}
                <Card>
                  <CardContent className="p-5">
                    <h2 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-4">
                      Audit Action History (Append-Only)
                    </h2>
                    {po.action_history.length === 0 ? (
                      <p className="text-xs text-[var(--text-muted)]">
                        No workflow actions recorded yet (PO is still in DRAFT).
                      </p>
                    ) : (
                      <div className="relative pl-6 space-y-5 before:absolute before:left-2 before:top-1.5 before:bottom-1.5 before:w-0.5 before:bg-[var(--border)]">
                        {po.action_history.map((entry) => {
                          const iconColor =
                            entry.action === "APPROVE"
                              ? "bg-emerald-500 text-white"
                              : entry.action === "REJECT"
                                ? "bg-rose-500 text-white"
                                : "bg-[var(--accent)] text-white";
                          return (
                            <div key={entry.id} className="relative">
                              <span
                                className={cn(
                                  "absolute -left-6 top-0.5 flex h-4.5 w-4.5 items-center justify-center rounded-full ring-4 ring-[var(--surface)]",
                                  iconColor
                                )}
                              >
                                <Clock className="h-2.5 w-2.5" />
                              </span>
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="text-sm font-semibold">{entry.action}</span>
                                <span className="text-xs font-mono-num text-[var(--text-muted)]">
                                  {entry.server_timestamp_ist}
                                </span>
                              </div>
                              <div className="text-xs text-[var(--text-muted)]">
                                Actor: <strong className="text-[var(--text)]">{entry.actor_username}</strong>
                              </div>
                              {entry.remark && (
                                <div className="mt-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-2 text-xs">
                                  {entry.remark}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </CardContent>
                </Card>
              </div>

              {po.has_pdf && (
                <Card className="lg:col-span-5 overflow-hidden lg:sticky lg:top-20">
                  <div className="flex items-center justify-between border-b border-[var(--border)] bg-[var(--surface-muted)] px-4 py-2.5">
                    <div className="flex items-center gap-2 text-xs font-semibold">
                      <FileText className="h-4 w-4 text-[var(--accent)]" />
                      Original PDF Document
                    </div>
                    <a
                      href={`/pos/${po.id}/pdf?signed=1`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-xs font-medium text-[var(--primary)] dark:text-[var(--accent)] hover:underline"
                    >
                      Open in New Tab
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  </div>
                  <iframe
                    src={`/pos/${po.id}/pdf`}
                    title="Original PO PDF"
                    className="w-full h-[74vh] min-h-[520px] bg-white"
                  />
                </Card>
              )}
            </div>
          </>
        )}
      </div>

      <DecisionDialogs
        po={po}
        mode={dialogMode}
        onClose={() => setDialogMode(null)}
        onDecided={(updated) => setPO(updated)}
      />
      <DeleteDraftDialog
        po={po}
        open={deleteDialogOpen}
        onClose={() => setDeleteDialogOpen(false)}
        onDeleted={() => navigate("/dashboard", { replace: true })}
      />
    </AppShell>
  );
}
