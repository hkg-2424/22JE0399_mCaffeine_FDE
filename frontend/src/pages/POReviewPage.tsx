import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Code2,
  Download,
  ExternalLink,
  FileText,
  Info,
  Plus,
  RefreshCw,
  Save,
  ScanText,
  Send,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import { AppShell } from "@/components/AppShell";
import { DeleteDraftDialog } from "@/components/DeleteDraftDialog";
import { StatusBadge } from "@/components/StatusBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import {
  api,
  ApiError,
  formatExtractionMethod,
  formatINRPlainFromNumber,
  formatQuantityPlain,
  parseNumericInput,
} from "@/lib/api";
import { cn } from "@/lib/utils";
import type { PurchaseOrder } from "@/types/po";

interface EditableRow {
  sku: string;
  description: string;
  quantity: string;
  unit_price: string;
  line_total: string;
}

export function POReviewPage() {
  const { id } = useParams<{ id: string }>();
  const poId = Number(id);
  const navigate = useNavigate();

  const [po, setPO] = useState<PurchaseOrder | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [reextracting, setReextracting] = useState(false);
  const [runningOcr, setRunningOcr] = useState(false);
  const [manualFallbackChosen, setManualFallbackChosen] = useState(false);
  const [showJsonPreview, setShowJsonPreview] = useState(false);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);

  const [poNumber, setPoNumber] = useState("");
  const [poDate, setPoDate] = useState("");
  const [vendorName, setVendorName] = useState("");
  const [documentTotal, setDocumentTotal] = useState("");
  const [submitRemark, setSubmitRemark] = useState("");
  const [rows, setRows] = useState<EditableRow[]>([]);

  const hydrateFromPO = useCallback((loaded: PurchaseOrder) => {
    setPO(loaded);
    setPoNumber(loaded.po_number || "");
    setPoDate(loaded.po_date_display || "");
    setVendorName(loaded.vendor_name || "");
    setDocumentTotal(loaded.document_total_inr || "");
    setRows(
      loaded.line_items.map((li) => ({
        sku: li.sku || "",
        description: li.description || "",
        quantity: formatQuantityPlain(li.quantity),
        unit_price: li.unit_price_inr || "",
        line_total: li.line_total_inr || "",
      }))
    );
  }, []);

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const loaded = await api.getPO(poId);
        if (!active) return;
        if (!loaded.permissions.can_edit) {
          toast.info("This PO is locked or read-only; opening detail view.");
          navigate(`/pos/${poId}`, { replace: true });
          return;
        }
        hydrateFromPO(loaded);
      } catch (err) {
        if (!active) return;
        toast.error(err instanceof ApiError ? err.message : "Purchase order not found.");
        navigate("/dashboard", { replace: true });
      } finally {
        if (active) setLoading(false);
      }
    };
    void load();
    return () => {
      active = false;
    };
  }, [hydrateFromPO, navigate, poId]);

  const liveMath = useMemo(() => {
    const rowDetails = rows.map((row) => {
      const q = parseNumericInput(row.quantity);
      const u = parseNumericInput(row.unit_price);
      const lt = parseNumericInput(row.line_total);
      const validNums =
        Number.isFinite(q) && q > 0 && Number.isFinite(u) && u > 0 && Number.isFinite(lt) && lt > 0;
      const computedPaise =
        Number.isFinite(q) && q > 0 && Number.isFinite(u) && u > 0
          ? Math.round(q * u * 100)
          : NaN;
      const linePaise = Number.isFinite(lt) && lt > 0 ? Math.round(lt * 100) : NaN;
      const contributedPaise = Number.isFinite(linePaise)
        ? linePaise
        : Number.isFinite(computedPaise)
          ? computedPaise
          : 0;

      if (!validNums || !row.description.trim()) {
        return {
          contributedPaise,
          hasError: true,
          check: {
            valid: false,
            computedDisplay: Number.isFinite(computedPaise)
              ? formatINRPlainFromNumber(computedPaise / 100)
              : "—",
            badge: "Invalid (> 0)",
          },
        };
      }
      const diffPaise = Math.abs(computedPaise - linePaise);
      if (diffPaise <= 100) {
        return {
          contributedPaise,
          hasError: false,
          check: {
            valid: true,
            computedDisplay: formatINRPlainFromNumber(computedPaise / 100),
            badge: "OK",
          },
        };
      }
      return {
        contributedPaise,
        hasError: true,
        check: {
          valid: false,
          computedDisplay: formatINRPlainFromNumber(computedPaise / 100),
          badge: `Diff ${formatINRPlainFromNumber(diffPaise / 100)}`,
        },
      };
    });

    const rowChecks = rowDetails.map((d) => d.check);
    const sumPaise = rowDetails.reduce((acc, d) => acc + d.contributedPaise, 0);
    const rowErrorCount = rowDetails.filter((d) => d.hasError).length;

    const printedVal = parseNumericInput(documentTotal);
    const printedPaise = Number.isFinite(printedVal) ? Math.round(printedVal * 100) : NaN;
    const hasRows = rows.length > 0;
    const discrepancyPaise =
      hasRows && Number.isFinite(printedPaise) ? printedPaise - sumPaise : NaN;
    const totalsMatch =
      hasRows && Number.isFinite(discrepancyPaise) ? Math.abs(discrepancyPaise) <= 100 : null;

    return {
      rowChecks,
      rowErrorCount,
      hasRows,
      printedPaise,
      sumPaise,
      discrepancyPaise,
      totalsMatch,
    };
  }, [documentTotal, rows]);

  const updateRow = (index: number, patch: Partial<EditableRow>) => {
    setRows((prev) => prev.map((r, i) => (i === index ? { ...r, ...patch } : r)));
  };

  const addRow = () => {
    setRows((prev) => [
      ...prev,
      { sku: "", description: "", quantity: "", unit_price: "", line_total: "" },
    ]);
  };

  const removeRow = (index: number) => {
    setRows((prev) => prev.filter((_, i) => i !== index));
  };

  const handleSave = async (andSubmit: boolean) => {
    setSaving(true);
    try {
      const updated = await api.updatePO(poId, {
        po_number: poNumber || null,
        po_date: poDate || null,
        vendor_name: vendorName || null,
        document_total: documentTotal || null,
        line_items: rows.filter(
          (r) => r.sku || r.description || r.quantity || r.unit_price || r.line_total
        ),
      });
      hydrateFromPO(updated);

      if (andSubmit) {
        await api.submitPO(poId, submitRemark);
        toast.success("Purchase order validated and submitted for Finance approval.");
        navigate(`/pos/${poId}`);
        return;
      }

      if (updated.validation.is_valid) {
        toast.success("Draft saved. All checks passed — ready to submit.");
      } else {
        toast.warning("Draft saved, but validation issues remain before submission.");
      }
    } catch (err) {
      if (err instanceof ApiError) {
        toast.error(err.message);
        // Refresh validation state from server if update succeeded before submit failed
        try {
          const fresh = await api.getPO(poId);
          hydrateFromPO(fresh);
        } catch {
          // ignore secondary refresh error
        }
      } else {
        toast.error("Failed to save purchase order.");
      }
    } finally {
      setSaving(false);
    }
  };

  const handleReextract = async () => {
    setReextracting(true);
    try {
      const refreshed = await api.reextractPO(poId);
      hydrateFromPO(refreshed);
      if (refreshed.notice) toast.warning(refreshed.notice);
      else toast.success("Re-extracted header and line items from original PDF.");
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Failed to re-extract PDF.");
    } finally {
      setReextracting(false);
    }
  };

  const handleRunNvidiaOcr = async (forceRescan = false) => {
    setRunningOcr(true);
    try {
      const refreshed = await api.runNvidiaOcr(poId, forceRescan);
      hydrateFromPO(refreshed);
      if (refreshed.ocr_succeeded === false || refreshed.fallback_to_manual) {
        setManualFallbackChosen(true);
        toast.warning(
          refreshed.notice ||
            "NVIDIA OCR did not return usable fields. Original PDF is preserved — please enter details manually."
        );
      } else {
        setManualFallbackChosen(false);
        toast.success(
          refreshed.notice ||
            "Extracted PO fields with NVIDIA Nemotron OCR. Verify numbers before submitting."
        );
      }
    } catch (err) {
      toast.error(
        err instanceof ApiError ? err.message : "NVIDIA OCR request failed. Enter details manually."
      );
    } finally {
      setRunningOcr(false);
    }
  };

  const liveCompatibleJson = useMemo(
    () => ({
      po_number: poNumber.trim() || null,
      po_date: poDate.trim() || null,
      vendor_name: vendorName.trim() || null,
      document_total: (() => {
        const v = parseNumericInput(documentTotal);
        return Number.isFinite(v) ? Number(v.toFixed(2)) : null;
      })(),
      line_items: rows
        .filter((r) => r.sku || r.description || r.quantity || r.unit_price || r.line_total)
        .map((r) => {
          const q = parseNumericInput(r.quantity);
          const u = parseNumericInput(r.unit_price);
          const lt = parseNumericInput(r.line_total);
          return {
            sku: r.sku.trim() || null,
            item_name: r.description.trim(),
            count: Number.isFinite(q) ? q : null,
            unit_price: Number.isFinite(u) ? Number(u.toFixed(2)) : null,
            line_total: Number.isFinite(lt) ? Number(lt.toFixed(2)) : null,
          };
        }),
    }),
    [documentTotal, poDate, poNumber, rows, vendorName]
  );

  const handleDownloadJson = () => {
    const blob = new Blob([JSON.stringify(liveCompatibleJson, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${(poNumber || `po-${poId}`).replace(/[^A-Za-z0-9_-]/g, "_")}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const lastRejection = po?.action_history
    .slice()
    .reverse()
    .find((h) => h.action === "REJECT");

  return (
    <AppShell activeTab="mine">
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
                <h1 className="text-xl font-display font-bold">
                  Review {po.po_number || `Draft #${po.id}`}
                </h1>
                <StatusBadge status={po.status} />
                <Badge variant="accent">
                  {formatExtractionMethod(po.extraction_method, po.extraction_method_label)}
                </Badge>
                {po.original_filename && (
                  <span className="text-xs font-mono-num text-[var(--text-muted)]">
                    {po.original_filename}
                  </span>
                )}
              </div>
            )}
          </div>

          {!loading && po && (
            <div className="flex flex-wrap items-center gap-2">
              {po.has_pdf && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={handleReextract}
                  disabled={reextracting || saving}
                >
                  <RefreshCw className={cn("h-3.5 w-3.5", reextracting && "animate-spin")} />
                  Re-extract from PDF
                </Button>
              )}
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate(`/pos/${po.id}`)}
              >
                Detail &amp; Audit History
              </Button>
              {po.permissions.can_delete && (
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={() => setDeleteDialogOpen(true)}
                  disabled={saving}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Delete Draft
                </Button>
              )}
            </div>
          )}
        </div>

        {loading || !po ? (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
            <Skeleton className="lg:col-span-5 h-[560px]" />
            <Skeleton className="lg:col-span-7 h-[560px]" />
          </div>
        ) : (
          <>
            {po.status === "REJECTED" && lastRejection && (
              <div className="rounded-xl border border-rose-500/30 bg-[var(--danger-bg)] p-4 text-sm text-[var(--danger)] flex items-start gap-3">
                <AlertTriangle className="h-5 w-5 shrink-0 mt-0.5" />
                <div>
                  <div className="font-semibold">
                    Rejected by {lastRejection.actor_username} ({lastRejection.server_timestamp_ist})
                  </div>
                  <div className="mt-0.5">{lastRejection.remark}</div>
                </div>
              </div>
            )}

            {(po.extraction_method === "manual" ||
              (po.extraction_method === "text_layer" &&
                (!po.po_number ||
                  po.document_total_paise === null ||
                  po.line_items.length === 0))) &&
              po.has_pdf &&
              !manualFallbackChosen && (
                <div
                  className="rounded-xl border border-amber-500/35 bg-[var(--warning-bg)] p-4 text-sm text-[var(--warning)] space-y-3"
                  data-testid="nvidia-ocr-consent-prompt"
                >
                  <div className="flex items-start gap-3">
                    <ScanText className="h-5 w-5 shrink-0 mt-0.5" />
                    <div className="space-y-1">
                      <div className="font-semibold">
                        {po.extraction_method === "manual"
                          ? "Unreadable PDF Text Layer — Choose Extraction Method"
                          : "Incomplete PyMuPDF Extraction — Optional AI OCR Available"}
                      </div>
                      <p className="text-xs leading-relaxed">
                        {po.extraction_method === "manual"
                          ? "This document contains an unreadable text layer. You can use NVIDIA-powered OCR to extract its contents or enter the details manually."
                          : "PyMuPDF could not extract all structured header fields or line items from this PDF layout. You can run NVIDIA-powered OCR to extract item names and counts or enter the details manually."}
                      </p>
                    <p className="text-[11px] opacity-90">
                      Consent notice: Choosing{" "}
                      <strong>Extract using OCR</strong> transmits rendered page images (up to 2
                      pages) to NVIDIA OCR and, if deterministic parsing of the OCR table is
                      incomplete, sends the extracted OCR text to NVIDIA&apos;s secondary text LLM
                      (`nvidia/nemotron-3.5-lightning-30b-a3b`) for JSON structuring.
                      {!po.ocr_configured &&
                        " (NVIDIA OCR is currently unavailable on the server; manual fallback will remain active.)"}
                    </p>
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2 pl-8">
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => void handleRunNvidiaOcr(false)}
                    disabled={runningOcr || saving}
                  >
                    <ScanText className={cn("h-3.5 w-3.5", runningOcr && "animate-pulse")} />
                    {runningOcr
                      ? "Running Extraction..."
                      : po.has_cached_ocr
                        ? "Retry Parsing (Cached OCR)"
                        : "Extract using OCR"}
                  </Button>
                  {po.has_cached_ocr && (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => void handleRunNvidiaOcr(true)}
                      disabled={runningOcr || saving}
                    >
                      Re-scan PDF with NVIDIA OCR
                    </Button>
                  )}
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => setManualFallbackChosen(true)}
                    disabled={runningOcr || saving}
                  >
                    Enter details manually
                  </Button>
                </div>
              </div>
            )}

            {po.extraction_method === "manual" &&
              (manualFallbackChosen || !po.has_pdf) && (
                <div className="rounded-xl border border-amber-500/30 bg-[var(--warning-bg)] p-4 text-sm text-[var(--warning)] flex flex-wrap items-start justify-between gap-3">
                  <div className="flex items-start gap-3">
                    <Info className="h-5 w-5 shrink-0 mt-0.5" />
                    <div>
                      <div className="font-semibold">Manual Entry Mode (Editable Draft)</div>
                      <div className="text-xs mt-0.5">
                        {rows.length === 0
                          ? po.notice ||
                            "This PDF has no usable digital text layer. Enter item names, counts, and prices manually below."
                          : "All manually entered header fields, item names, and item counts remain editable below until submission."}
                      </div>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {po.has_pdf && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => setManualFallbackChosen(false)}
                      >
                        <ScanText className="h-3.5 w-3.5" />
                        Scan with NVIDIA OCR
                      </Button>
                    )}
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => setShowJsonPreview((v) => !v)}
                    >
                      <Code2 className="h-3.5 w-3.5" />
                      {showJsonPreview ? "Hide JSON" : "View JSON"}
                    </Button>
                  </div>
                </div>
              )}

            {(po.extraction_method === "nvidia_ocr" ||
              po.extraction_method === "nvidia_ocr_llm") && (
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-muted)] p-4 text-sm space-y-2.5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex items-start gap-3">
                    <ScanText className="h-5 w-5 text-[var(--accent)] shrink-0 mt-0.5" />
                    <div>
                      <div className="font-semibold">
                        {po.extraction_method === "nvidia_ocr_llm"
                          ? "Extracted via NVIDIA OCR + Text LLM"
                          : "Extracted via AI OCR — NVIDIA Nemotron"}
                      </div>
                      <div className="text-xs text-[var(--text-muted)] mt-0.5">
                        {po.notice ||
                          "All OCR-extracted item names, counts, and prices remain fully editable below. Review against the PDF preview before saving or submitting."}
                      </div>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {po.has_pdf && po.has_cached_ocr && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => void handleRunNvidiaOcr(false)}
                        disabled={runningOcr || saving}
                      >
                        <RefreshCw className={cn("h-3.5 w-3.5", runningOcr && "animate-spin")} />
                        Retry Parsing (Cached OCR)
                      </Button>
                    )}
                    {po.has_pdf && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => void handleRunNvidiaOcr(true)}
                        disabled={runningOcr || saving}
                      >
                        <ScanText className={cn("h-3.5 w-3.5", runningOcr && "animate-pulse")} />
                        {runningOcr ? "Re-running NVIDIA OCR..." : "Re-run NVIDIA OCR"}
                      </Button>
                    )}
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => setShowJsonPreview((v) => !v)}
                    >
                      <Code2 className="h-3.5 w-3.5" />
                      {showJsonPreview ? "Hide JSON" : "View JSON"}
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={handleDownloadJson}
                    >
                      <Download className="h-3.5 w-3.5" />
                      Download JSON
                    </Button>
                  </div>
                </div>
              </div>
            )}

            {showJsonPreview && (
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                    Compatible PO JSON (Item Names &amp; Counts — Reflects Live Edits)
                  </div>
                  <Button type="button" variant="outline" size="sm" onClick={handleDownloadJson}>
                    <Download className="h-3.5 w-3.5" />
                    Download .json
                  </Button>
                </div>
                <pre className="max-h-64 overflow-auto rounded-lg bg-[var(--surface-muted)] p-3 text-xs font-mono-num">
                  {JSON.stringify(liveCompatibleJson, null, 2)}
                </pre>
              </div>
            )}

            {!po.validation.is_valid ? (
              <div className="rounded-xl border border-amber-500/40 bg-[var(--warning-bg)] p-4 text-sm text-[var(--warning)]">
                <div className="font-semibold mb-1">
                  Server Validation Findings (submission blocked until resolved):
                </div>
                <ul className="list-disc pl-5 space-y-0.5 text-xs">
                  {Object.entries(po.validation.field_errors).map(([k, msg]) => (
                    <li key={k}>
                      <strong>{k}:</strong> {msg}
                    </li>
                  ))}
                  {po.validation.general_errors
                    .filter((m) => !Object.values(po.validation.field_errors).includes(m))
                    .map((msg, idx) => (
                      <li key={idx}>{msg}</li>
                    ))}
                </ul>
              </div>
            ) : !liveMath.hasRows ? (
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-muted)] p-3.5 text-sm flex items-center gap-2.5">
                <Info className="h-4 w-4 text-[var(--accent)] shrink-0" />
                <span>
                  <strong>Line items not checked:</strong> Header fields are valid. Add line items for full row-level math verification, or submit as a header-only PO.
                </span>
              </div>
            ) : (
              <div className="rounded-xl border border-emerald-500/30 bg-[var(--success-bg)] p-3.5 text-sm text-[var(--success)] flex items-center gap-2.5">
                <CheckCircle2 className="h-4 w-4 shrink-0" />
                <span>
                  <strong>All financial checks passed:</strong> Every row and printed total reconcile within ₹1.00.
                </span>
              </div>
            )}

            <div className="grid grid-cols-1 xl:grid-cols-12 gap-5 items-start">
              {/* Side-by-Side PDF Preview Pane */}
              {po.has_pdf && (
                <Card className="xl:col-span-4 overflow-hidden xl:sticky xl:top-20">
                  <div className="flex items-center justify-between border-b border-[var(--border)] bg-[var(--surface-muted)] px-4 py-2.5">
                    <div className="flex items-center gap-2 text-xs font-semibold">
                      <FileText className="h-4 w-4 text-[var(--accent)]" />
                      Original Uploaded PDF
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

              {/* Editable Review Form & Row Math Checks */}
              <Card className={po.has_pdf ? "xl:col-span-8" : "xl:col-span-12"}>
                <CardContent className="p-5 space-y-6">
                  <div>
                    <h2 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-3">
                      Header Details
                    </h2>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                      <div>
                        <label className="block text-xs font-medium text-[var(--text-muted)] mb-1">
                          PO Number *
                        </label>
                        <Input
                          value={poNumber}
                          onChange={(e) => setPoNumber(e.target.value)}
                          placeholder="e.g. PO-2026-001"
                          className={cn(
                            "font-mono-num",
                            po.validation.field_errors.po_number && "border-rose-500"
                          )}
                        />
                        {po.validation.field_errors.po_number && (
                          <p className="mt-1 text-xs text-[var(--danger)]">
                            {po.validation.field_errors.po_number}
                          </p>
                        )}
                      </div>

                      <div>
                        <label className="block text-xs font-medium text-[var(--text-muted)] mb-1">
                          PO Date (DD-MM-YYYY) *
                        </label>
                        <Input
                          value={poDate}
                          onChange={(e) => setPoDate(e.target.value)}
                          placeholder="DD-MM-YYYY"
                          className={cn(
                            "font-mono-num",
                            po.validation.field_errors.po_date && "border-rose-500"
                          )}
                        />
                        {po.validation.field_errors.po_date && (
                          <p className="mt-1 text-xs text-[var(--danger)]">
                            {po.validation.field_errors.po_date}
                          </p>
                        )}
                      </div>

                      <div>
                        <label className="block text-xs font-medium text-[var(--text-muted)] mb-1">
                          Vendor Name *
                        </label>
                        <Input
                          value={vendorName}
                          onChange={(e) => setVendorName(e.target.value)}
                          placeholder="Vendor / Supplier Name"
                          className={cn(
                            po.validation.field_errors.vendor_name && "border-rose-500"
                          )}
                        />
                        {po.validation.field_errors.vendor_name && (
                          <p className="mt-1 text-xs text-[var(--danger)]">
                            {po.validation.field_errors.vendor_name}
                          </p>
                        )}
                      </div>

                      <div>
                        <label className="block text-xs font-medium text-[var(--text-muted)] mb-1">
                          Printed PO Total (INR) *
                        </label>
                        <Input
                          value={documentTotal}
                          onChange={(e) => setDocumentTotal(e.target.value)}
                          placeholder="e.g. 254200.00"
                          className={cn(
                            "text-right font-mono-num",
                            po.validation.field_errors.document_total && "border-rose-500"
                          )}
                        />
                        {po.validation.field_errors.document_total && (
                          <p className="mt-1 text-xs text-[var(--danger)]">
                            {po.validation.field_errors.document_total}
                          </p>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Line Items Table */}
                  <div className="space-y-3">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <h2 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                          Line Items
                        </h2>
                        <Badge>{rows.length}</Badge>
                      </div>
                      <Button type="button" variant="outline" size="sm" onClick={addRow}>
                        <Plus className="h-3.5 w-3.5" />
                        Add Row
                      </Button>
                    </div>

                    <div className="overflow-x-auto rounded-lg border border-[var(--border)]">
                      <table className="w-full text-xs">
                        <thead className="border-b border-[var(--border)] bg-[var(--surface-muted)] text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                          <tr>
                            <th className="px-2.5 py-2 text-left">SKU</th>
                            <th className="px-2.5 py-2 text-left">Item Name / Description</th>
                            <th className="px-2.5 py-2 text-right">Count (Qty)</th>
                            <th className="px-2.5 py-2 text-right">Unit Price (₹)</th>
                            <th className="px-2.5 py-2 text-right">Line Total (₹)</th>
                            <th className="px-2.5 py-2 text-right">Row Check (Qty×Unit)</th>
                            <th className="px-2 py-2"></th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[var(--border)]">
                          {rows.length === 0 ? (
                            <tr>
                              <td
                                colSpan={7}
                                className="px-4 py-6 text-center text-[var(--text-muted)]"
                              >
                                No line items yet. Click <strong>+ Add Row</strong> to enter line items.
                              </td>
                            </tr>
                          ) : (
                            rows.map((row, idx) => {
                              const check = liveMath.rowChecks[idx];
                              return (
                                <tr
                                  key={idx}
                                  className={cn(
                                    !check?.valid && "bg-[var(--danger-bg)]/45"
                                  )}
                                >
                                  <td className="p-1.5 min-w-[82px]">
                                    <Input
                                      value={row.sku}
                                      onChange={(e) => updateRow(idx, { sku: e.target.value })}
                                      placeholder="SKU"
                                      className="h-8 px-2 text-xs font-mono-num"
                                    />
                                  </td>
                                  <td className="p-1.5 min-w-[170px]">
                                    <Input
                                      value={row.description}
                                      onChange={(e) =>
                                        updateRow(idx, { description: e.target.value })
                                      }
                                      placeholder="Item description"
                                      className="h-8 px-2 text-xs"
                                    />
                                  </td>
                                  <td className="p-1.5 min-w-[68px]">
                                    <Input
                                      value={row.quantity}
                                      onChange={(e) =>
                                        updateRow(idx, { quantity: e.target.value })
                                      }
                                      placeholder="0"
                                      className="h-8 px-2 text-xs text-right font-mono-num"
                                    />
                                  </td>
                                  <td className="p-1.5 min-w-[92px]">
                                    <Input
                                      value={row.unit_price}
                                      onChange={(e) =>
                                        updateRow(idx, { unit_price: e.target.value })
                                      }
                                      placeholder="0.00"
                                      className="h-8 px-2 text-xs text-right font-mono-num"
                                    />
                                  </td>
                                  <td className="p-1.5 min-w-[104px]">
                                    <Input
                                      value={row.line_total}
                                      onChange={(e) =>
                                        updateRow(idx, { line_total: e.target.value })
                                      }
                                      placeholder="0.00"
                                      className="h-8 px-2 text-xs text-right font-mono-num"
                                    />
                                  </td>
                                  <td className="p-1.5 text-right whitespace-nowrap">
                                    <div className="font-mono-num font-medium">
                                      {check?.computedDisplay}
                                    </div>
                                    <Badge variant={check?.valid ? "approved" : "rejected"}>
                                      {check?.badge}
                                    </Badge>
                                  </td>
                                  <td className="p-1.5 text-center">
                                    <button
                                      type="button"
                                      onClick={() => removeRow(idx)}
                                      className="rounded-md p-1.5 text-[var(--text-muted)] hover:bg-[var(--danger-bg)] hover:text-[var(--danger)] cursor-pointer"
                                      title="Remove row"
                                    >
                                      <Trash2 className="h-3.5 w-3.5" />
                                    </button>
                                  </td>
                                </tr>
                              );
                            })
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  {/* Reconciliation Summary */}
                  <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-muted)] p-4">
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-center">
                      <div>
                        <div className="text-xs text-[var(--text-muted)]">Printed Total</div>
                        <div className="mt-0.5 font-mono-num text-base font-bold">
                          {Number.isFinite(liveMath.printedPaise)
                            ? formatINRPlainFromNumber(liveMath.printedPaise / 100)
                            : "—"}
                        </div>
                      </div>
                      <div>
                        <div className="text-xs text-[var(--text-muted)]">Calculated Line Sum</div>
                        <div className="mt-0.5 font-mono-num text-base font-bold">
                          {liveMath.hasRows
                            ? formatINRPlainFromNumber(liveMath.sumPaise / 100)
                            : "Line items not checked"}
                        </div>
                      </div>
                      <div>
                        <div className="text-xs text-[var(--text-muted)]">Discrepancy</div>
                        <div
                          className={cn(
                            "mt-0.5 font-mono-num text-base font-bold",
                            liveMath.totalsMatch === false && "text-[var(--danger)]",
                            liveMath.totalsMatch === true && "text-[var(--success)]"
                          )}
                        >
                          {Number.isFinite(liveMath.discrepancyPaise)
                            ? formatINRPlainFromNumber(liveMath.discrepancyPaise / 100)
                            : "—"}
                        </div>
                      </div>
                    </div>
                    {(liveMath.rowErrorCount > 0 || liveMath.totalsMatch === false) && (
                      <div className="mt-2 text-center text-xs font-medium text-[var(--danger)]">
                        {liveMath.rowErrorCount > 0 &&
                          `${liveMath.rowErrorCount} row(s) have invalid numbers or math mismatches. `}
                        {liveMath.totalsMatch === false &&
                          "Printed total differs from calculated line sum by more than ₹1.00."}
                      </div>
                    )}
                  </div>

                  <div className="space-y-3 pt-1">
                    <div>
                      <label className="block text-xs font-medium text-[var(--text-muted)] mb-1">
                        Submission Note (optional)
                      </label>
                      <Input
                        value={submitRemark}
                        onChange={(e) => setSubmitRemark(e.target.value)}
                        placeholder="Optional note for the Finance approver"
                      />
                    </div>

                    <div className="flex flex-wrap items-center justify-end gap-2.5">
                      <Button
                        type="button"
                        variant="outline"
                        onClick={() => void handleSave(false)}
                        disabled={saving}
                      >
                        <Save className="h-4 w-4" />
                        Save Draft
                      </Button>
                      <Button
                        type="button"
                        onClick={() => void handleSave(true)}
                        disabled={saving}
                      >
                        <Send className="h-4 w-4" />
                        {po.status === "REJECTED"
                          ? "Save & Resubmit PO"
                          : "Save & Submit for Approval"}
                      </Button>
                    </div>
                  </div>
                </CardContent>
              </Card>
            </div>
          </>
        )}
      </div>
      <DeleteDraftDialog
        po={po}
        open={deleteDialogOpen}
        onClose={() => setDeleteDialogOpen(false)}
        onDeleted={() => navigate("/dashboard", { replace: true })}
      />
    </AppShell>
  );
}
