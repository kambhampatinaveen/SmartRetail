import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Plus, Save, Trash2, User as UserIcon } from "lucide-react";
import { toast } from "sonner";

import { useAuth } from "@/context/AuthContext";
import { extractApiError } from "@/lib/api";
import {
  createAddress,
  deleteAddress,
  fetchAddresses,
  fetchCustomerProfile,
  updateAddress,
  updateCustomerProfile,
} from "@/lib/shopApi";
import type { Address } from "@/types/shop";

const INDIAN_MOBILE_RE = /^[6-9]\d{9}$/;

function normalizeMobileInput(raw: string): string {
  let digits = raw.replace(/\D/g, "");
  if (digits.length === 12 && digits.startsWith("91")) digits = digits.slice(2);
  if (digits.length === 11 && digits.startsWith("0")) digits = digits.slice(1);
  return digits;
}

export function AccountPage() {
  const { user, refreshUser } = useAuth();

  const [profileLoading, setProfileLoading] = useState(true);
  const [profileSaving, setProfileSaving] = useState(false);
  const [profileError, setProfileError] = useState<string | null>(null);
  const [email, setEmail] = useState(user?.email ?? "");
  const [authProvider, setAuthProvider] = useState("password");
  const [profile, setProfile] = useState({
    name: user?.name ?? "",
    phone: user?.phone ?? "",
    age: "",
    gender: "",
    line1: "",
    line2: "",
    city: "",
    state: "",
    pincode: "",
  });

  const [addresses, setAddresses] = useState<Address[]>([]);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState({
    name: user?.name ?? "",
    phone: user?.phone ?? "",
    line1: "",
    line2: "",
    city: "",
    state: "",
    pincode: "",
    is_default: false,
  });

  const loadAll = useCallback(async () => {
    setProfileLoading(true);
    try {
      const [prof, addrs] = await Promise.all([
        fetchCustomerProfile(),
        fetchAddresses(),
      ]);
      setEmail(prof.email);
      setAuthProvider(prof.auth_provider);
      setProfile({
        name: prof.name ?? "",
        phone: prof.phone ?? "",
        age: prof.age !== null && prof.age !== undefined ? String(prof.age) : "",
        gender: prof.gender ?? "",
        line1: prof.default_address?.line1 ?? "",
        line2: prof.default_address?.line2 ?? "",
        city: prof.default_address?.city ?? "",
        state: prof.default_address?.state ?? "",
        pincode: prof.default_address?.pincode ?? "",
      });
      setAddresses(addrs);
      setForm((prev) => ({
        ...prev,
        name: prev.name || prof.name || "",
        phone: prev.phone || prof.phone || "",
      }));
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load account details."));
    } finally {
      setProfileLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleSaveProfile = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setProfileError(null);

    const trimmedName = profile.name.trim();
    if (trimmedName.length < 2) {
      setProfileError("Name must be at least 2 characters.");
      return;
    }

    let cleanedPhone: string | null = null;
    if (profile.phone.trim()) {
      const normalized = normalizeMobileInput(profile.phone);
      if (!INDIAN_MOBILE_RE.test(normalized)) {
        setProfileError(
          "Enter a valid 10-digit Indian mobile number starting with 6, 7, 8, or 9."
        );
        return;
      }
      cleanedPhone = normalized;
    }

    let parsedAge: number | null = null;
    if (profile.age.trim()) {
      if (!/^\d+$/.test(profile.age.trim())) {
        setProfileError("Age must be a positive whole number.");
        return;
      }
      const n = Number(profile.age.trim());
      if (n <= 0 || n > 120) {
        setProfileError("Age must be a positive whole number between 1 and 120.");
        return;
      }
      parsedAge = n;
    }

    const hasAnyAddressField = Boolean(
      profile.line1.trim() ||
        profile.line2.trim() ||
        profile.city.trim() ||
        profile.state.trim() ||
        profile.pincode.trim()
    );

    if (hasAnyAddressField) {
      if (
        !profile.line1.trim() ||
        !profile.city.trim() ||
        !profile.state.trim() ||
        !profile.pincode.trim()
      ) {
        setProfileError(
          "To save your delivery address, fill in Address Line 1, City, State, and 6-digit Pincode."
        );
        return;
      }
      if (!/^\d{6}$/.test(profile.pincode.trim())) {
        setProfileError("Pincode must be exactly 6 digits.");
        return;
      }
      if (!cleanedPhone) {
        setProfileError("Enter a valid 10-digit Indian mobile number to save your address.");
        return;
      }
    }

    setProfileSaving(true);
    try {
      await updateCustomerProfile({
        name: trimmedName,
        phone: cleanedPhone,
        age: parsedAge,
        gender: profile.gender || null,
        address: hasAnyAddressField
          ? {
              line1: profile.line1.trim(),
              line2: profile.line2.trim() || null,
              city: profile.city.trim(),
              state: profile.state.trim(),
              pincode: profile.pincode.trim(),
            }
          : null,
      });
      await refreshUser();
      await loadAll();
      toast.success("Account profile saved.");
    } catch (err) {
      const msg = extractApiError(err, "Could not save profile.");
      setProfileError(msg);
      toast.error(msg);
    } finally {
      setProfileSaving(false);
    }
  };

  const handleAdd = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    try {
      await createAddress({ ...form, line2: form.line2.trim() || null });
      toast.success("Address added.");
      setShowForm(false);
      setForm({
        name: profile.name || user?.name || "",
        phone: profile.phone || user?.phone || "",
        line1: "",
        line2: "",
        city: "",
        state: "",
        pincode: "",
        is_default: false,
      });
      await loadAll();
    } catch (err) {
      toast.error(extractApiError(err, "Could not add address."));
    }
  };

  const handleSetDefault = async (addr: Address) => {
    try {
      await updateAddress(addr.id, { is_default: true });
      toast.success("Default address updated.");
      await loadAll();
    } catch (err) {
      toast.error(extractApiError(err, "Failed to update default address."));
    }
  };

  const handleDelete = async (addr: Address) => {
    if (!window.confirm("Delete this address?")) return;
    try {
      await deleteAddress(addr.id);
      toast.success("Address deleted.");
      await loadAll();
    } catch (err) {
      toast.error(extractApiError(err, "Could not delete address."));
    }
  };

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--kv-hairline)] pb-4">
        <div>
          <p className="kv-mono text-[10px] text-[var(--kv-cobalt)]">
            {authProvider === "google" || authProvider === "both"
              ? "Google-connected account"
              : "Customer account"}
          </p>
          <h1 className="kv-display kv-glitch text-4xl text-[var(--kv-ink)]">
            My Account
          </h1>
        </div>
      </div>

      {/* Personal Profile Form */}
      <section className="kv-hairline-card p-5 sm:p-6 space-y-5">
        <div className="flex items-center gap-2 border-b border-[var(--kv-hairline)] pb-3">
          <UserIcon className="h-4 w-4 text-[var(--kv-cobalt)]" />
          <h2 className="kv-mono text-xs font-semibold text-[var(--kv-ink)]">
            Personal Details &amp; Default Delivery Address
          </h2>
        </div>

        {profileLoading ? (
          <div className="h-40 animate-pulse bg-[var(--kv-wash)]/50" />
        ) : (
          <form onSubmit={(e) => void handleSaveProfile(e)} className="space-y-5">
            {profileError && (
              <div
                role="alert"
                className="border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-700"
              >
                {profileError}
              </div>
            )}

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                  Full Name *
                </label>
                <input
                  required
                  value={profile.name}
                  onChange={(e) => setProfile({ ...profile, name: e.target.value })}
                  placeholder="Enter your full name"
                  className="w-full border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                />
              </div>

              <div className="space-y-1.5">
                <label className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                  Email (Read-only)
                </label>
                <input
                  type="email"
                  value={email}
                  readOnly
                  disabled
                  className="w-full border border-[var(--kv-hairline)] bg-[var(--kv-wash)]/50 px-3 py-2 text-sm text-[var(--kv-muted-1)] cursor-not-allowed"
                />
              </div>

              <div className="space-y-1.5">
                <label className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                  Phone Number (10-digit Indian mobile)
                </label>
                <input
                  type="tel"
                  inputMode="numeric"
                  value={profile.phone}
                  onChange={(e) => setProfile({ ...profile, phone: e.target.value })}
                  placeholder="e.g. 9876543210"
                  className="w-full border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-1.5">
                  <label className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                    Age
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={120}
                    step={1}
                    value={profile.age}
                    onChange={(e) => setProfile({ ...profile, age: e.target.value })}
                    placeholder="Optional"
                    className="w-full border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                  />
                </div>

                <div className="space-y-1.5">
                  <label className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                    Gender (Optional)
                  </label>
                  <select
                    value={profile.gender}
                    onChange={(e) => setProfile({ ...profile, gender: e.target.value })}
                    className="w-full border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                  >
                    <option value="">Select...</option>
                    <option value="male">Male</option>
                    <option value="female">Female</option>
                    <option value="other">Other</option>
                    <option value="prefer_not_to_say">Prefer not to say</option>
                  </select>
                </div>
              </div>
            </div>

            <div className="space-y-3 border-t border-[var(--kv-hairline)] pt-4">
              <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                Delivery Address (used automatically at checkout)
              </p>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <input
                  value={profile.line1}
                  onChange={(e) => setProfile({ ...profile, line1: e.target.value })}
                  placeholder="House / Flat / Street (Line 1)"
                  className="sm:col-span-2 w-full border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                />
                <input
                  value={profile.line2}
                  onChange={(e) => setProfile({ ...profile, line2: e.target.value })}
                  placeholder="Landmark / Area (Line 2, optional)"
                  className="sm:col-span-2 w-full border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                />
                <input
                  value={profile.city}
                  onChange={(e) => setProfile({ ...profile, city: e.target.value })}
                  placeholder="City"
                  className="w-full border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                />
                <input
                  value={profile.state}
                  onChange={(e) => setProfile({ ...profile, state: e.target.value })}
                  placeholder="State"
                  className="w-full border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                />
                <input
                  inputMode="numeric"
                  maxLength={6}
                  value={profile.pincode}
                  onChange={(e) => setProfile({ ...profile, pincode: e.target.value })}
                  placeholder="6-digit Pincode"
                  className="w-full border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                />
              </div>
            </div>

            <div className="flex justify-end">
              <button
                type="submit"
                disabled={profileSaving}
                className="kv-btn-primary"
              >
                <Save className="h-4 w-4" />
                {profileSaving ? "Saving..." : "Save Profile"}
              </button>
            </div>
          </form>
        )}
      </section>

      {/* Saved Addresses */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="kv-mono text-xs font-semibold text-[var(--kv-ink)]">
            Saved Delivery Addresses
          </h2>
          <button
            type="button"
            onClick={() => setShowForm((s) => !s)}
            className="kv-btn-secondary !py-2 !text-[10px]"
          >
            <Plus className="h-3.5 w-3.5" />
            Add Another Address
          </button>
        </div>

        {showForm && (
          <form
            onSubmit={(e) => void handleAdd(e)}
            className="kv-hairline-card p-5 grid grid-cols-1 gap-3 sm:grid-cols-2"
          >
            <input
              required
              placeholder="Full Name"
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              className="border border-[var(--kv-hairline)] px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
            />
            <input
              required
              placeholder="Phone"
              value={form.phone}
              onChange={(e) => setForm({ ...form, phone: e.target.value })}
              className="border border-[var(--kv-hairline)] px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
            />
            <input
              required
              placeholder="Address Line 1"
              value={form.line1}
              onChange={(e) => setForm({ ...form, line1: e.target.value })}
              className="sm:col-span-2 border border-[var(--kv-hairline)] px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
            />
            <input
              placeholder="Address Line 2 (optional)"
              value={form.line2}
              onChange={(e) => setForm({ ...form, line2: e.target.value })}
              className="sm:col-span-2 border border-[var(--kv-hairline)] px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
            />
            <input
              required
              placeholder="City"
              value={form.city}
              onChange={(e) => setForm({ ...form, city: e.target.value })}
              className="border border-[var(--kv-hairline)] px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
            />
            <input
              required
              placeholder="State"
              value={form.state}
              onChange={(e) => setForm({ ...form, state: e.target.value })}
              className="border border-[var(--kv-hairline)] px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
            />
            <input
              required
              placeholder="Pincode"
              value={form.pincode}
              onChange={(e) => setForm({ ...form, pincode: e.target.value })}
              className="border border-[var(--kv-hairline)] px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
            />
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={form.is_default}
                onChange={(e) => setForm({ ...form, is_default: e.target.checked })}
              />
              Set as default address
            </label>
            <div className="sm:col-span-2 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowForm(false)}
                className="kv-btn-secondary"
              >
                Cancel
              </button>
              <button type="submit" className="kv-btn-primary">
                Save Address
              </button>
            </div>
          </form>
        )}

        {addresses.length === 0 ? (
          <div className="kv-hairline-card p-10 text-center text-sm text-[var(--kv-muted-1)]">
            No saved delivery addresses yet.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {addresses.map((addr) => (
              <div key={addr.id} className="kv-hairline-card p-5 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <p className="font-semibold">{addr.name}</p>
                  {addr.is_default && (
                    <span className="kv-mono rounded-full border border-[var(--kv-cobalt)] bg-[var(--kv-wash)] px-2.5 py-0.5 text-[9px] text-[var(--kv-cobalt)]">
                      Default
                    </span>
                  )}
                </div>
                <p className="text-xs text-[var(--kv-muted-1)]">{addr.phone}</p>
                <p className="text-sm text-[var(--kv-muted-1)]">
                  {addr.line1}
                  {addr.line2 ? `, ${addr.line2}` : ""}
                  <br />
                  {addr.city}, {addr.state} - {addr.pincode}
                </p>
                <div className="flex items-center justify-between pt-2 border-t border-[var(--kv-hairline)]">
                  {!addr.is_default ? (
                    <button
                      type="button"
                      onClick={() => void handleSetDefault(addr)}
                      className="kv-mono text-[10px] text-[var(--kv-cobalt)] hover:underline cursor-pointer"
                    >
                      Set Default
                    </button>
                  ) : (
                    <span />
                  )}
                  <button
                    type="button"
                    onClick={() => void handleDelete(addr)}
                    className="text-[var(--kv-muted-2)] hover:text-[var(--kv-ink)] cursor-pointer"
                    aria-label="Delete address"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
