import { useEffect, useState } from "react";
import { Link2, Loader2, Search } from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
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
import { extractApiError } from "@/lib/api";
import { normalizeBarcode } from "@/lib/barcode";
import {
  fetchCatalogProducts,
  fetchProducts,
  linkCatalogBarcode,
  linkProductBarcode,
} from "@/lib/managerApi";
import type { CatalogProductItem, ProductTableItem } from "@/types/manager";

interface LinkBarcodeDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  barcode: string;
  onLinked: (targetName: string, barcode: string) => void | Promise<void>;
}

export function LinkBarcodeDialog({
  open,
  onOpenChange,
  barcode,
  onLinked,
}: LinkBarcodeDialogProps) {
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(false);
  const [linking, setLinking] = useState(false);
  const [shopHits, setShopHits] = useState<ProductTableItem[]>([]);
  const [catalogHits, setCatalogHits] = useState<CatalogProductItem[]>([]);

  const norm = normalizeBarcode(barcode);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setShopHits([]);
    setCatalogHits([]);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const q = query.trim();
    if (q.length < 2) {
      setShopHits([]);
      setCatalogHits([]);
      return;
    }
    let active = true;
    const timer = window.setTimeout(async () => {
      setLoading(true);
      try {
        const [shopRes, catRes] = await Promise.all([
          fetchProducts({ search: q, status: "active", page_size: 8 }),
          fetchCatalogProducts({ search: q, page_size: 8 }),
        ]);
        if (active) {
          setShopHits(shopRes.items);
          setCatalogHits(catRes.items);
        }
      } catch {
        // ignore transient search errors
      } finally {
        if (active) setLoading(false);
      }
    }, 220);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [open, query]);

  const handleLinkShop = async (item: ProductTableItem) => {
    if (!norm) return;
    setLinking(true);
    try {
      await linkProductBarcode(item.id, norm);
      toast.success(`Linked barcode ${norm} to '${item.name}'.`);
      onOpenChange(false);
      await onLinked(item.name, norm);
    } catch (err) {
      toast.error(extractApiError(err, "Could not link barcode."));
    } finally {
      setLinking(false);
    }
  };

  const handleLinkCatalog = async (entry: CatalogProductItem) => {
    if (!norm) return;
    setLinking(true);
    try {
      await linkCatalogBarcode(entry.id, norm);
      toast.success(`Linked barcode ${norm} to catalog item '${entry.name}'.`);
      onOpenChange(false);
      await onLinked(entry.name, norm);
    } catch (err) {
      toast.error(extractApiError(err, "Could not link barcode."));
    } finally {
      setLinking(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Link2 className="h-4 w-4" />
            Link Barcode to Existing Product
          </DialogTitle>
          <DialogDescription>
            Attach <span className="font-mono font-semibold text-foreground">{norm}</span>{" "}
            to an existing shop product or catalog item. Both barcodes will then find
            the same product.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              autoFocus
              placeholder="Search product name or internal code (e.g. Lay's or SR000076)..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="pl-9"
            />
          </div>

          {loading && (
            <p className="flex items-center gap-2 text-xs text-muted-foreground">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Searching shop and catalog...
            </p>
          )}

          {shopHits.length > 0 && (
            <div className="space-y-1.5">
              <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Active Shop Products
              </p>
              <div className="divide-y rounded-md border">
                {shopHits.map((p) => (
                  <div
                    key={`shop-${p.id}`}
                    className="flex items-center justify-between gap-2 p-2.5 text-sm"
                  >
                    <div className="min-w-0">
                      <p className="font-medium truncate">{p.name}</p>
                      <p className="text-xs text-muted-foreground">{p.category_name}</p>
                    </div>
                    <Button
                      size="sm"
                      disabled={linking}
                      onClick={() => void handleLinkShop(p)}
                    >
                      Link
                    </Button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {catalogHits.length > 0 && (
            <div className="space-y-1.5">
              <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Product Catalog
              </p>
              <div className="divide-y rounded-md border">
                {catalogHits.map((c) => (
                  <div
                    key={`cat-${c.id}`}
                    className="flex items-center justify-between gap-2 p-2.5 text-sm"
                  >
                    <div className="min-w-0">
                      <p className="font-medium truncate">{c.name}</p>
                      <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                        <span className="font-mono">{c.barcode}</span>
                        <Badge variant="outline" className="text-[10px]">
                          {c.shop_status === "in_shop" ? "In shop" : "Catalog"}
                        </Badge>
                      </div>
                    </div>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={linking}
                      onClick={() => void handleLinkCatalog(c)}
                    >
                      Link
                    </Button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {!loading && query.trim().length >= 2 && shopHits.length === 0 && catalogHits.length === 0 && (
            <p className="text-center text-xs text-muted-foreground py-4">
              No matching shop or catalog products found.
            </p>
          )}
        </div>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
