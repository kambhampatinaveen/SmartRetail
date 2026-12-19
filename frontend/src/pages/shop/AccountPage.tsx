import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";

import { useAuth } from "@/context/AuthContext";
import { extractApiError } from "@/lib/api";
import {
  createAddress,
  deleteAddress,
  fetchAddresses,
  updateAddress,
} from "@/lib/shopApi";
import type { Address } from "@/types/shop";

export function AccountPage() {
  const { user } = useAuth();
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

  const load = useCallback(async () => {
    try {
      setAddresses(await fetchAddresses());
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load addresses."));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleAdd = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    try {
      await createAddress({ ...form, line2: form.line2.trim() || null });
      toast.success("Address added.");
      setShowForm(false);
      setForm({
        name: user?.name ?? "",
        phone: user?.phone ?? "",
        line1: "",
        line2: "",
        city: "",
        state: "",
        pincode: "",
        is_default: false,
      });
      await load();
    } catch (err) {
      toast.error(extractApiError(err, "Could not add address."));
    }
  };

  const handleSetDefault = async (addr: Address) => {
    try {
      await updateAddress(addr.id, { is_default: true });
      toast.success("Default address updated.");
      await load();
    } catch (err) {
      toast.error(extractApiError(err, "Failed to update default address."));
    }
  };

  const handleDelete = async (addr: Address) => {
    if (!window.confirm("Delete this address?")) return;
    try {
      await deleteAddress(addr.id);
      toast.success("Address deleted.");
      await load();
    } catch (err) {
      toast.error(extractApiError(err, "Could not delete address."));
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--kv-hairline)] pb-4">
        <div>
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
            {user?.email}
          </p>
          <h1 className="kv-display kv-glitch text-4xl text-[var(--kv-ink)]">
            Account &amp; Addresses
          </h1>
        </div>
        <button
          type="button"
          onClick={() => setShowForm((s) => !s)}
          className="kv-btn-primary"
        >
          <Plus className="h-4 w-4" />
          Add Address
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
            className="border border-[var(--kv-hairline)] px-3 py-2 text-sm"
          />
          <input
            required
            placeholder="Phone"
            value={form.phone}
            onChange={(e) => setForm({ ...form, phone: e.target.value })}
            className="border border-[var(--kv-hairline)] px-3 py-2 text-sm"
          />
          <input
            required
            placeholder="Address Line 1"
            value={form.line1}
            onChange={(e) => setForm({ ...form, line1: e.target.value })}
            className="sm:col-span-2 border border-[var(--kv-hairline)] px-3 py-2 text-sm"
          />
          <input
            placeholder="Address Line 2 (optional)"
            value={form.line2}
            onChange={(e) => setForm({ ...form, line2: e.target.value })}
            className="sm:col-span-2 border border-[var(--kv-hairline)] px-3 py-2 text-sm"
          />
          <input
            required
            placeholder="City"
            value={form.city}
            onChange={(e) => setForm({ ...form, city: e.target.value })}
            className="border border-[var(--kv-hairline)] px-3 py-2 text-sm"
          />
          <input
            required
            placeholder="State"
            value={form.state}
            onChange={(e) => setForm({ ...form, state: e.target.value })}
            className="border border-[var(--kv-hairline)] px-3 py-2 text-sm"
          />
          <input
            required
            placeholder="Pincode"
            value={form.pincode}
            onChange={(e) => setForm({ ...form, pincode: e.target.value })}
            className="border border-[var(--kv-hairline)] px-3 py-2 text-sm"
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
    </div>
  );
}
