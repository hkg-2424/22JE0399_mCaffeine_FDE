import { useState } from "react";
import { Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import type { PurchaseOrder } from "@/types/po";

interface DeleteDraftDialogProps {
  po: PurchaseOrder | null;
  open: boolean;
  onClose: () => void;
  onDeleted: () => void;
}

export function DeleteDraftDialog({ po, open, onClose, onDeleted }: DeleteDraftDialogProps) {
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleConfirm = async () => {
    if (!po) return;
    setSubmitting(true);
    try {
      await api.deleteDraftPO(po.id, reason.trim());
      toast.success("Draft purchase order deleted safely.");
      setReason("");
      onClose();
      onDeleted();
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Failed to delete draft PO.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 text-[var(--danger)]">
            <Trash2 className="h-4.5 w-4.5" />
            Delete Draft Purchase Order
          </DialogTitle>
          <DialogDescription>
            Are you sure you want to delete{" "}
            <strong>{po?.po_number || `Draft PO #${po?.id}`}</strong>? Only unsubmitted{" "}
            <strong>DRAFT</strong> POs can be archived/deleted. Normalized PO-number uniqueness
            and historical audit records remain intact.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-1.5">
          <label className="block text-xs font-medium text-[var(--text-muted)]">
            Reason for deleting draft (optional)
          </label>
          <Input
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="e.g. Uploaded wrong vendor scan"
          />
        </div>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            onClick={handleConfirm}
            disabled={submitting}
          >
            {submitting ? "Deleting..." : "Confirm Delete Draft"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
