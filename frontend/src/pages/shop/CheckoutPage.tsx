import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Check, MapPin, Plus, Store, Truck } from "lucide-react";
import { toast } from "sonner";

import { useAuth } from "@/context/AuthContext";
import { useCart } from "@/context/CartContext";
import { extractApiError } from "@/lib/api";
import { formatINR } from "@/lib/posApi";
import {
  checkoutOrder,
  createAddress,
  createRazorpayPayment,
  fetchAddresses,
  fetchCustomerProfile,
  verifyRazorpayPayment,
} from "@/lib/shopApi";
import type {
  Address,
  FulfillmentType,
  OrderDetail,
  OrderPaymentMethod,
} from "@/types/shop";

declare global {
  interface Window {
    Razorpay?: new (options: Record<string, unknown>) => {
      open: () => void;
      on: (event: string, cb: (resp: unknown) => void) => void;
    };
  }
}

function loadRazorpayScript(): Promise<boolean> {
  if (window.Razorpay) return Promise.resolve(true);
  return new Promise((resolve) => {
    const script = document.createElement("script");
    script.src = "https://checkout.razorpay.com/v1/checkout.js";
    script.async = true;
    script.onload = () => resolve(true);
    script.onerror = () => resolve(false);
    document.body.appendChild(script);
  });
}

const STEPS = ["ADDRESS", "DELIVERY", "PAYMENT", "REVIEW"] as const;

