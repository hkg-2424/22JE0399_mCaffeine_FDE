import React, { useRef, useState } from "react";
import { FileUp, Loader2, UploadCloud } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { api, ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { PurchaseOrder } from "@/types/po";

interface PdfUploadDropzoneProps {
  onUploaded: (po: PurchaseOrder) => void;
  onManualCreate: () => void;
  creatingManual?: boolean;
}

export function PdfUploadDropzone({
  onUploaded,
  onManualCreate,
  creatingManual = false,
}: PdfUploadDropzoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);

  const handleFile = async (file: File | undefined | null) => {
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) {
      toast.error("PDF exceeds the 5 MB upload limit.");
      return;
    }
    setUploading(true);
    try {
      const po = await api.uploadPDF(file);
      if (po.notice) {
        toast.warning(po.notice);
      } else {
        toast.success(
          `Extracted ${po.po_number || "PO draft"} (${po.line_items.length} line items).`
        );
      }
      onUploaded(po);
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : "Failed to upload and extract PDF.";
      toast.error(msg);
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer.files?.[0];
    void handleFile(file);
  };

  return (
    <div
      onClick={(e) => {
        if ((e.target as HTMLElement).closest("button")) return;
        if (!uploading) inputRef.current?.click();
      }}
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
      className={cn(
        "relative rounded-xl border-2 border-dashed p-6 transition-all bg-[var(--surface)] cursor-pointer",
        dragging
          ? "border-[var(--accent)] bg-[var(--accent-soft)]/50 scale-[1.005]"
          : "border-[var(--border)] hover:border-[var(--accent)]/60"
      )}
    >
      <input
        ref={inputRef}
        type="file"
        accept="application/pdf,.pdf"
        className="hidden"
        onChange={(e) => void handleFile(e.target.files?.[0])}
      />

      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="flex items-start gap-4">
          <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-[var(--accent-soft)] text-[var(--primary)] dark:text-[var(--accent)]">
            {uploading ? (
              <Loader2 className="h-6 w-6 animate-spin" />
            ) : (
              <UploadCloud className="h-6 w-6" />
            )}
          </div>
          <div>
            <h3 className="text-base font-semibold">
              {uploading ? "Uploading PDF..." : "Drop a Purchase Order PDF here"}
            </h3>
            <p className="mt-0.5 text-xs text-[var(--text-muted)]">PDF up to 5 MB</p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <Button
            type="button"
            variant="outline"
            onClick={onManualCreate}
            disabled={uploading || creatingManual}
          >
            {creatingManual ? "Creating..." : "Blank Manual PO"}
          </Button>
          <Button
            type="button"
            onClick={() => inputRef.current?.click()}
            disabled={uploading}
          >
            <FileUp className="h-4 w-4" />
            {uploading ? "Extracting..." : "Select PDF"}
          </Button>
        </div>
      </div>
    </div>
  );
}
