import { useCallback, useEffect, useState, type ChangeEvent, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { ImagePlus, KeyRound, Store } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/context/AuthContext";
import { extractApiError, extractFieldErrors } from "@/lib/api";
import { resolveMediaUrl } from "@/lib/managerApi";
import {
  fetchMyShopProfile,
  updateMyShopProfile,
  uploadShopLogo,
} from "@/lib/shopApi";
import type { ShopProfile } from "@/types/shop";

export function SettingsPage() {
  const { refreshUser } = useAuth();
  const [profile, setProfile] = useState<ShopProfile | null>(null);
  const [form, setForm] = useState({
    name: "",
    phone: "",
    email: "",
    address_line1: "",
    address_line2: "",
    city: "",
    state: "",
    pincode: "",
    gstin: "",
    opening_hours: "",
    description: "",
    logo_url: "",
    show_popular_this_week: true,
    show_festival_picks: true,
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await fetchMyShopProfile();
      setProfile(data);
      setForm({
        name: data.name,
        phone: data.phone,
        email: data.email ?? "",
        address_line1: data.address_line1,
        address_line2: data.address_line2 ?? "",
        city: data.city,
        state: data.state,
        pincode: data.pincode,
        gstin: data.gstin ?? "",
        opening_hours: data.opening_hours ?? "",
        description: data.description ?? "",
        logo_url: data.logo_url ?? "",
        show_popular_this_week: data.show_popular_this_week ?? true,
        show_festival_picks: data.show_festival_picks ?? true,
      });
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load shop profile."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleLogo = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setUploading(true);
    try {
      const url = await uploadShopLogo(file);
      setForm((prev) => ({ ...prev, logo_url: url }));
      toast.success("Logo uploaded. Save changes to apply.");
    } catch (err) {
      toast.error(extractApiError(err, "Logo upload failed."));
    } finally {
      setUploading(false);
      event.target.value = "";
    }
  };

  const handleSave = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setErrors({});
    setSaving(true);
    try {
      const updated = await updateMyShopProfile({
        name: form.name.trim(),
        phone: form.phone.trim(),
        email: form.email.trim() || null,
        address_line1: form.address_line1.trim(),
        address_line2: form.address_line2.trim() || null,
        city: form.city.trim(),
        state: form.state.trim(),
        pincode: form.pincode.trim(),
        gstin: form.gstin.trim() || null,
        opening_hours: form.opening_hours.trim() || null,
        description: form.description.trim() || null,
        logo_url: form.logo_url || null,
        show_popular_this_week: form.show_popular_this_week,
        show_festival_picks: form.show_festival_picks,
      });
      setProfile(updated);
      await refreshUser();
      toast.success("Shop profile updated.");
    } catch (err) {
      setErrors(extractFieldErrors(err));
      toast.error(extractApiError(err, "Could not update shop profile."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Shop Settings</h1>
        <p className="text-sm text-muted-foreground">
          Edit your public storefront profile, address, opening hours, and logo.
          {profile && (
            <span className="ml-2 font-mono text-xs text-foreground">
              /shop
            </span>
          )}
        </p>
      </div>

      {loading ? (
        <p className="text-sm text-muted-foreground">Loading shop settings...</p>
      ) : (
        <Card className="max-w-3xl">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-lg">
              <Store className="h-5 w-5 text-muted-foreground" />
              Shop Profile
            </CardTitle>
            <CardDescription>
              Customers see these details when browsing your online store.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={(e) => void handleSave(e)} className="space-y-5">
              <div className="flex items-center gap-4">
                <div className="flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-lg border bg-muted">
                  {form.logo_url ? (
                    <img
                      src={resolveMediaUrl(form.logo_url) ?? ""}
                      alt="Shop logo"
                      className="h-full w-full object-cover"
                    />
                  ) : (
                    <ImagePlus className="h-5 w-5 text-muted-foreground" />
                  )}
                </div>
                <div className="flex-1 space-y-1">
                  <Label htmlFor="shop-logo">Shop Logo</Label>
                  <Input
                    id="shop-logo"
                    type="file"
                    accept="image/jpeg,image/png,image/webp,image/gif"
                    onChange={(e) => void handleLogo(e)}
                    disabled={uploading}
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div className="space-y-1 sm:col-span-2">
                  <Label htmlFor="shop-name">Shop Name</Label>
                  <Input
                    id="shop-name"
                    value={form.name}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                    required
                  />
                  {errors.name && <p className="text-xs text-destructive">{errors.name}</p>}
                </div>

                <div className="space-y-1">
                  <Label htmlFor="shop-phone">Phone</Label>
                  <Input
                    id="shop-phone"
                    value={form.phone}
                    onChange={(e) => setForm({ ...form, phone: e.target.value })}
                    required
                  />
                  {errors.phone && <p className="text-xs text-destructive">{errors.phone}</p>}
                </div>

                <div className="space-y-1">
                  <Label htmlFor="shop-email">Email</Label>
                  <Input
                    id="shop-email"
                    type="email"
                    value={form.email}
                    onChange={(e) => setForm({ ...form, email: e.target.value })}
                  />
                </div>

                <div className="space-y-1 sm:col-span-2">
                  <Label htmlFor="shop-addr1">Address Line 1</Label>
                  <Input
                    id="shop-addr1"
                    value={form.address_line1}
                    onChange={(e) => setForm({ ...form, address_line1: e.target.value })}
                    required
                  />
                </div>

                <div className="space-y-1 sm:col-span-2">
                  <Label htmlFor="shop-addr2">Address Line 2</Label>
                  <Input
                    id="shop-addr2"
                    value={form.address_line2}
                    onChange={(e) => setForm({ ...form, address_line2: e.target.value })}
                  />
                </div>

                <div className="space-y-1">
                  <Label htmlFor="shop-city">City</Label>
                  <Input
                    id="shop-city"
                    value={form.city}
                    onChange={(e) => setForm({ ...form, city: e.target.value })}
                    required
                  />
                </div>

                <div className="space-y-1">
                  <Label htmlFor="shop-state">State</Label>
                  <Input
                    id="shop-state"
                    value={form.state}
                    onChange={(e) => setForm({ ...form, state: e.target.value })}
                    required
                  />
                </div>

                <div className="space-y-1">
                  <Label htmlFor="shop-pin">Pincode</Label>
                  <Input
                    id="shop-pin"
                    value={form.pincode}
                    maxLength={6}
                    onChange={(e) => setForm({ ...form, pincode: e.target.value })}
                    required
                  />
                  {errors.pincode && <p className="text-xs text-destructive">{errors.pincode}</p>}
                </div>

                <div className="space-y-1">
                  <Label htmlFor="shop-hours">Opening Hours</Label>
                  <Input
                    id="shop-hours"
                    placeholder="7:00 AM - 10:00 PM"
                    value={form.opening_hours}
                    onChange={(e) => setForm({ ...form, opening_hours: e.target.value })}
                  />
                </div>

                <div className="space-y-1 sm:col-span-2">
                  <Label htmlFor="shop-gstin">GSTIN</Label>
                  <Input
                    id="shop-gstin"
                    value={form.gstin}
                    onChange={(e) => setForm({ ...form, gstin: e.target.value })}
                  />
                </div>

                <div className="space-y-1 sm:col-span-2">
                  <Label htmlFor="shop-desc">Description</Label>
                  <Input
                    id="shop-desc"
                    value={form.description}
                    onChange={(e) => setForm({ ...form, description: e.target.value })}
                  />
                </div>

                <div className="sm:col-span-2 rounded-lg border p-4 space-y-3 bg-muted/20">
                  <p className="text-sm font-medium">Storefront Smart Rows</p>
                  <label className="flex items-center justify-between gap-3 text-sm cursor-pointer">
                    <span>
                      <span className="font-medium block">Popular this week</span>
                      <span className="text-xs text-muted-foreground">
                        Shows in-stock weekly top sellers on the customer homepage (no sales counts).
                      </span>
                    </span>
                    <input
                      type="checkbox"
                      checked={form.show_popular_this_week}
                      onChange={(e) =>
                        setForm({ ...form, show_popular_this_week: e.target.checked })
                      }
                      className="h-4 w-4 accent-primary"
                    />
                  </label>
                  <label className="flex items-center justify-between gap-3 text-sm cursor-pointer">
                    <span>
                      <span className="font-medium block">Festival picks</span>
                      <span className="text-xs text-muted-foreground">
                        Appears automatically only during an active festival&apos;s prep window.
                      </span>
                    </span>
                    <input
                      type="checkbox"
                      checked={form.show_festival_picks}
                      onChange={(e) =>
                        setForm({ ...form, show_festival_picks: e.target.checked })
                      }
                      className="h-4 w-4 accent-primary"
                    />
                  </label>
                </div>
              </div>

              <div className="flex justify-end">
                <Button type="submit" disabled={saving || uploading}>
                  {saving ? "Saving..." : "Save Shop Profile"}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      )}

      <Card className="max-w-3xl">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-lg">
            <KeyRound className="h-5 w-5 text-muted-foreground" />
            Account Security
          </CardTitle>
          <CardDescription>
            Update your manager login password. Change the default password before deploying publicly.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Button asChild variant="outline">
            <Link to="/change-password">
              <KeyRound className="h-4 w-4" />
              Change Password
            </Link>
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
