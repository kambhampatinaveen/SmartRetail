import { useState, type ChangeEvent } from "react";
import { Download, FileSpreadsheet, Loader2, Upload } from "lucide-react";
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
import { Label } from "@/components/ui/label";
import { extractApiError } from "@/lib/api";
import { importCatalogDataset, previewCatalogImport } from "@/lib/managerApi";
import type {
  CatalogImportPreviewResponse,
  CatalogImportSummaryResponse,
} from "@/types/manager";

const TARGET_FIELDS: Array<{ key: string; label: string; required?: boolean }> = [
  { key: "barcode", label: "Barcode", required: true },
  { key: "name", label: "Product Name", required: true },
  { key: "brand", label: "Brand" },
  { key: "category", label: "Category" },
  { key: "size", label: "Size / Weight" },
  { key: "image_url", label: "Image URL" },
  { key: "description", label: "Description" },
  { key: "suggested_price", label: "Suggested Price / MRP" },
];

interface CatalogImportDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onImported: () => void | Promise<void>;
}

export function CatalogImportDialog({
  open,
  onOpenChange,
  onImported,
}: CatalogImportDialogProps) {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<CatalogImportPreviewResponse | null>(null);
  const [mapping, setMapping] = useState<Record<string, string | null>>({});
  const [overwriteVerified, setOverwriteVerified] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [importing, setImporting] = useState(false);
  const [summary, setSummary] = useState<CatalogImportSummaryResponse | null>(null);

  const reset = () => {
    setFile(null);
    setPreview(null);
    setMapping({});
    setOverwriteVerified(false);
    setSummary(null);
  };

  const handleClose = (nextOpen: boolean) => {
    if (!nextOpen) reset();
    onOpenChange(nextOpen);
  };

  const handleFileChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const picked = event.target.files?.[0];
    if (!picked) return;
    setSummary(null);
    setPreview(null);
    setFile(picked);
    setPreviewing(true);
    try {
      const result = await previewCatalogImport(picked);
      setPreview(result);
      setMapping(result.suggested_mapping);
    } catch (err) {
      setFile(null);
      toast.error(extractApiError(err, "Could not read file. Use CSV or XLSX up to 20 MB."));
    } finally {
      setPreviewing(false);
      event.target.value = "";
    }
  };

  const handleRunImport = async () => {
    if (!file || !preview) return;
    if (!mapping.barcode || !mapping.name) {
      toast.error("Please map both Barcode and Product Name columns.");
      return;
    }
    setImporting(true);
    try {
      const res = await importCatalogDataset(file, mapping, overwriteVerified);
      setSummary(res);
      toast.success(
        `Import finished: ${res.inserted} inserted, ${res.updated} updated, ${res.invalid} invalid.`
      );
      await onImported();
    } catch (err) {
      toast.error(extractApiError(err, "Import failed."));
    } finally {
      setImporting(false);
    }
  };

  const downloadErrorCsv = () => {
    if (!summary?.error_csv) return;
    const blob = new Blob([summary.error_csv], { type: "text/csv;charset=utf-8;" });
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "catalog-import-issues.csv";
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.URL.revokeObjectURL(url);
  };

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent className="max-w-3xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <FileSpreadsheet className="h-5 w-5" />
            Import Product Catalog
          </DialogTitle>
          <DialogDescription>
            Upload a CSV or XLSX dataset (max 20 MB). Rows are processed in batches of
            500 and upserted idempotently by normalized barcode.
          </DialogDescription>
        </DialogHeader>

        {!summary ? (
          <div className="space-y-5">
            <div className="space-y-1.5">
              <Label htmlFor="catalog-import-file">Select CSV or XLSX file</Label>
              <Input
                id="catalog-import-file"
                type="file"
                accept=".csv,.xlsx"
                onChange={(e) => void handleFileChange(e)}
                disabled={previewing || importing}
              />
            </div>

            {previewing && (
              <p className="flex items-center gap-2 text-sm text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin" />
                Reading columns and sample rows...
              </p>
            )}

            {preview && (
              <>
                <div className="rounded-lg border bg-muted/30 p-3 text-xs text-muted-foreground">
                  <strong className="text-foreground">{preview.filename}</strong> &middot;{" "}
                  ~{preview.total_rows_estimate.toLocaleString("en-IN")} data rows detected
                  &middot; {preview.headers.length} columns
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  {TARGET_FIELDS.map((field) => (
                    <div key={field.key} className="space-y-1">
                      <Label htmlFor={`map-${field.key}`} className="text-xs">
                        {field.label} {field.required ? "*" : "(optional)"}
                      </Label>
                      <select
                        id={`map-${field.key}`}
                        value={mapping[field.key] ?? ""}
                        onChange={(e) =>
                          setMapping((prev) => ({
                            ...prev,
                            [field.key]: e.target.value || null,
                          }))
                        }
                        className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 text-sm"
                      >
                        <option value="">-- Not mapped --</option>
                        {preview.headers.map((h) => (
                          <option key={h} value={h}>
                            {h}
                          </option>
                        ))}
                      </select>
                    </div>
                  ))}
                </div>

                <label className="flex items-center gap-2 text-sm cursor-pointer">
                  <input
                    type="checkbox"
                    checked={overwriteVerified}
                    onChange={(e) => setOverwriteVerified(e.target.checked)}
                    className="h-4 w-4 rounded border-input"
                  />
                  Overwrite entries that a person has manually verified or edited
                </label>

                {preview.sample_rows.length > 0 && (
                  <div className="space-y-1.5">
                    <p className="text-xs font-medium text-muted-foreground">
                      Preview (first {preview.sample_rows.length} rows)
                    </p>
                    <div className="overflow-x-auto rounded-md border">
                      <table className="w-full text-xs">
                        <thead className="bg-muted/50">
                          <tr>
                            {preview.headers.slice(0, 6).map((h) => (
                              <th key={h} className="px-2.5 py-2 text-left font-medium">
                                {h}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody className="divide-y">
                          {preview.sample_rows.map((row, idx) => (
                            <tr key={idx}>
                              {preview.headers.slice(0, 6).map((h) => (
                                <td key={h} className="px-2.5 py-1.5 truncate max-w-[160px]">
                                  {row[h]}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {importing && (
                  <div className="flex items-center gap-2 rounded-md border border-blue-200 bg-blue-50 px-3 py-2 text-sm text-blue-900">
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Importing dataset in batches of 500 rows...
                  </div>
                )}
              </>
            )}

            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => handleClose(false)}>
                Cancel
              </Button>
              <Button
                type="button"
                disabled={!preview || importing || previewing}
                onClick={() => void handleRunImport()}
              >
                <Upload className="h-4 w-4" />
                {importing ? "Importing..." : "Start Import"}
              </Button>
            </DialogFooter>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              {[
                { label: "Rows Read", value: summary.rows_read },
                { label: "Inserted", value: summary.inserted },
                { label: "Updated", value: summary.updated },
                { label: "Skipped", value: summary.skipped },
                { label: "Invalid", value: summary.invalid },
                { label: "Warnings", value: summary.warnings },
              ].map((stat) => (
                <div key={stat.label} className="rounded-lg border p-3">
                  <p className="text-xs text-muted-foreground">{stat.label}</p>
                  <p className="text-2xl font-bold tabular-nums">{stat.value}</p>
                </div>
              ))}
            </div>

            {summary.problem_rows.length > 0 && (
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <p className="text-xs font-medium text-muted-foreground">
                    Issues ({summary.problem_rows.length} shown)
                  </p>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={downloadErrorCsv}
                  >
                    <Download className="h-3.5 w-3.5" />
                    Download Problem Rows CSV
                  </Button>
                </div>
                <div className="max-h-48 overflow-y-auto rounded-md border">
                  <table className="w-full text-xs">
                    <thead className="bg-muted/50 sticky top-0">
                      <tr>
                        <th className="px-2.5 py-2 text-left">Row</th>
                        <th className="px-2.5 py-2 text-left">Barcode</th>
                        <th className="px-2.5 py-2 text-left">Type</th>
                        <th className="px-2.5 py-2 text-left">Reason</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y">
                      {summary.problem_rows.map((r, i) => (
                        <tr key={i}>
                          <td className="px-2.5 py-1.5 tabular-nums">{r.row_number}</td>
                          <td className="px-2.5 py-1.5 font-mono">{r.barcode || "—"}</td>
                          <td className="px-2.5 py-1.5 uppercase">{r.severity}</td>
                          <td className="px-2.5 py-1.5">{r.reason}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            <DialogFooter>
              <Button type="button" variant="outline" onClick={reset}>
                Import Another File
              </Button>
              <Button type="button" onClick={() => handleClose(false)}>
                Done
              </Button>
            </DialogFooter>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
