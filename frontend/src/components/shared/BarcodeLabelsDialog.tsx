import { useEffect, useRef, useState } from "react";
import JsBarcode from "jsbarcode";
import { Printer } from "lucide-react";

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
import { formatCurrency } from "@/lib/managerApi";

export interface LabelItem {
  id: string;
  name: string;
  price: string | number | null;
  barcode: string;
}

function Code128Svg({ value }: { value: string }) {
  const svgRef = useRef<SVGSVGElement | null>(null);

  useEffect(() => {
    if (!svgRef.current || !value) return;
    try {
      JsBarcode(svgRef.current, value, {
        format: "CODE128",
        width: 1.6,
        height: 44,
        displayValue: false,
        margin: 4,
        background: "#ffffff",
        lineColor: "#111111",
      });
    } catch {
      // ignore invalid barcode characters gracefully
    }
  }, [value]);

  return <svg ref={svgRef} className="mx-auto max-w-full" />;
}

interface BarcodeLabelsDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  items: LabelItem[];
}

export function BarcodeLabelsDialog({
  open,
  onOpenChange,
  items,
}: BarcodeLabelsDialogProps) {
  const [copies, setCopies] = useState(1);

  const expanded: LabelItem[] = [];
  const safeCopies = Math.max(1, Math.min(50, Number.isFinite(copies) ? copies : 1));
  for (const item of items) {
    if (!item.barcode) continue;
    for (let i = 0; i < safeCopies; i++) {
      expanded.push({ ...item, id: `${item.id}-${i}` });
    }
  }

  const handlePrint = () => {
    window.print();
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-4xl max-h-[90vh] overflow-y-auto print:max-w-none print:max-h-none print:overflow-visible print:border-0 print:shadow-none">
        <style>{`
          @media print {
            body * { visibility: hidden !important; }
            #smartretail-label-sheet, #smartretail-label-sheet * {
              visibility: visible !important;
            }
            #smartretail-label-sheet {
              position: fixed;
              inset: 0;
              width: 210mm;
              padding: 8mm;
              background: #fff !important;
              display: grid !important;
              grid-template-columns: repeat(3, 1fr) !important;
              gap: 4mm !important;
              align-content: start !important;
            }
            .sr-label-card {
              break-inside: avoid;
              page-break-inside: avoid;
            }
          }
        `}</style>

        <DialogHeader className="print:hidden">
          <DialogTitle>Print Code 128 Barcode Labels</DialogTitle>
          <DialogDescription>
            Preview A4 label sheet with cut-friendly spacing. Scan printed labels with
            the camera scanner or a USB scanner.
          </DialogDescription>
        </DialogHeader>

        <div className="flex flex-wrap items-end justify-between gap-3 border-b pb-3 print:hidden">
          <div className="space-y-1">
            <Label htmlFor="label-copies">Copies per product</Label>
            <Input
              id="label-copies"
              type="number"
              min={1}
              max={50}
              value={copies}
              onChange={(e) => setCopies(parseInt(e.target.value, 10) || 1)}
              className="w-28"
            />
          </div>
          <p className="text-xs text-muted-foreground">
            {items.length} product(s) &times; {safeCopies} ={" "}
            <strong>{expanded.length}</strong> label(s)
          </p>
        </div>

        {expanded.length === 0 ? (
          <p className="p-8 text-center text-sm text-muted-foreground">
            No products with barcodes selected.
          </p>
        ) : (
          <div
            id="smartretail-label-sheet"
            className="grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-3 bg-white p-2"
          >
            {expanded.map((lbl) => (
              <div
                key={lbl.id}
                className="sr-label-card flex flex-col items-center justify-between rounded border border-dashed border-neutral-400 bg-white p-3 text-center text-neutral-900"
              >
                <p className="text-xs font-semibold leading-tight line-clamp-2 w-full">
                  {lbl.name}
                </p>
                {lbl.price !== null && lbl.price !== "" && (
                  <p className="text-sm font-bold tabular-nums mt-0.5">
                    {formatCurrency(lbl.price)}
                  </p>
                )}
                <div className="my-1 w-full">
                  <Code128Svg value={lbl.barcode} />
                </div>
                <p className="font-mono text-[11px] font-semibold tracking-wider">
                  {lbl.barcode}
                </p>
              </div>
            ))}
          </div>
        )}

        <DialogFooter className="print:hidden">
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Close
          </Button>
          <Button
            type="button"
            disabled={expanded.length === 0}
            onClick={handlePrint}
          >
            <Printer className="h-4 w-4" />
            Print Labels
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
