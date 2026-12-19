import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Database,
  ImagePlus,
  Pencil,
  Plus,
  Printer,
  Search,
  Trash2,
  Upload,
} from "lucide-react";
import { toast } from "sonner";

import { CatalogImportDialog } from "@/components/manager/CatalogImportDialog";
import { BarcodeLabelsDialog, type LabelItem } from "@/components/shared/BarcodeLabelsDialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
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
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { extractApiError } from "@/lib/api";
import {
  deleteCatalogProduct,
  fetchCatalogProducts,
  linkCatalogBarcode,
  resolveMediaUrl,
  unlinkCatalogBarcode,
  updateCatalogProduct,
} from "@/lib/managerApi";
import { normalizeBarcode } from "@/lib/barcode";
import type {
  BarcodeEntry,
  CatalogProductItem,
  CatalogShopStatus,
  CatalogSource,
  Category,
} from "@/types/manager";

const SOURCE_LABELS: Record<CatalogSource, string> = {
  import: "IMPORT",
  external_api: "ONLINE",
  manual: "MANUAL",
};

interface ProductCatalogTabProps {
  mode: "manager" | "employee";
  categories: Category[];
  onAddToShop: (entry: CatalogProductItem) => void;
  onViewShopProduct?: (shopProductId: number, status: CatalogShopStatus) => void;
  onCountChange?: (total: number) => void;
}

