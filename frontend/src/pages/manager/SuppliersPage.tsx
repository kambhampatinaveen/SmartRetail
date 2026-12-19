import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";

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
import { extractApiError } from "@/lib/api";
import {
  createSupplier,
  deleteSupplier,
  fetchSuppliers,
  updateSupplier,
} from "@/lib/managerApi";
import type { Supplier } from "@/types/manager";

interface SupplierForm {
  name: string;
  contact_name: string;
  email: string;
  phone: string;
  address: string;
  products_supplied: string;
  delivery_time_days: string;
}

const EMPTY_FORM: SupplierForm = {
  name: "",
  contact_name: "",
  email: "",
  phone: "",
  address: "",
  products_supplied: "",
  delivery_time_days: "",
};

export function SuppliersPage() {
  const [suppliers, setSuppliers] = useState<Supplier[]>([]);
  const [loading, setLoading] = useState(true);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editing, setEditing] = useState<Supplier | null>(null);
  const [form, setForm] = useState<SupplierForm>(EMPTY_FORM);
  const [saving, setSaving] = useState(false);

  const loadSuppliers = useCallback(async () => {
    setLoading(true);
    try {
      setSuppliers(await fetchSuppliers());
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load suppliers."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSuppliers();
  }, [loadSuppliers]);

  const openCreate = () => {
    setEditing(null);
    setForm(EMPTY_FORM);
    setDialogOpen(true);
  };

  const openEdit = (supplier: Supplier) => {
    setEditing(supplier);
    setForm({
      name: supplier.name,
      contact_name: supplier.contact_name ?? "",
      email: supplier.email ?? "",
      phone: supplier.phone ?? "",
      address: supplier.address ?? "",
      products_supplied: supplier.products_supplied ?? "",
      delivery_time_days:
        supplier.delivery_time_days !== null
          ? String(supplier.delivery_time_days)
          : "",
    });
    setDialogOpen(true);
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const deliveryDays = form.delivery_time_days
      ? Number(form.delivery_time_days)
      : undefined;
    if (deliveryDays !== undefined && (Number.isNaN(deliveryDays) || deliveryDays < 0)) {
      toast.error("Delivery time cannot be negative.");
      return;
    }

    setSaving(true);
    try {
      if (editing) {
        await updateSupplier(editing.id, {
          name: form.name.trim(),
          contact_name: form.contact_name.trim() || null,
          email: form.email.trim() || null,
          phone: form.phone.trim() || null,
          address: form.address.trim() || null,
          products_supplied: form.products_supplied.trim() || null,
          delivery_time_days: deliveryDays ?? null,
        });
        toast.success("Supplier updated.");
      } else {
        await createSupplier({
          name: form.name.trim(),
          contact_name: form.contact_name.trim() || undefined,
          email: form.email.trim() || undefined,
          phone: form.phone.trim() || undefined,
          address: form.address.trim() || undefined,
          products_supplied: form.products_supplied.trim() || undefined,
          delivery_time_days: deliveryDays,
        });
        toast.success("Supplier created.");
      }
      setDialogOpen(false);
      await loadSuppliers();
    } catch (err) {
      toast.error(extractApiError(err, "Failed to save supplier."));
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (supplier: Supplier) => {
    if (!window.confirm(`Delete supplier "${supplier.name}"?`)) return;
    try {
      await deleteSupplier(supplier.id);
      toast.success("Supplier deleted.");
      await loadSuppliers();
    } catch (err) {
      toast.error(extractApiError(err, "Failed to delete supplier."));
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Suppliers</h1>
          <p className="text-sm text-muted-foreground">
            Manage vendor contacts, products supplied, and delivery lead times.
          </p>
        </div>
        <Button onClick={openCreate}>
          <Plus className="h-4 w-4" />
          Add Supplier
        </Button>
      </div>

      <Card>
        <CardContent className="p-0">
          {loading ? (
            <p className="p-8 text-center text-sm text-muted-foreground">
              Loading suppliers...
            </p>
          ) : suppliers.length === 0 ? (
            <p className="p-8 text-center text-sm text-muted-foreground">
              No suppliers added yet.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b bg-muted/40 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                    <th className="px-4 py-3">Supplier</th>
                    <th className="px-4 py-3">Contact</th>
                    <th className="px-4 py-3">Products Supplied</th>
                    <th className="px-4 py-3 text-right">Lead Time</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {suppliers.map((s) => (
                    <tr key={s.id}>
                      <td className="px-4 py-3">
                        <p className="font-medium">{s.name}</p>
                        {s.address && (
                          <p className="text-xs text-muted-foreground max-w-xs truncate">
                            {s.address}
                          </p>
                        )}
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">
                        <p className="text-foreground">{s.contact_name ?? "—"}</p>
                        <p className="text-xs">{s.phone ?? s.email ?? ""}</p>
                      </td>
                      <td className="px-4 py-3 text-muted-foreground max-w-xs">
                        {s.products_supplied ?? "—"}
                      </td>
                      <td className="px-4 py-3 text-right">
                        {s.delivery_time_days !== null
                          ? `${s.delivery_time_days} day(s)`
                          : "—"}
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant={s.is_active ? "success" : "secondary"}>
                          {s.is_active ? "Active" : "Inactive"}
                        </Badge>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1">
                          <Button variant="ghost" size="icon" onClick={() => openEdit(s)}>
                            <Pencil className="h-4 w-4" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon"
                            onClick={() => void handleDelete(s)}
                          >
                            <Trash2 className="h-4 w-4 text-destructive" />
                          </Button>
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

      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>{editing ? "Edit Supplier" : "Add Supplier"}</DialogTitle>
            <DialogDescription>
              Keep vendor contact and delivery details up to date.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="sup-name">Supplier Name</Label>
                <Input
                  id="sup-name"
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  required
                  minLength={2}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="sup-contact">Contact Person</Label>
                <Input
                  id="sup-contact"
                  value={form.contact_name}
                  onChange={(e) => setForm({ ...form, contact_name: e.target.value })}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="sup-days">Delivery Time (days)</Label>
                <Input
                  id="sup-days"
                  type="number"
                  min="0"
                  max="365"
                  value={form.delivery_time_days}
                  onChange={(e) =>
                    setForm({ ...form, delivery_time_days: e.target.value })
                  }
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="sup-email">Email</Label>
                <Input
                  id="sup-email"
                  type="email"
                  value={form.email}
                  onChange={(e) => setForm({ ...form, email: e.target.value })}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="sup-phone">Phone</Label>
                <Input
                  id="sup-phone"
                  value={form.phone}
                  onChange={(e) => setForm({ ...form, phone: e.target.value })}
                />
              </div>
              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="sup-products">Products Supplied</Label>
                <Input
                  id="sup-products"
                  placeholder="e.g. Milk, Butter, Paneer"
                  value={form.products_supplied}
                  onChange={(e) =>
                    setForm({ ...form, products_supplied: e.target.value })
                  }
                />
              </div>
              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="sup-address">Address</Label>
                <Input
                  id="sup-address"
                  value={form.address}
                  onChange={(e) => setForm({ ...form, address: e.target.value })}
                />
              </div>
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setDialogOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={saving}>
                {saving ? "Saving..." : editing ? "Save Changes" : "Create Supplier"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
