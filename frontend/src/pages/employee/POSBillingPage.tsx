import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from "react";
import {
  AlertTriangle,
  Camera,
  Minus,
  Plus,
  Search,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";

import { BarcodeCameraScanner } from "@/components/pos/BarcodeCameraScanner";
import { CountUpNumber } from "@/components/pos/CountUpNumber";
import { ReceiptModal } from "@/components/pos/ReceiptModal";
import { ProductFormDialog } from "@/components/shared/ProductFormDialog";
import { useAuth } from "@/context/AuthContext";
import { extractApiError } from "@/lib/api";
import { normalizeBarcode } from "@/lib/barcode";
import { playTone } from "@/lib/beep";
import { fetchCategories, lookupBarcodeUnified } from "@/lib/managerApi";
import {
  formatINR,
  lookupByBarcode,
  searchPOSProducts,
  submitCheckout,
} from "@/lib/posApi";
import type { Category, UnifiedBarcodeLookupResponse } from "@/types/manager";
import type {
  CartLine,
  Invoice,
  POSPaymentMethod,
  POSProduct,
} from "@/types/pos";

function makeIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `pos-${crypto.randomUUID()}`;
  }
  return `pos-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

const PAYMENT_METHODS: POSPaymentMethod[] = ["cash", "upi", "card"];

export function POSBillingPage() {
  const { user } = useAuth();
  const barcodeInputRef = useRef<HTMLInputElement | null>(null);
  const lineSeqRef = useRef(1);

  const [barcodeInput, setBarcodeInput] = useState("");
  const [lookingUp, setLookingUp] = useState(false);
  const [cameraOpen, setCameraOpen] = useState(false);
  const [unknownBarcode, setUnknownBarcode] = useState<string | null>(null);
  const [unknownLookup, setUnknownLookup] =
    useState<UnifiedBarcodeLookupResponse | null>(null);
  const [addModalOpen, setAddModalOpen] = useState(false);
  const [categories, setCategories] = useState<Category[]>([]);

  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<POSProduct[]>([]);
  const [searching, setSearching] = useState(false);

  const [cart, setCart] = useState<CartLine[]>([]);
  const [paymentMethod, setPaymentMethod] = useState<POSPaymentMethod>("cash");
  const [amountReceived, setAmountReceived] = useState("");
  const [customerName, setCustomerName] = useState("");
  const [customerPhone, setCustomerPhone] = useState("");
  const [idempotencyKey, setIdempotencyKey] = useState<string>(() =>
    makeIdempotencyKey()
  );
  const [checkingOut, setCheckingOut] = useState(false);

  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [invoiceOpen, setInvoiceOpen] = useState(false);

  const focusBarcode = useCallback(() => {
    window.setTimeout(() => {
      barcodeInputRef.current?.focus();
    }, 20);
  }, []);

  useEffect(() => {
    focusBarcode();
  }, [focusBarcode]);

  // Add a product to the frontend cart ONLY (no DB stock deduction until checkout).
  const addProductToCart = useCallback(
    (product: POSProduct) => {
      if (product.available_quantity <= 0) {
        playTone("error");
        toast.error(`${product.name} is out of stock.`);
        focusBarcode();
        return;
      }

      setCart((prev) => {
        const existing = prev.find((line) => line.product.id === product.id);
        if (existing) {
          const nextQty = existing.quantity + 1;
          if (nextQty > product.available_quantity) {
            playTone("error");
            toast.warning(
              `Only ${product.available_quantity} in stock for ${product.name}.`
            );
          } else {
            playTone("success");
          }
          return prev.map((line) =>
            line.product.id === product.id
              ? { ...line, product, quantity: nextQty }
              : line
          );
        }
        playTone("success");
        return [
          { product, quantity: 1, addedKey: lineSeqRef.current++ },
          ...prev,
        ];
      });
      focusBarcode();
    },
    [focusBarcode]
  );

  const handleBarcodeLookup = useCallback(
    async (rawCode: string) => {
      const code = normalizeBarcode(rawCode);
      if (!code) return;
      setLookingUp(true);
      setUnknownBarcode(null);
      try {
        const product = await lookupByBarcode(code);
        addProductToCart(product);
        setBarcodeInput("");
      } catch (err: unknown) {
        playTone("error");
        const axiosErr = err as {
          response?: { status?: number; data?: { code?: string; detail?: string; barcode?: string } };
        };
        const errCode = axiosErr.response?.data?.code;
        const msg = extractApiError(
          err,
          `Barcode ${code} is not linked to any product.`
        );
        if (errCode === "not_found" || axiosErr.response?.status === 404) {
          const targetCode = axiosErr.response?.data?.barcode || code;
          setUnknownBarcode(targetCode);
          // Load categories and run unified catalog/external lookup to open the drawer.
          try {
            const [cats, unified] = await Promise.all([
              categories.length > 0 ? Promise.resolve(categories) : fetchCategories(),
              lookupBarcodeUnified(targetCode),
            ]);
            if (categories.length === 0) setCategories(cats);
            setUnknownLookup(unified);
            setAddModalOpen(true);
          } catch {
            setUnknownLookup(null);
          }
        }
        toast.error(msg);
        setBarcodeInput("");
        focusBarcode();
      } finally {
        setLookingUp(false);
      }
    },
    [addProductToCart, focusBarcode, categories]
  );

  const openQuickAddProduct = async () => {
    if (categories.length === 0) {
      try {
        setCategories(await fetchCategories());
      } catch {
        // dialog will show empty select
      }
    }
    if (unknownBarcode && !unknownLookup) {
      try {
        setUnknownLookup(await lookupBarcodeUnified(unknownBarcode));
      } catch {
        setUnknownLookup(null);
      }
    }
    setAddModalOpen(true);
  };

  const handleBarcodeSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void handleBarcodeLookup(barcodeInput);
  };

  // Debounced product search
  useEffect(() => {
    const q = searchQuery.trim();
    if (!q) {
      setSearchResults([]);
      return;
    }
    let active = true;
    const timer = window.setTimeout(async () => {
      setSearching(true);
      try {
        const items = await searchPOSProducts(q);
        if (active) setSearchResults(items);
      } catch {
        if (active) setSearchResults([]);
      } finally {
        if (active) setSearching(false);
      }
    }, 200);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [searchQuery]);

  const updateLineQuantity = (productId: number, quantity: number) => {
    if (Number.isNaN(quantity) || quantity < 1) return;
    setCart((prev) =>
      prev.map((line) =>
        line.product.id === productId ? { ...line, quantity } : line
      )
    );
  };

  const removeLine = (productId: number) => {
    setCart((prev) => prev.filter((line) => line.product.id !== productId));
    focusBarcode();
  };

  const resetSale = useCallback(() => {
    setCart([]);
    setPaymentMethod("cash");
    setAmountReceived("");
    setCustomerName("");
    setCustomerPhone("");
    setBarcodeInput("");
    setSearchQuery("");
    setSearchResults([]);
    setIdempotencyKey(makeIdempotencyKey());
    focusBarcode();
  }, [focusBarcode]);

  const itemCount = useMemo(
    () => cart.reduce((sum, line) => sum + line.quantity, 0),
    [cart]
  );

  const totalAmount = useMemo(
    () =>
      cart.reduce(
        (sum, line) => sum + Number(line.product.price) * line.quantity,
        0
      ),
    [cart]
  );

  const hasStockWarning = useMemo(
    () => cart.some((line) => line.quantity > line.product.available_quantity),
    [cart]
  );

  const cashReceivedNum = amountReceived ? Number(amountReceived) : 0;
  const changeToReturn =
    paymentMethod === "cash" && !Number.isNaN(cashReceivedNum)
      ? Math.max(0, cashReceivedNum - totalAmount)
      : 0;
  const cashShort =
    paymentMethod === "cash" &&
    (amountReceived === "" || Number.isNaN(cashReceivedNum) || cashReceivedNum < totalAmount);

  const handleCheckout = useCallback(async () => {
    if (cart.length === 0) {
      toast.error("Cart is empty. Scan a barcode first.");
      return;
    }
    if (hasStockWarning) {
      toast.error("Adjust quantities exceeding available stock before checkout.");
      return;
    }
    if (paymentMethod === "cash" && cashShort) {
      toast.error("Enter an amount received equal to or greater than the total.");
      return;
    }
    if (checkingOut) return;

    setCheckingOut(true);
    try {
      const completed = await submitCheckout({
        items: cart.map((line) => ({
          product_id: line.product.id,
          quantity: line.quantity,
        })),
        payment_method: paymentMethod,
        amount_received:
          paymentMethod === "cash" ? cashReceivedNum.toFixed(2) : undefined,
        customer_name: customerName.trim() || undefined,
        customer_phone: customerPhone.trim() || undefined,
        idempotency_key: idempotencyKey,
      });

      playTone("success");
      toast.success(`Sale complete: ${completed.invoice_number}`);
      setInvoice(completed);
      setInvoiceOpen(true);
      setIdempotencyKey(makeIdempotencyKey());
    } catch (err) {
      playTone("error");
      toast.error(extractApiError(err, "Checkout failed. No stock was deducted."));
    } finally {
      setCheckingOut(false);
    }
  }, [
    cart,
    hasStockWarning,
    paymentMethod,
    cashShort,
    cashReceivedNum,
    customerName,
    customerPhone,
    idempotencyKey,
    checkingOut,
  ]);

  // Keyboard shortcuts: F2 focus barcode, F9 complete sale, Esc clear cart
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (invoiceOpen || cameraOpen) return;

      if (event.key === "F2") {
        event.preventDefault();
        focusBarcode();
      } else if (event.key === "F9") {
        event.preventDefault();
        void handleCheckout();
      } else if (event.key === "Escape" && cart.length > 0) {
        event.preventDefault();
        if (window.confirm("Clear all items from the current cart?")) {
          resetSale();
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [focusBarcode, handleCheckout, resetSale, cart.length, invoiceOpen, cameraOpen]);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--kv-hairline)] pb-4">
        <div>
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
            Supermarket Checkout Counter
          </p>
          <h1 className="kv-display kv-glitch text-3xl sm:text-4xl text-[var(--kv-ink)]">
            POS Billing
          </h1>
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 kv-mono text-[10px] text-[var(--kv-muted-2)]">
          <span>[F2] Scan</span>
          <span>[F9] Complete Sale</span>
          <span>[Esc] Clear Cart</span>
        </div>
      </div>

      {/* Responsive 3-column POS grid */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12 items-start">
        {/* LEFT: Barcode scanner + product search */}
        <section className="lg:col-span-3 space-y-4">
          <div className="kv-hairline-card p-4 space-y-3">
            <label
              htmlFor="pos-barcode-input"
              className="kv-mono block text-[10px] text-[var(--kv-muted-2)]"
            >
              Barcode Scanner (USB / Enter)
            </label>
            <form onSubmit={handleBarcodeSubmit} className="space-y-2.5">
              <input
                ref={barcodeInputRef}
                id="pos-barcode-input"
                type="text"
                autoComplete="off"
                placeholder="Scan or type barcode..."
                value={barcodeInput}
                onChange={(e) => setBarcodeInput(e.target.value)}
                className="w-full border border-[var(--kv-ink)] bg-white px-3.5 py-3 text-base font-mono text-[var(--kv-ink)] placeholder:text-[var(--kv-muted-2)] focus:border-[var(--kv-cobalt)] focus:outline-none"
              />
              <div className="flex gap-2">
                <button
                  type="submit"
                  disabled={lookingUp || !barcodeInput.trim()}
                  className="kv-btn-primary flex-1 !py-2"
                >
                  {lookingUp ? "Finding..." : "Add"}
                </button>
                <button
                  type="button"
                  onClick={() => setCameraOpen(true)}
                  className="kv-btn-secondary !px-3.5 !py-2"
                  title="Scan with camera"
                >
                  <Camera className="h-4 w-4" />
                  <span className="hidden sm:inline lg:hidden xl:inline">Scan</span>
                </button>
              </div>
            </form>

            {unknownBarcode && (
              <div className="border border-amber-300 bg-amber-50 p-3 space-y-2 text-xs text-amber-950">
                <p className="font-medium">
                  Barcode <span className="font-mono font-bold">{unknownBarcode}</span> is not linked to any product.
                </p>
                <button
                  type="button"
                  onClick={() => void openQuickAddProduct()}
                  className="kv-btn-primary w-full !py-1.5 !text-[10px]"
                >
                  Add this product
                </button>
              </div>
            )}
          </div>

          <div className="kv-hairline-card p-4 space-y-3">
            <label
              htmlFor="pos-search-input"
              className="kv-mono block text-[10px] text-[var(--kv-muted-2)]"
            >
              Product Search
            </label>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--kv-muted-2)]" />
              <input
                id="pos-search-input"
                type="text"
                placeholder="Search name or barcode..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-full border border-[var(--kv-hairline)] bg-white pl-9 pr-3 py-2 text-sm text-[var(--kv-ink)] placeholder:text-[var(--kv-muted-2)] focus:border-[var(--kv-cobalt)] focus:outline-none"
              />
            </div>

            {searching && (
              <p className="text-xs text-[var(--kv-muted-2)]">Searching...</p>
            )}

            {searchResults.length > 0 && (
              <ul className="max-h-72 divide-y divide-[var(--kv-hairline)] overflow-y-auto border-t border-[var(--kv-hairline)]">
                {searchResults.map((prod) => (
                  <li key={prod.id}>
                    <button
                      type="button"
                      onClick={() => addProductToCart(prod)}
                      className="flex w-full items-center justify-between gap-2 py-2.5 text-left hover:bg-[var(--kv-wash)] px-1 transition-colors cursor-pointer"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-[var(--kv-ink)]">
                          {prod.name}
                        </p>
                        <p className="text-[11px] text-[var(--kv-muted-2)]">
                          {prod.barcode} &middot; Stock: {prod.available_quantity}
                        </p>
                      </div>
                      <span className="shrink-0 text-sm font-semibold kv-money text-[var(--kv-cobalt)]">
                        {formatINR(prod.price)}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}

            {!searching && searchQuery.trim() && searchResults.length === 0 && (
              <p className="text-xs text-[var(--kv-muted-2)]">No matching products.</p>
            )}
          </div>
        </section>

        {/* CENTRE: Cart table */}
        <section className="lg:col-span-5 kv-hairline-card overflow-hidden">
          <div className="flex items-center justify-between border-b border-[var(--kv-hairline)] px-4 py-3">
            <h2 className="kv-mono text-[11px] font-semibold text-[var(--kv-ink)]">
              Cart ({itemCount} {itemCount === 1 ? "item" : "items"})
            </h2>
            {cart.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  if (window.confirm("Clear all items from the current cart?")) {
                    resetSale();
                  }
                }}
                className="kv-mono text-[10px] text-[var(--kv-muted-2)] hover:text-[var(--kv-cobalt)] cursor-pointer"
              >
                Clear
              </button>
            )}
          </div>

          {cart.length === 0 ? (
            <div className="p-12 text-center space-y-2">
              <p className="kv-display text-2xl text-[var(--kv-muted-2)]">
                Cart Empty
              </p>
              <p className="text-sm text-[var(--kv-muted-1)]">
                Scan a barcode or search a product to add it to the bill.
              </p>
              <p className="kv-mono text-[10px] text-[var(--kv-muted-2)] pt-2">
                Stock is deducted only when checkout completes
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-[var(--kv-hairline)] text-left kv-mono text-[10px] text-[var(--kv-muted-2)]">
                    <th className="px-4 py-2.5">Product</th>
                    <th className="px-2 py-2.5 text-right">Price</th>
                    <th className="px-2 py-2.5 text-center">Qty</th>
                    <th className="px-3 py-2.5 text-right">Total</th>
                    <th className="px-2 py-2.5 w-8" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--kv-hairline)]">
                  {cart.map((line) => {
                    const overStock =
                      line.quantity > line.product.available_quantity;
                    const lineTotal =
                      Number(line.product.price) * line.quantity;
                    return (
                      <tr
                        key={line.addedKey}
                        className={`kv-fade-up ${
                          overStock ? "bg-[var(--kv-wash)]" : ""
                        }`}
                      >
                        <td className="px-4 py-3">
                          <p className="font-medium text-[var(--kv-ink)]">
                            {line.product.name}
                          </p>
                          <p className="text-[11px] text-[var(--kv-muted-2)]">
                            Stock: {line.product.available_quantity} {line.product.unit}
                          </p>
                          {overStock && (
                            <p className="mt-0.5 inline-flex items-center gap-1 text-[11px] font-medium text-[var(--kv-cobalt)]">
                              <AlertTriangle className="h-3 w-3" />
                              Exceeds available stock
                            </p>
                          )}
                        </td>
                        <td className="px-2 py-3 text-right kv-money text-xs text-[var(--kv-muted-1)]">
                          {formatINR(line.product.price)}
                        </td>
                        <td className="px-2 py-3">
                          <div className="flex items-center justify-center gap-1">
                            <button
                              type="button"
                              aria-label="Decrease quantity"
                              onClick={() =>
                                line.quantity === 1
                                  ? removeLine(line.product.id)
                                  : updateLineQuantity(
                                      line.product.id,
                                      line.quantity - 1
                                    )
                              }
                              className="flex h-7 w-7 items-center justify-center rounded-full border border-[var(--kv-hairline)] hover:border-[var(--kv-cobalt)] hover:text-[var(--kv-cobalt)] cursor-pointer"
                            >
                              <Minus className="h-3 w-3" />
                            </button>
                            <input
                              type="number"
                              min={1}
                              value={line.quantity}
                              onChange={(e) =>
                                updateLineQuantity(
                                  line.product.id,
                                  parseInt(e.target.value, 10)
                                )
                              }
                              className="w-11 border border-[var(--kv-hairline)] py-1 text-center text-xs kv-money focus:border-[var(--kv-cobalt)] focus:outline-none"
                            />
                            <button
                              type="button"
                              aria-label="Increase quantity"
                              onClick={() =>
                                updateLineQuantity(
                                  line.product.id,
                                  line.quantity + 1
                                )
                              }
                              className="flex h-7 w-7 items-center justify-center rounded-full border border-[var(--kv-hairline)] hover:border-[var(--kv-cobalt)] hover:text-[var(--kv-cobalt)] cursor-pointer"
                            >
                              <Plus className="h-3 w-3" />
                            </button>
                          </div>
                        </td>
                        <td className="px-3 py-3 text-right font-semibold kv-money">
                          {formatINR(lineTotal)}
                        </td>
                        <td className="px-2 py-3 text-right">
                          <button
                            type="button"
                            aria-label="Remove item"
                            onClick={() => removeLine(line.product.id)}
                            className="p-1 text-[var(--kv-muted-2)] hover:text-[var(--kv-ink)] cursor-pointer"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* RIGHT: Sticky bill summary & payment panel */}
        <aside className="lg:col-span-4 lg:sticky lg:top-20 kv-hairline-card p-5 space-y-5">
          <div className="border-b border-[var(--kv-hairline)] pb-4">
            <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
              Amount Due
            </p>
            <p className="kv-display text-5xl sm:text-6xl text-[var(--kv-cobalt)] mt-2 break-words">
              <CountUpNumber
                value={totalAmount}
                decimals={2}
                prefix="₹"
                durationMs={550}
              />
            </p>
          </div>

          <div className="space-y-1.5 text-sm border-b border-[var(--kv-hairline)] pb-4">
            <div className="flex justify-between">
              <span className="text-[var(--kv-muted-1)]">Subtotal</span>
              <span className="kv-money font-medium">{formatINR(totalAmount)}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-[var(--kv-muted-1)]">Items</span>
              <span className="kv-money font-medium">{itemCount}</span>
            </div>
          </div>

          {/* Payment method pills */}
          <div className="space-y-2">
            <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
              Payment Method
            </p>
            <div className="grid grid-cols-3 gap-2">
              {PAYMENT_METHODS.map((method) => (
                <button
                  key={method}
                  type="button"
                  onClick={() => setPaymentMethod(method)}
                  className={`kv-btn-secondary !px-2 !py-2 !text-[11px] ${
                    paymentMethod === method ? "kv-btn-pill-active" : ""
                  }`}
                >
                  {method}
                </button>
              ))}
            </div>
          </div>

          {/* Cash received + change */}
          {paymentMethod === "cash" && (
            <div className="space-y-2.5 bg-[var(--kv-wash)] p-3.5 border border-[var(--kv-hairline)]">
              <label
                htmlFor="cash-received"
                className="kv-mono block text-[10px] text-[var(--kv-muted-1)]"
              >
                Amount Received (₹)
              </label>
              <input
                id="cash-received"
                type="number"
                step="0.01"
                min="0"
                placeholder={totalAmount > 0 ? totalAmount.toFixed(2) : "0.00"}
                value={amountReceived}
                onChange={(e) => setAmountReceived(e.target.value)}
                className="w-full border border-[var(--kv-hairline)] bg-white px-3 py-2 text-lg font-semibold kv-money focus:border-[var(--kv-cobalt)] focus:outline-none"
              />
              <div className="flex items-baseline justify-between pt-1">
                <span className="kv-mono text-[10px] text-[var(--kv-muted-1)]">
                  Change to Return
                </span>
                <span className="kv-display text-2xl kv-money text-[var(--kv-ink)]">
                  {formatINR(changeToReturn)}
                </span>
              </div>
            </div>
          )}

          {/* Optional walk-in customer fields */}
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            <input
              type="text"
              placeholder="Customer name (opt.)"
              value={customerName}
              onChange={(e) => setCustomerName(e.target.value)}
              className="border border-[var(--kv-hairline)] bg-white px-3 py-2 text-xs focus:border-[var(--kv-cobalt)] focus:outline-none"
            />
            <input
              type="tel"
              placeholder="Phone (opt.)"
              value={customerPhone}
              onChange={(e) => setCustomerPhone(e.target.value)}
              className="border border-[var(--kv-hairline)] bg-white px-3 py-2 text-xs focus:border-[var(--kv-cobalt)] focus:outline-none"
            />
          </div>

          <button
            type="button"
            disabled={
              checkingOut || cart.length === 0 || hasStockWarning || cashShort
            }
            onClick={() => void handleCheckout()}
            className="kv-btn-primary w-full !py-3.5 !text-sm"
          >
            {checkingOut ? "Processing..." : "Complete Sale"}
          </button>
        </aside>
      </div>

      <BarcodeCameraScanner
        open={cameraOpen}
        onOpenChange={setCameraOpen}
        lookup
        onDetected={(code, matchedProduct) => {
          if (matchedProduct) {
            setUnknownBarcode(null);
            addProductToCart(matchedProduct);
          } else {
            void handleBarcodeLookup(code);
          }
        }}
      />

      <ProductFormDialog
        open={addModalOpen}
        onOpenChange={(o) => {
          setAddModalOpen(o);
          if (!o) {
            setUnknownLookup(null);
            focusBarcode();
          }
        }}
        categories={categories}
        initialBarcode={unknownBarcode ?? ""}
        initialLookupResult={unknownLookup}
        role={user?.role === "manager" ? "manager" : "employee"}
        variant="drawer"
        showSaveAndAddToBill
        onSaveAndAddToBill={(saved) => {
          setUnknownBarcode(null);
          setUnknownLookup(null);
          if (saved.available_quantity > 0) {
            addProductToCart({
              id: saved.id,
              name: saved.name,
              barcode: saved.barcode,
              category_name: saved.category_name,
              unit: saved.unit,
              price: saved.price,
              available_quantity: saved.available_quantity,
              image_url: saved.image_url,
            });
          } else {
            toast.warning(`${saved.name} was saved with 0 stock, so it was not added to the bill.`);
            focusBarcode();
          }
        }}
        onSaved={() => {
          setUnknownBarcode(null);
          setUnknownLookup(null);
          focusBarcode();
        }}
      />

      <ReceiptModal
        invoice={invoice}
        open={invoiceOpen}
        onOpenChange={setInvoiceOpen}
        onNewSale={resetSale}
      />
    </div>
  );
}