export function ProductCatalogTab({
  mode,
  categories,
  onAddToShop,
  onViewShopProduct,
  onCountChange,
}: ProductCatalogTabProps) {
  const [items, setItems] = useState<CatalogProductItem[]>([]);
  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | CatalogShopStatus>("all");
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [total, setTotal] = useState(0);
  const [counts, setCounts] = useState({
    total_in_catalog: 0,
    in_shop_count: 0,
    past_count: 0,
    not_stocked_count: 0,
  });
  const [loading, setLoading] = useState(true);

  const [importOpen, setImportOpen] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [labelDialogOpen, setLabelDialogOpen] = useState(false);
  const [labelItems, setLabelItems] = useState<LabelItem[]>([]);

  const [editing, setEditing] = useState<CatalogProductItem | null>(null);
  const [editBarcodes, setEditBarcodes] = useState<BarcodeEntry[]>([]);
  const [newCatalogBc, setNewCatalogBc] = useState("");
  const [bcBusy, setBcBusy] = useState(false);
  const [editForm, setEditForm] = useState({
    name: "",
    brand: "",
    size_label: "",
    suggested_category_id: "",
    suggested_price: "",
    image_url: "",
    description: "",
  });
  const [savingEdit, setSavingEdit] = useState(false);

  const [deleteTarget, setDeleteTarget] = useState<CatalogProductItem | null>(null);
  const [deleting, setDeleting] = useState(false);

  const loadCatalog = useCallback(async () => {
    setLoading(true);
    try {
      const data = await fetchCatalogProducts({
        search: search.trim() || undefined,
        category_id: categoryFilter ? Number(categoryFilter) : undefined,
        shop_status: statusFilter,
        page,
        page_size: 20,
      });
      setItems(data.items);
      setTotal(data.total);
      setTotalPages(data.total_pages);
      setCounts({
        total_in_catalog: data.total_in_catalog,
        in_shop_count: data.in_shop_count,
        past_count: data.past_count,
        not_stocked_count: data.not_stocked_count,
      });
      onCountChange?.(data.total_in_catalog);
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load product catalog."));
    } finally {
      setLoading(false);
    }
  }, [search, categoryFilter, statusFilter, page, onCountChange]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadCatalog();
    }, 200);
    return () => window.clearTimeout(timer);
  }, [loadCatalog]);

  useLiveEventListener(
    useCallback(() => {
      void loadCatalog();
    }, [loadCatalog])
  );

  const openEdit = (entry: CatalogProductItem) => {
    setEditing(entry);
    setEditBarcodes(entry.barcodes ?? []);
    setNewCatalogBc("");
    setEditForm({
      name: entry.name,
      brand: entry.brand ?? "",
      size_label: entry.size_label ?? "",
      suggested_category_id: entry.suggested_category_id
        ? String(entry.suggested_category_id)
        : "",
      suggested_price: entry.suggested_price ?? "",
      image_url: entry.image_url ?? "",
      description: entry.description ?? "",
    });
  };

  const handleSaveEdit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!editing) return;
    setSavingEdit(true);
    try {
      await updateCatalogProduct(editing.id, {
        name: editForm.name.trim(),
        brand: editForm.brand.trim() || null,
        size_label: editForm.size_label.trim() || null,
        suggested_category_id: editForm.suggested_category_id
          ? Number(editForm.suggested_category_id)
          : null,
        suggested_price: editForm.suggested_price.trim() || null,
        image_url: editForm.image_url.trim() || null,
        description: editForm.description.trim() || null,
        is_verified: true,
      });
      toast.success(`Updated catalog entry '${editForm.name.trim()}'.`);
      setEditing(null);
      await loadCatalog();
    } catch (err) {
      toast.error(extractApiError(err, "Could not update catalog entry."));
    } finally {
      setSavingEdit(false);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await deleteCatalogProduct(deleteTarget.id);
      toast.success(`Removed '${deleteTarget.name}' from Product Catalog.`);
      setDeleteTarget(null);
      await loadCatalog();
    } catch (err) {
      toast.error(extractApiError(err, "Could not delete catalog entry."));
    } finally {
      setDeleting(false);
    }
  };

  const statusBadge = (status: CatalogShopStatus) => {
    if (status === "in_shop") {
      return (
        <Badge className="bg-emerald-100 text-emerald-800 hover:bg-emerald-100 border-emerald-200">
          In shop
        </Badge>
      );
    }
    if (status === "past") {
      return (
        <Badge className="bg-amber-100 text-amber-800 hover:bg-amber-100 border-amber-200">
          Past product
        </Badge>
      );
    }
    return <Badge variant="secondary">Not stocked</Badge>;
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-1 flex-col gap-2.5 sm:flex-row sm:items-center">
          <div className="relative flex-1 max-w-md">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              placeholder="Search name, brand, or barcode..."
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              className="pl-9"
            />
          </div>
          <select
            value={categoryFilter}
            onChange={(e) => {
              setCategoryFilter(e.target.value);
              setPage(1);
            }}
            className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
          >
            <option value="">All Categories</option>
            {categories.map((cat) => (
              <option key={cat.id} value={cat.id}>
                {cat.name}
              </option>
            ))}
          </select>
          <select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value as "all" | CatalogShopStatus);
              setPage(1);
            }}
            className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
          >
            <option value="all">All Status ({counts.total_in_catalog})</option>
            <option value="not_stocked">Not stocked ({counts.not_stocked_count})</option>
            <option value="in_shop">In shop ({counts.in_shop_count})</option>
            <option value="past">Past product ({counts.past_count})</option>
          </select>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {selectedIds.size > 0 && (
            <Button
              variant="outline"
              onClick={() => {
                const chosen = items
                  .filter((e) => selectedIds.has(e.id))
                  .map((e) => ({
                    id: `cat-${e.id}`,
                    name: e.name,
                    price: e.suggested_price,
                    barcode: e.barcode,
                  }));
                setLabelItems(chosen);
                setLabelDialogOpen(true);
              }}
            >
              <Printer className="h-4 w-4" />
              Print Labels ({selectedIds.size})
            </Button>
          )}
          {mode === "manager" && (
            <Button variant="outline" onClick={() => setImportOpen(true)}>
              <Upload className="h-4 w-4" />
              Import Catalog
            </Button>
          )}
        </div>
      </div>

      <Card>
        <CardContent className="p-0">
          {loading ? (
            <p className="p-8 text-center text-sm text-muted-foreground">
              Loading product catalog...
            </p>
          ) : items.length === 0 ? (
            <div className="flex flex-col items-center justify-center p-12 text-center">
              <Database className="mb-3 h-10 w-10 text-muted-foreground/50" />
              <p className="font-medium">No catalog entries match your filters</p>
              <p className="text-sm text-muted-foreground">
                {mode === "manager"
                  ? "Import a CSV/XLSX dataset or add products manually to populate the catalog."
                  : "Try clearing the search or filter."}
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b bg-muted/40 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                    <th className="px-3 py-3 w-8">
                      <input
                        type="checkbox"
                        aria-label="Select all on page"
                        checked={items.length > 0 && items.every((e) => selectedIds.has(e.id))}
                        onChange={(ev) => {
                          if (ev.target.checked) {
                            setSelectedIds(new Set(items.map((e) => e.id)));
                          } else {
                            setSelectedIds(new Set());
                          }
                        }}
                      />
                    </th>
                    <th className="px-4 py-3">Name</th>
                    <th className="px-4 py-3">Brand</th>
                    <th className="px-4 py-3">Category</th>
                    <th className="px-4 py-3">Size</th>
                    <th className="px-4 py-3">Barcode</th>
                    <th className="px-4 py-3">Source</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {items.map((entry) => (
                    <tr key={entry.id} className="hover:bg-muted/20">
                      <td className="px-3 py-3">
                        <input
                          type="checkbox"
                          aria-label={`Select ${entry.name}`}
                          checked={selectedIds.has(entry.id)}
                          onChange={(ev) => {
                            const next = new Set(selectedIds);
                            if (ev.target.checked) next.add(entry.id);
                            else next.delete(entry.id);
                            setSelectedIds(next);
                          }}
                        />
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2.5">
                          <div className="flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded border bg-muted">
                            {entry.image_url ? (
                              <img
                                src={resolveMediaUrl(entry.image_url) ?? ""}
                                alt={entry.name}
                                className="h-full w-full object-cover"
                              />
                            ) : (
                              <ImagePlus className="h-4 w-4 text-muted-foreground/60" />
                            )}
                          </div>
                          <div className="min-w-0">
                            <p className="font-medium truncate max-w-[220px]">
                              {entry.name}
                            </p>
                            {entry.source_note && (
                              <p className="text-[11px] text-muted-foreground">
                                {entry.source_note}
                              </p>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">
                        {entry.brand || "—"}
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">
                        {entry.suggested_category_name || entry.category_hint || "—"}
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">
                        {entry.size_label || "—"}
                      </td>
                      <td className="px-4 py-3 font-mono text-xs">{entry.barcode}</td>
                      <td className="px-4 py-3">
                        <Badge variant="outline" className="font-mono text-[10px]">
                          {SOURCE_LABELS[entry.source]}
                        </Badge>
                      </td>
                      <td className="px-4 py-3">{statusBadge(entry.shop_status)}</td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          {entry.shop_status === "not_stocked" ? (
                            <Button
                              size="sm"
                              onClick={() => onAddToShop(entry)}
                            >
                              <Plus className="h-3.5 w-3.5" />
                              Add to shop
                            </Button>
                          ) : (
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() =>
                                entry.shop_product_id &&
                                onViewShopProduct?.(
                                  entry.shop_product_id,
                                  entry.shop_status
                                )
                              }
                            >
                              View
                            </Button>
                          )}
                          <Button
                            variant="outline"
                            size="icon"
                            className="h-8 w-8"
                            title="Print Code 128 label"
                            onClick={() => {
                              setLabelItems([
                                {
                                  id: `cat-${entry.id}`,
                                  name: entry.name,
                                  price: entry.suggested_price,
                                  barcode: entry.barcode,
                                },
                              ]);
                              setLabelDialogOpen(true);
                            }}
                          >
                            <Printer className="h-3.5 w-3.5" />
                          </Button>
                          {mode === "manager" && (
                            <>
                              <Button
                                variant="outline"
                                size="icon"
                                className="h-8 w-8"
                                title="Edit catalog entry"
                                onClick={() => openEdit(entry)}
                              >
                                <Pencil className="h-3.5 w-3.5" />
                              </Button>
                              <Button
                                variant="outline"
                                size="icon"
                                className="h-8 w-8 text-destructive hover:text-destructive"
                                title="Delete catalog entry"
                                onClick={() => setDeleteTarget(entry)}
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </Button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {totalPages > 1 && (
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>
            Showing page {page} of {totalPages} ({total} catalog entries)
          </span>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
            >
              <ChevronLeft className="h-4 w-4" />
              Prev
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={page >= totalPages}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
              <ChevronRight className="h-4 w-4" />
            </Button>
          </div>
        </div>
      )}

      {mode === "manager" && (
        <>
          <CatalogImportDialog
            open={importOpen}
            onOpenChange={setImportOpen}
            onImported={loadCatalog}
          />

          <Dialog open={Boolean(editing)} onOpenChange={(o) => !o && setEditing(null)}>
            <DialogContent className="max-w-lg">
              <DialogHeader>
                <DialogTitle>Edit Catalog Entry</DialogTitle>
                <DialogDescription>
                  Updates reference catalog metadata only. Existing shop products keep their own name, price, and stock.
                </DialogDescription>
              </DialogHeader>
              <form onSubmit={(e) => void handleSaveEdit(e)} className="space-y-3">
                <div className="space-y-1">
                  <Label>Barcode</Label>
                  <Input value={editing?.barcode ?? ""} disabled className="font-mono" />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="cat-edit-name">Product Name *</Label>
                  <Input
                    id="cat-edit-name"
                    required
                    value={editForm.name}
                    onChange={(e) => setEditForm({ ...editForm, name: e.target.value })}
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1">
                    <Label htmlFor="cat-edit-brand">Brand</Label>
                    <Input
                      id="cat-edit-brand"
                      value={editForm.brand}
                      onChange={(e) => setEditForm({ ...editForm, brand: e.target.value })}
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="cat-edit-size">Size</Label>
                    <Input
                      id="cat-edit-size"
                      value={editForm.size_label}
                      onChange={(e) =>
                        setEditForm({ ...editForm, size_label: e.target.value })
                      }
                    />
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1">
                    <Label htmlFor="cat-edit-cat">Suggested Category</Label>
                    <select
                      id="cat-edit-cat"
                      value={editForm.suggested_category_id}
                      onChange={(e) =>
                        setEditForm({
                          ...editForm,
                          suggested_category_id: e.target.value,
                        })
                      }
                      className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 text-sm"
                    >
                      <option value="">None</option>
                      {categories.map((cat) => (
                        <option key={cat.id} value={cat.id}>
                          {cat.name}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="cat-edit-mrp">Suggested Price (₹)</Label>
                    <Input
                      id="cat-edit-mrp"
                      type="number"
                      step="0.01"
                      min="0"
                      value={editForm.suggested_price}
                      onChange={(e) =>
                        setEditForm({ ...editForm, suggested_price: e.target.value })
                      }
                    />
                  </div>
                </div>
                <div className="space-y-1">
                  <Label htmlFor="cat-edit-img">Image URL</Label>
                  <Input
                    id="cat-edit-img"
                    value={editForm.image_url}
                    onChange={(e) =>
                      setEditForm({ ...editForm, image_url: e.target.value })
                    }
                  />
                </div>
                <div className="space-y-1.5 border-t pt-3">
                  <Label>Linked Barcodes ({editBarcodes.length})</Label>
                  <div className="flex flex-wrap gap-1.5">
                    {editBarcodes.map((b) => (
                      <Badge
                        key={b.id}
                        variant="outline"
                        className="font-mono text-xs gap-1.5 pr-1"
                      >
                        <span>{b.barcode}</span>
                        <span className="text-[10px] text-muted-foreground">
                          {b.barcode_type}
                        </span>
                        {editBarcodes.length > 1 && (
                          <button
                            type="button"
                            disabled={bcBusy}
                            onClick={async () => {
                              if (!editing) return;
                              setBcBusy(true);
                              try {
                                await unlinkCatalogBarcode(editing.id, b.id);
                                setEditBarcodes((prev) =>
                                  prev.filter((x) => x.id !== b.id)
                                );
                                toast.success(`Removed barcode ${b.barcode}.`);
                                await loadCatalog();
                              } catch (err) {
                                toast.error(extractApiError(err, "Could not remove barcode."));
                              } finally {
                                setBcBusy(false);
                              }
                            }}
                            className="rounded p-0.5 text-muted-foreground hover:text-destructive"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        )}
                      </Badge>
                    ))}
                  </div>
                  <div className="flex gap-2">
                    <Input
                      placeholder="Link real EAN/UPC barcode..."
                      value={newCatalogBc}
                      onChange={(e) => setNewCatalogBc(normalizeBarcode(e.target.value))}
                      className="h-8 font-mono text-xs"
                    />
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="h-8"
                      disabled={bcBusy || !newCatalogBc.trim()}
                      onClick={async () => {
                        if (!editing) return;
                        const code = normalizeBarcode(newCatalogBc);
                        if (!code) return;
                        setBcBusy(true);
                        try {
                          const added = await linkCatalogBarcode(editing.id, code);
                          setEditBarcodes((prev) => [...prev, added]);
                          setNewCatalogBc("");
                          toast.success(`Linked barcode ${added.barcode}.`);
                          await loadCatalog();
                        } catch (err) {
                          toast.error(extractApiError(err, "Could not link barcode."));
                        } finally {
                          setBcBusy(false);
                        }
                      }}
                    >
                      <Plus className="h-3.5 w-3.5" />
                      Add
                    </Button>
                  </div>
                </div>

                <DialogFooter>
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => setEditing(null)}
                  >
                    Cancel
                  </Button>
                  <Button type="submit" disabled={savingEdit}>
                    {savingEdit ? "Saving..." : "Save Catalog Entry"}
                  </Button>
                </DialogFooter>
              </form>
            </DialogContent>
          </Dialog>

          <Dialog
            open={Boolean(deleteTarget)}
            onOpenChange={(o) => !o && setDeleteTarget(null)}
          >
            <DialogContent>
              <DialogHeader>
                <DialogTitle>Delete Catalog Entry?</DialogTitle>
                <DialogDescription>
                  Remove <strong>{deleteTarget?.name}</strong> (
                  <span className="font-mono">{deleteTarget?.barcode}</span>) from the
                  reference catalog? Shop products will <strong>not</strong> be deleted.
                </DialogDescription>
              </DialogHeader>
              <DialogFooter>
                <Button variant="outline" onClick={() => setDeleteTarget(null)}>
                  Cancel
                </Button>
                <Button
                  variant="destructive"
                  disabled={deleting}
                  onClick={() => void handleDelete()}
                >
                  {deleting ? "Deleting..." : "Delete"}
                </Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>
        </>
      )}
      <BarcodeLabelsDialog
        open={labelDialogOpen}
        onOpenChange={setLabelDialogOpen}
        items={labelItems}
      />
    </div>
  );
}
