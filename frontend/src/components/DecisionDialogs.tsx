import { useState } from "react";
import { CheckCircle2, XCircle } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import type { PurchaseOrder } from "@/types/po";

interface DecisionDialogsProps {
  po: PurchaseOrder | null;
  mode: "approve" | "reject" | null;
  onClose: () => void;
  onDecided: (updated: PurchaseOrder) => void;
}

export function DecisionDialogs({
  po,
  mode,
  onClose,
  onDecided,
}: DecisionDialogsProps) {
  const [remark, setRemark] = useState("");
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleApprove = async () => {
    if (!po) return;
    setSubmitting(true);
    try {
      const updated = await api.approvePO(po.id, remark);
      toast.success(`Approved ${updated.po_number || `PO #${updated.id}`}.`);
      setRemark("");
      onClose();
      onDecided(updated);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Failed to approve PO.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleReject = async () => {
    if (!po) return;
    if (!reason.trim()) {
      toast.error("A non-empty rejection reason is required.");
      return;
    }
    setSubmitting(true);
    try {
      const updated = await api.rejectPO(po.id, reason.trim());
      toast.warning(`Rejected ${updated.po_number || `PO #${updated.id}`}.`);
      setReason("");
      onClose();
      onDecided(updated);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Failed to reject PO.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog open={Boolean(po && mode)} onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        {mode === "approve" && po && (
          <>
            <DialogHeader>
              <DialogTitle className="flex items-center gap-2">
                <CheckCircle2 className="h-5 w-5 text-emerald-600" />
                Approve {po.po_number || `PO #${po.id}`}
              </DialogTitle>
              <DialogDescription>
                Approving locks this PO permanently and records an append-only audit entry under your account.
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-4">
              <div className="rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] p-3 text-sm flex justify-between">
                <div>
                  <div className="text-xs text-[var(--text-muted)]">Vendor</div>
                  <div className="font-medium">{po.vendor_name || "—"}</div>
                </div>
                <div className="text-right">
                  <div className="text-xs text-[var(--text-muted)]">Total</div>
                  <div className="font-mono-num font-semibold">
                    {po.document_total_formatted}
                  </div>
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium text-[var(--text-muted)] mb-1.5">
                  Approval Remark (optional)
                </label>
                <Input
                  value={remark}
                  onChange={(e) => setRemark(e.target.value)}
                  placeholder="e.g. Rates verified against vendor contract"
                />
              </div>
              <div className="flex justify-end gap-2">
                <Button variant="outline" onClick={onClose} disabled={submitting}>
                  Cancel
                </Button>
                <Button variant="success" onClick={handleApprove} disabled={submitting}>
                  {submitting ? "Approving..." : "Confirm Approval"}
                </Button>
              </div>
            </div>
          </>
        )}

        {mode === "reject" && po && (
          <>
            <DialogHeader>
              <DialogTitle className="flex items-center gap-2">
                <XCircle className="h-5 w-5 text-rose-600" />
                Reject {po.po_number || `PO #${po.id}`}
              </DialogTitle>
              <DialogDescription>
                Provide a clear reason so {po.creator_username || "the creator"} can fix and resubmit the same PO.
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-4">
              <div>
                <label className="block text-xs font-medium text-[var(--text-muted)] mb-1.5">
                  Rejection Reason *
                </label>
                <textarea
                  rows={3}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="Explain what needs correction (e.g. unit rate mismatch on MC-014)..."
                  className="w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--text)] placeholder:text-[var(--text-muted)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
                  autoFocus
                />
              </div>
              <div className="flex justify-end gap-2">
                <Button variant="outline" onClick={onClose} disabled={submitting}>
                  Cancel
                </Button>
                <Button variant="destructive" onClick={handleReject} disabled={submitting}>
                  {submitting ? "Rejecting..." : "Confirm Rejection"}
                </Button>
              </div>
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