export function CheckoutPage() {
  const basePath = "/shop";
  const { user } = useAuth();
  const { cart, refreshCart } = useCart();
  const navigate = useNavigate();

  const [step, setStep] = useState(0);
  const [addresses, setAddresses] = useState<Address[]>([]);
  const [selectedAddressId, setSelectedAddressId] = useState<number | null>(null);
  const [showNewAddress, setShowNewAddress] = useState(false);

  const [addrForm, setAddrForm] = useState({
    name: user?.name ?? "",
    phone: user?.phone ?? "",
    line1: "",
    line2: "",
    city: "",
    state: "",
    pincode: "",
    is_default: true,
  });

  const [fulfillment, setFulfillment] = useState<FulfillmentType>("delivery");
  const [paymentMethod, setPaymentMethod] = useState<OrderPaymentMethod>("cod");
  const [notes, setNotes] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [pendingOrder, setPendingOrder] = useState<OrderDetail | null>(null);
  const [paymentError, setPaymentError] = useState<string | null>(null);

  const [savedPhone, setSavedPhone] = useState(user?.phone ?? "");

  const loadAddresses = useCallback(async () => {
    try {
      const [list, profile] = await Promise.all([
        fetchAddresses(),
        fetchCustomerProfile().catch(() => null),
      ]);
      setAddresses(list);
      const preferred =
        (profile?.default_address &&
          list.find((a) => a.id === profile.default_address!.id)) ??
        list.find((a) => a.is_default) ??
        list[0] ??
        null;
      if (preferred) setSelectedAddressId((prev) => prev ?? preferred.id);
      if (profile) {
        const phoneToUse = profile.phone || preferred?.phone || "";
        if (phoneToUse) setSavedPhone(phoneToUse);
        setAddrForm((prev) => ({
          ...prev,
          name: prev.name || profile.name || "",
          phone: prev.phone || phoneToUse,
        }));
      }
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    void loadAddresses();
  }, [loadAddresses]);

  const handleSaveAddress = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    try {
      const created = await createAddress({
        ...addrForm,
        line2: addrForm.line2.trim() || null,
      });
      toast.success("Address saved.");
      setShowNewAddress(false);
      await loadAddresses();
      setSelectedAddressId(created.id);
    } catch (err) {
      toast.error(extractApiError(err, "Could not save address."));
    }
  };

  const subtotal = cart ? Number(cart.subtotal) : 0;
  const threshold = cart ? Number(cart.free_delivery_threshold) : 500;
  const deliveryFee =
    fulfillment === "pickup" || subtotal === 0 || subtotal >= threshold
      ? 0
      : cart
        ? Number(cart.delivery_fee)
        : 40;
  const total = subtotal + deliveryFee;

  const openRazorpayCheckout = async (order: OrderDetail) => {
    setPaymentError(null);
    const loaded = await loadRazorpayScript();
    if (!loaded) {
      setPaymentError("Failed to load Razorpay Checkout script. Check internet access.");
      return;
    }

    try {
      const rzp = await createRazorpayPayment(order.id);
      const instance = new window.Razorpay!({
        key: rzp.key_id,
        amount: rzp.amount,
        currency: rzp.currency,
        name: "Sai SmartRetail",
        description: `Order ${rzp.order_number}`,
        order_id: rzp.razorpay_order_id,
        prefill: {
          name: user?.name ?? "",
          email: user?.email ?? "",
          contact: savedPhone || user?.phone || "",
        },
        theme: { color: "#2f63ff" },
        handler: async (response: {
          razorpay_order_id: string;
          razorpay_payment_id: string;
          razorpay_signature: string;
        }) => {
          try {
            await verifyRazorpayPayment(order.id, response);
            toast.success("Payment verified!");
            await refreshCart();
            navigate(`${basePath}/orders/${order.id}/success`, { replace: true });
          } catch (err) {
            setPaymentError(
              extractApiError(err, "Payment verification failed. Please retry.")
            );
          }
        },
        modal: {
          ondismiss: () => {
            setPaymentError(
              "Payment cancelled. Stock is temporarily reserved — you can retry below."
            );
          },
        },
      });
      instance.open();
    } catch (err) {
      setPaymentError(extractApiError(err, "Could not initiate Razorpay test payment."));
    }
  };

  const handlePlaceOrder = async () => {
    if (fulfillment === "delivery" && !selectedAddressId) {
      toast.error("Please select or add a delivery address.");
      setStep(0);
      return;
    }

    setSubmitting(true);
    setPaymentError(null);
    try {
      const order = pendingOrder
        ? pendingOrder
        : await checkoutOrder({
            fulfillment_type: fulfillment,
            address_id: fulfillment === "delivery" ? selectedAddressId ?? undefined : undefined,
            payment_method: paymentMethod,
            notes: notes.trim() || undefined,
          });

      await refreshCart();

      if (paymentMethod === "online") {
        setPendingOrder(order);
        await openRazorpayCheckout(order);
      } else {
        toast.success(`Order placed: ${order.order_number}`);
        navigate(`${basePath}/orders/${order.id}/success`, { replace: true });
      }
    } catch (err) {
      toast.error(extractApiError(err, "Checkout failed."));
    } finally {
      setSubmitting(false);
    }
  };

  if (!pendingOrder && (!cart || cart.items.length === 0)) {
    return (
      <div className="py-16 text-center space-y-4">
        <h1 className="kv-display text-3xl text-[var(--kv-muted-2)]">Cart Is Empty</h1>
        <Link to={`${basePath}/products`} className="kv-btn-primary inline-flex">
          Browse Shop
        </Link>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="border-b border-[var(--kv-hairline)] pb-4 space-y-4">
        <h1 className="kv-display kv-glitch text-4xl text-[var(--kv-ink)]">Checkout</h1>
        <div className="flex flex-wrap items-center gap-2">
          {STEPS.map((label, idx) => (
            <button
              key={label}
              type="button"
              onClick={() => !pendingOrder && setStep(idx)}
              className={`kv-mono inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-[10px] transition-colors cursor-pointer ${
                idx === step
                  ? "border-[var(--kv-cobalt)] bg-[var(--kv-cobalt)] text-white"
                  : idx < step
                    ? "border-[var(--kv-cobalt)] bg-[var(--kv-wash)] text-[var(--kv-cobalt)]"
                    : "border-[var(--kv-hairline)] text-[var(--kv-muted-2)]"
              }`}
            >
              {idx < step && <Check className="h-3 w-3" />}
              {idx + 1}. {label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12 items-start">
        <div className="lg:col-span-8 space-y-5">
          {paymentError && (
            <div className="kv-hairline-card border-[var(--kv-cobalt)] bg-[var(--kv-wash)] p-4 space-y-3">
              <p className="text-sm font-medium text-[var(--kv-ink)]">{paymentError}</p>
              {pendingOrder && (
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => void openRazorpayCheckout(pendingOrder)}
                    className="kv-btn-primary"
                  >
                    Retry Online Payment
                  </button>
                  <Link
                    to={`${basePath}/orders/${pendingOrder.id}`}
                    className="kv-btn-secondary"
                  >
                    View Order
                  </Link>
                </div>
              )}
            </div>
          )}

          {/* Step 0: Address */}
          {step === 0 && (
            <div className="kv-hairline-card p-5 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="kv-mono text-xs font-semibold flex items-center gap-2">
                  <MapPin className="h-4 w-4 text-[var(--kv-cobalt)]" />
                  Delivery Address
                </h2>
                <button
                  type="button"
                  onClick={() => setShowNewAddress((s) => !s)}
                  className="kv-btn-secondary !px-3 !py-1.5 !text-[10px]"
                >
                  <Plus className="h-3 w-3" />
                  New Address
                </button>
              </div>

              {showNewAddress && (
                <form
                  onSubmit={(e) => void handleSaveAddress(e)}
                  className="grid grid-cols-1 gap-3 sm:grid-cols-2 border border-[var(--kv-hairline)] bg-[var(--kv-wash)]/40 p-4"
                >
                  <input
                    required
                    placeholder="Full Name"
                    value={addrForm.name}
                    onChange={(e) => setAddrForm({ ...addrForm, name: e.target.value })}
                    className="border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm"
                  />
                  <input
                    required
                    placeholder="Phone"
                    value={addrForm.phone}
                    onChange={(e) => setAddrForm({ ...addrForm, phone: e.target.value })}
                    className="border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm"
                  />
                  <input
                    required
                    placeholder="Address Line 1"
                    value={addrForm.line1}
                    onChange={(e) => setAddrForm({ ...addrForm, line1: e.target.value })}
                    className="sm:col-span-2 border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm"
                  />
                  <input
                    placeholder="Line 2 (optional)"
                    value={addrForm.line2}
                    onChange={(e) => setAddrForm({ ...addrForm, line2: e.target.value })}
                    className="sm:col-span-2 border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm"
                  />
                  <input
                    required
                    placeholder="City"
                    value={addrForm.city}
                    onChange={(e) => setAddrForm({ ...addrForm, city: e.target.value })}
                    className="border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm"
                  />
                  <input
                    required
                    placeholder="State"
                    value={addrForm.state}
                    onChange={(e) => setAddrForm({ ...addrForm, state: e.target.value })}
                    className="border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm"
                  />
                  <input
                    required
                    placeholder="Pincode"
                    value={addrForm.pincode}
                    onChange={(e) => setAddrForm({ ...addrForm, pincode: e.target.value })}
                    className="border border-[var(--kv-hairline)] bg-white px-3 py-2 text-sm"
                  />
                  <div className="flex items-center justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setShowNewAddress(false)}
                      className="kv-btn-secondary !py-2 !text-[10px]"
                    >
                      Cancel
                    </button>
                    <button type="submit" className="kv-btn-primary !py-2 !text-[10px]">
                      Save
                    </button>
                  </div>
                </form>
              )}

              {addresses.length === 0 ? (
                <p className="text-sm text-[var(--kv-muted-1)]">
                  No saved addresses yet. Add one above, or choose Store Pickup in the
                  next step.
                </p>
              ) : (
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  {addresses.map((addr) => (
                    <button
                      key={addr.id}
                      type="button"
                      onClick={() => setSelectedAddressId(addr.id)}
                      className={`text-left border p-4 space-y-1 transition-colors cursor-pointer ${
                        selectedAddressId === addr.id
                          ? "border-[var(--kv-cobalt)] bg-[var(--kv-wash)]"
                          : "border-[var(--kv-hairline)] hover:border-[var(--kv-cobalt)]"
                      }`}
                    >
                      <p className="font-semibold text-sm">{addr.name}</p>
                      <p className="text-xs text-[var(--kv-muted-1)]">{addr.phone}</p>
                      <p className="text-xs text-[var(--kv-muted-1)]">
                        {addr.line1}
                        {addr.line2 ? `, ${addr.line2}` : ""}, {addr.city}, {addr.state} -{" "}
                        {addr.pincode}
                      </p>
                    </button>
                  ))}
                </div>
              )}

              <div className="flex justify-end pt-2">
                <button
                  type="button"
                  onClick={() => setStep(1)}
                  className="kv-btn-primary"
                >
                  Continue to Delivery
                </button>
              </div>
            </div>
          )}

          {/* Step 1: Delivery / Pickup */}
          {step === 1 && (
            <div className="kv-hairline-card p-5 space-y-4">
              <h2 className="kv-mono text-xs font-semibold">Fulfillment Method</h2>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <button
                  type="button"
                  onClick={() => setFulfillment("delivery")}
                  className={`border p-5 text-left space-y-2 transition-colors cursor-pointer ${
                    fulfillment === "delivery"
                      ? "border-[var(--kv-cobalt)] bg-[var(--kv-wash)]"
                      : "border-[var(--kv-hairline)]"
                  }`}
                >
                  <Truck className="h-5 w-5 text-[var(--kv-cobalt)]" />
                  <p className="font-semibold">Home Delivery</p>
                  <p className="text-xs text-[var(--kv-muted-1)]">
                    Delivered to your selected address. Free above {formatINR(threshold)}.
                  </p>
                </button>
                <button
                  type="button"
                  onClick={() => setFulfillment("pickup")}
                  className={`border p-5 text-left space-y-2 transition-colors cursor-pointer ${
                    fulfillment === "pickup"
                      ? "border-[var(--kv-cobalt)] bg-[var(--kv-wash)]"
                      : "border-[var(--kv-hairline)]"
                  }`}
                >
                  <Store className="h-5 w-5 text-[var(--kv-cobalt)]" />
                  <p className="font-semibold">Store Pickup (Free)</p>
                  <p className="text-xs text-[var(--kv-muted-1)]">
                    Collect directly from our store counter once marked Ready for Pickup.
                  </p>
                </button>
              </div>
              <div className="flex justify-between pt-2">
                <button type="button" onClick={() => setStep(0)} className="kv-btn-secondary">
                  Back
                </button>
                <button type="button" onClick={() => setStep(2)} className="kv-btn-primary">
                  Continue to Payment
                </button>
              </div>
            </div>
          )}

          {/* Step 2: Payment */}
          {step === 2 && (
            <div className="kv-hairline-card p-5 space-y-4">
              <h2 className="kv-mono text-xs font-semibold">Payment Method</h2>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <button
                  type="button"
                  onClick={() => setPaymentMethod("cod")}
                  className={`border p-5 text-left space-y-1 transition-colors cursor-pointer ${
                    paymentMethod === "cod"
                      ? "border-[var(--kv-cobalt)] bg-[var(--kv-wash)]"
                      : "border-[var(--kv-hairline)]"
                  }`}
                >
                  <p className="font-semibold">Cash on Delivery</p>
                  <p className="text-xs text-[var(--kv-muted-1)]">
                    Confirmed immediately. Pay cash when your order arrives or is picked up.
                  </p>
                </button>
                <button
                  type="button"
                  onClick={() => setPaymentMethod("online")}
                  className={`border p-5 text-left space-y-1 transition-colors cursor-pointer ${
                    paymentMethod === "online"
                      ? "border-[var(--kv-cobalt)] bg-[var(--kv-wash)]"
                      : "border-[var(--kv-hairline)]"
                  }`}
                >
                  <p className="font-semibold">Pay Online (Razorpay Test)</p>
                  <p className="text-xs text-[var(--kv-muted-1)]">
                    UPI, Card, or Netbanking in Razorpay Test Mode.
                  </p>
                </button>
              </div>
              <div className="flex justify-between pt-2">
                <button type="button" onClick={() => setStep(1)} className="kv-btn-secondary">
                  Back
                </button>
                <button type="button" onClick={() => setStep(3)} className="kv-btn-primary">
                  Review Order
                </button>
              </div>
            </div>
          )}

          {/* Step 3: Review */}
          {step === 3 && (
            <div className="kv-hairline-card p-5 space-y-4">
              <h2 className="kv-mono text-xs font-semibold">Review &amp; Confirm</h2>
              <div className="space-y-2 text-sm border-b border-[var(--kv-hairline)] pb-4">
                <p>
                  <span className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                    Fulfillment:{" "}
                  </span>
                  <strong className="uppercase">{fulfillment}</strong>
                </p>
                <p>
                  <span className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                    Payment:{" "}
                  </span>
                  <strong className="uppercase">
                    {paymentMethod === "cod" ? "Cash on Delivery" : "Razorpay Online (Test)"}
                  </strong>
                </p>
              </div>
              <div className="space-y-1.5">
                <label className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                  Order Notes (optional)
                </label>
                <input
                  type="text"
                  placeholder="Ring bell, leave at gate, etc."
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  className="w-full border border-[var(--kv-hairline)] px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                />
              </div>
              <div className="flex justify-between pt-2">
                <button type="button" onClick={() => setStep(2)} className="kv-btn-secondary">
                  Back
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => void handlePlaceOrder()}
                  className="kv-btn-primary !px-8"
                >
                  {submitting
                    ? "Placing Order..."
                    : paymentMethod === "online"
                      ? `Pay ${formatINR(total)}`
                      : "Place Order"}
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Sticky Summary */}
        <aside className="lg:col-span-4 kv-hairline-card p-5 space-y-4 lg:sticky lg:top-20">
          <h2 className="kv-mono text-xs font-semibold">Order Summary</h2>
          <ul className="divide-y divide-[var(--kv-hairline)] text-sm">
            {(pendingOrder?.items ?? cart?.items ?? []).map((item) => (
              <li key={item.id} className="py-2 flex justify-between gap-2">
                <span className="truncate">
                  {item.product_name} &times; {item.quantity}
                </span>
                <span className="kv-money shrink-0">{formatINR(item.line_total)}</span>
              </li>
            ))}
          </ul>
          <div className="space-y-1 text-sm border-t border-[var(--kv-hairline)] pt-3">
            <div className="flex justify-between">
              <span className="text-[var(--kv-muted-1)]">Subtotal</span>
              <span className="kv-money">
                {formatINR(pendingOrder ? pendingOrder.subtotal : subtotal)}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-[var(--kv-muted-1)]">Delivery</span>
              <span className="kv-money">
                {(pendingOrder ? Number(pendingOrder.delivery_fee) : deliveryFee) === 0
                  ? "FREE"
                  : formatINR(pendingOrder ? pendingOrder.delivery_fee : deliveryFee)}
              </span>
            </div>
          </div>
          <div className="flex items-baseline justify-between border-t border-[var(--kv-hairline)] pt-3">
            <span className="kv-mono text-xs font-semibold">Total</span>
            <span className="kv-display text-4xl text-[var(--kv-cobalt)] kv-money">
              {formatINR(pendingOrder ? pendingOrder.total_amount : total)}
            </span>
          </div>
        </aside>
      </div>
    </div>
  );
}
