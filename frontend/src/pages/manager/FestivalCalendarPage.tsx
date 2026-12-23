import { useCallback, useEffect, useState, type FormEvent } from "react";
import { BarChart3, CalendarDays, Pencil, Plus } from "lucide-react";
import { toast } from "sonner";

import { FestivalStockAlertBanner } from "@/components/manager/FestivalStockAlert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
import {
  createCalendarFestival,
  fetchCalendarFestivals,
  fetchFestivalAnalysis,
  updateCalendarFestival,
  type CalendarFestival,
  type FestivalStockAlertResult,
} from "@/lib/festivalAlertsApi";
import { fetchCategories, fetchProducts } from "@/lib/managerApi";
import type { Category, ProductTableItem } from "@/types/manager";

export function FestivalCalendarPage() {
  const [festivals, setFestivals] = useState<CalendarFestival[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [products, setProducts] = useState<ProductTableItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [includePast, setIncludePast] = useState(false);

  const [preview, setPreview] = useState<FestivalStockAlertResult | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);

  const [dialogOpen, setDialogOpen] = useState(false);
  const [editing, setEditing] = useState<CalendarFestival | null>(null);
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState({
    name: "",
    festival_date: "",
    last_year_date: "",
    notes: "",
    is_active: true,
    category_ids: [] as number[],
    product_ids: [] as number[],
  });

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await fetchCalendarFestivals(includePast);
      setFestivals(data);
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load festival calendar."));
    } finally {
      setLoading(false);
    }
  }, [includePast]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    fetchCategories().then(setCategories).catch(() => {});
    fetchProducts({ page_size: 100 })
      .then((res) => setProducts(res.items))
      .catch(() => {});
  }, []);

  const openAdd = () => {
    setEditing(null);
    setForm({
      name: "",
      festival_date: "",
      last_year_date: "",
      notes: "",
      is_active: true,
      category_ids: [],
      product_ids: [],
    });
    setDialogOpen(true);
  };

  const openEdit = (fest: CalendarFestival) => {
    setEditing(fest);
    setForm({
      name: fest.name,
      festival_date: fest.festival_date,
      last_year_date: fest.explicit_last_year_date || fest.last_year_date || "",
      notes: fest.notes ?? "",
      is_active: fest.is_active,
      category_ids: [...fest.category_ids],
      product_ids: [...fest.product_ids],
    });
    setDialogOpen(true);
  };

  const toggleId = (field: "category_ids" | "product_ids", id: number) => {
    setForm((prev) => ({
      ...prev,
      [field]: prev[field].includes(id)
        ? prev[field].filter((item) => item !== id)
        : [...prev[field], id],
    }));
  };

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!form.name.trim() || !form.festival_date) {
      toast.error("Festival name and this year's date are required.");
      return;
    }
    setSaving(true);
    try {
      const payload = {
        name: form.name.trim(),
        festival_date: form.festival_date,
        last_year_date: form.last_year_date || null,
        notes: form.notes.trim() || null,
        is_active: form.is_active,
        category_ids: form.category_ids,
        product_ids: form.product_ids,
      };
      if (editing) {
        await updateCalendarFestival(editing.id, payload);
        toast.success("Festival updated.");
      } else {
        await createCalendarFestival(payload);
        toast.success("Festival added.");
      }
      setDialogOpen(false);
      await load();
    } catch (err) {
      toast.error(extractApiError(err, "Could not save festival."));
    } finally {
      setSaving(false);
    }
  };

  const handlePreview = async (fest: CalendarFestival) => {
    setPreviewLoading(true);
    try {
      const data = await fetchFestivalAnalysis(fest.id);
      setPreview(data);
    } catch (err) {
      toast.error(extractApiError(err, "Could not run festival analysis."));
    } finally {
      setPreviewLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--kv-hairline)] pb-4">
        <div>
          <p className="kv-mono text-[10px] text-[var(--kv-cobalt)]">
            AI Festival Stock Alert
          </p>
          <h1 className="kv-display kv-glitch text-4xl text-[var(--kv-ink)]">
            Festival Calendar
          </h1>
          <p className="text-sm text-[var(--kv-muted-1)] mt-1">
            Add or edit festival dates and link related products or categories. Alerts
            show automatically on the Dashboard when a festival is 10 days away or less.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => setIncludePast((v) => !v)}
          >
            {includePast ? "Hide Past Years" : "Show Past Years"}
          </Button>
          <Button size="sm" onClick={openAdd}>
            <Plus className="h-3.5 w-3.5" />
            Add Festival
          </Button>
        </div>
      </div>

      {previewLoading && (
        <div className="border border-[var(--kv-hairline)] bg-[var(--kv-wash)]/30 p-5 text-sm text-[var(--kv-muted-1)]">
          Analysing last year&apos;s festival sales...
        </div>
      )}
      {preview && !previewLoading && (
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <span className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
              Preview Analysis
            </span>
            <button
              type="button"
              onClick={() => setPreview(null)}
              className="kv-mono text-[10px] text-[var(--kv-cobalt)] hover:underline cursor-pointer"
            >
              Close Preview
            </button>
          </div>
          <FestivalStockAlertBanner alerts={[preview]} />
        </div>
      )}

      <Card>
        <CardHeader>
          <CardTitle className="text-base flex items-center gap-2">
            <CalendarDays className="h-4 w-4 text-[var(--kv-cobalt)]" />
            Configured Festivals
          </CardTitle>
        </CardHeader>
        <CardContent className="p-0">
          {loading ? (
            <p className="p-8 text-center text-sm text-[var(--kv-muted-2)]">
              Loading festivals...
            </p>
          ) : festivals.length === 0 ? (
            <p className="p-8 text-center text-sm text-[var(--kv-muted-2)]">
              No festivals configured yet. Click &ldquo;Add Festival&rdquo; to create one.
            </p>
          ) : (
            <div className="kv-table-wrap">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-y border-[var(--kv-hairline)] bg-[var(--kv-wash)]/30 text-left kv-mono text-[10px] text-[var(--kv-muted-2)]">
                    <th className="px-4 py-3">Festival</th>
                    <th className="px-4 py-3">This Year</th>
                    <th className="px-4 py-3">Last Year</th>
                    <th className="px-4 py-3">Countdown</th>
                    <th className="px-4 py-3">Related Products / Categories</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--kv-hairline)]">
                  {festivals.map((fest) => (
                    <tr key={fest.id} className="hover:bg-[var(--kv-wash)]/20">
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2">
                          <span className="font-semibold text-[var(--kv-ink)]">
                            {fest.name}
                          </span>
                          {!fest.is_active && (
                            <Badge variant="outline">Inactive</Badge>
                          )}
                          {fest.is_approximate && (
                            <Badge variant="warning">Verify date</Badge>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3 kv-money whitespace-nowrap">
                        {fest.festival_date}
                      </td>
                      <td className="px-4 py-3 kv-money whitespace-nowrap text-[var(--kv-muted-1)]">
                        {fest.last_year_date || "Not set"}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">
                        {fest.days_until < 0 ? (
                          <span className="text-xs text-[var(--kv-muted-2)]">
                            {Math.abs(fest.days_until)}d ago
                          </span>
                        ) : fest.days_until <= 10 ? (
                          <Badge variant="default">
                            {fest.days_until === 0 ? "Today" : `In ${fest.days_until}d`}
                          </Badge>
                        ) : (
                          <span className="text-xs text-[var(--kv-muted-1)]">
                            In {fest.days_until} days
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        {fest.category_names.length === 0 &&
                        fest.product_names.length === 0 ? (
                          <span className="text-xs text-[var(--kv-muted-2)]">
                            Auto-detect from sales
                          </span>
                        ) : (
                          <div className="flex flex-wrap gap-1">
                            {fest.category_names.map((n) => (
                              <Badge key={`c-${n}`} variant="secondary">
                                {n}
                              </Badge>
                            ))}
                            {fest.product_names.map((n) => (
                              <Badge key={`p-${n}`} variant="outline">
                                {n}
                              </Badge>
                            ))}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap space-x-1.5">
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => void handlePreview(fest)}
                        >
                          <BarChart3 className="h-3.5 w-3.5" />
                          Analyse
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => openEdit(fest)}
                        >
                          <Pencil className="h-3.5 w-3.5" />
                          Edit
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="kv-display text-2xl">
              {editing ? "Edit Festival" : "Add Festival"}
            </DialogTitle>
            <DialogDescription>
              Set this year&apos;s date and last year&apos;s date so stock demand is
              compared accurately from your real sales history.
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="sm:col-span-2 space-y-1.5">
                <Label htmlFor="fest-name">Festival Name *</Label>
                <Input
                  id="fest-name"
                  required
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  placeholder="e.g. Sankranti, Ugadi, Diwali"
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="fest-date">This Year&apos;s Date *</Label>
                <Input
                  id="fest-date"
                  type="date"
                  required
                  value={form.festival_date}
                  onChange={(e) => setForm({ ...form, festival_date: e.target.value })}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="fest-ly-date">Last Year&apos;s Date</Label>
                <Input
                  id="fest-ly-date"
                  type="date"
                  value={form.last_year_date}
                  onChange={(e) => setForm({ ...form, last_year_date: e.target.value })}
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="fest-notes">Notes (optional)</Label>
              <Input
                id="fest-notes"
                value={form.notes}
                onChange={(e) => setForm({ ...form, notes: e.target.value })}
                placeholder="Any notes for staff or ordering"
              />
            </div>

            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={form.is_active}
                onChange={(e) => setForm({ ...form, is_active: e.target.checked })}
              />
              Active (show dashboard alert within 10 days)
            </label>

            <div className="space-y-2 border-t border-[var(--kv-hairline)] pt-3">
              <Label>Related Categories (optional)</Label>
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 max-h-36 overflow-y-auto border border-[var(--kv-hairline)] p-3">
                {categories.map((cat) => (
                  <label key={cat.id} className="flex items-center gap-2 text-xs">
                    <input
                      type="checkbox"
                      checked={form.category_ids.includes(cat.id)}
                      onChange={() => toggleId("category_ids", cat.id)}
                    />
                    <span className="truncate">{cat.name}</span>
                  </label>
                ))}
              </div>
            </div>

            <div className="space-y-2">
              <Label>Related Products (optional)</Label>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-40 overflow-y-auto border border-[var(--kv-hairline)] p-3">
                {products.map((prod) => (
                  <label key={prod.id} className="flex items-center gap-2 text-xs">
                    <input
                      type="checkbox"
                      checked={form.product_ids.includes(prod.id)}
                      onChange={() => toggleId("product_ids", prod.id)}
                    />
                    <span className="truncate">{prod.name}</span>
                  </label>
                ))}
              </div>
            </div>

            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setDialogOpen(false)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={saving}>
                {saving ? "Saving..." : editing ? "Save Changes" : "Add Festival"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
