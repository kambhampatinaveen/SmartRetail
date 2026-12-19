import { Printer } from "lucide-react";

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { formatINR } from "@/lib/posApi";
import type { Invoice } from "@/types/pos";

interface ReceiptModalProps {
  invoice: Invoice | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onNewSale?: () => void;
}

export function ReceiptModal({
  invoice,
  open,
  onOpenChange,
  onNewSale,
}: ReceiptModalProps) {
  if (!invoice) return null;

  const handlePrint = () => {
    window.print();
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="kv-surface border-[var(--kv-hairline)] sm:max-w-md">
        <DialogHeader className="no-print">
          <DialogTitle className="kv-display text-2xl text-[var(--kv-ink)]">
            Invoice Ready
          </DialogTitle>
          <DialogDescription className="kv-mono text-[11px] text-[var(--kv-muted-2)]">
            {invoice.invoice_number}
          </DialogDescription>
        </DialogHeader>

        {/* Printable 80mm receipt container */}
        <div
          id="printable-receipt"
          className="border border-[var(--kv-hairline)] bg-white p-5 text-[12px] text-[#111111]"
        >
          <div className="text-center pb-3 border-b border-dashed border-[#d9dbe0]">
            <h2 className="kv-display text-2xl tracking-wide">{invoice.store_name}</h2>
            <p className="kv-mono text-[10px] text-[#5d6270] mt-1">
              TAX INVOICE &middot; RETAIL POS
            </p>
          </div>

          <div className="py-3 space-y-1 border-b border-dashed border-[#d9dbe0] text-[11px]">
            <div className="flex justify-between gap-2">
              <span className="text-[#5d6270]">Invoice</span>
              <span className="font-mono font-semibold">{invoice.invoice_number}</span>
            </div>
            <div className="flex justify-between gap-2">
              <span className="text-[#5d6270]">Date</span>
              <span>{new Date(invoice.sold_at).toLocaleString("en-IN")}</span>
            </div>
            <div className="flex justify-between gap-2">
              <span className="text-[#5d6270]">Cashier</span>
              <span>{invoice.cashier_name}</span>
            </div>
            {invoice.customer_name && (
              <div className="flex justify-between gap-2">
                <span className="text-[#5d6270]">Customer</span>
                <span>
                  {invoice.customer_name}
                  {invoice.customer_phone ? ` (${invoice.customer_phone})` : ""}
                </span>
              </div>
            )}
            <div className="flex justify-between gap-2">
              <span className="text-[#5d6270]">Status</span>
              <span className="uppercase font-mono text-[10px]">{invoice.status}</span>
            </div>
          </div>

          <table className="w-full my-3 text-[11px]">
            <thead>
              <tr className="border-b border-[#d9dbe0] text-left text-[#5d6270]">
                <th className="py-1.5 font-medium">Item</th>
                <th className="py-1.5 text-center font-medium">Qty</th>
                <th className="py-1.5 text-right font-medium">Price</th>
                <th className="py-1.5 text-right font-medium">Total</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#eef2ff]">
              {invoice.items.map((item) => (
                <tr key={item.sale_item_id}>
                  <td className="py-1.5 pr-2">
                    <p className="font-medium">{item.product_name}</p>
                    {item.returned_quantity > 0 && (
                      <p className="text-[10px] text-[#5d6270]">
                        Returned: {item.returned_quantity}
                      </p>
                    )}
                  </td>
                  <td className="py-1.5 text-center kv-money">{item.quantity}</td>
                  <td className="py-1.5 text-right kv-money">
                    {formatINR(item.unit_price)}
                  </td>
                  <td className="py-1.5 text-right font-medium kv-money">
                    {formatINR(item.line_total)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <div className="pt-3 border-t border-dashed border-[#d9dbe0] space-y-1 text-[11px]">
            <div className="flex justify-between">
              <span className="text-[#5d6270]">Subtotal</span>
              <span className="kv-money">{formatINR(invoice.subtotal)}</span>
            </div>
            <div className="flex justify-between items-baseline pt-2 border-t border-[#111111]">
              <span className="kv-mono text-[11px] font-semibold">Total</span>
              <span className="kv-display text-2xl kv-money">
                {formatINR(invoice.total_amount)}
              </span>
            </div>
            <div className="flex justify-between pt-1">
              <span className="text-[#5d6270]">Payment Method</span>
              <span className="uppercase font-mono">
                {invoice.payment_method ?? "—"}
              </span>
            </div>
            {invoice.amount_received !== null && (
              <div className="flex justify-between">
                <span className="text-[#5d6270]">Amount Received</span>
                <span className="kv-money">{formatINR(invoice.amount_received)}</span>
              </div>
            )}
            {invoice.change_returned !== null &&
              Number(invoice.change_returned) > 0 && (
                <div className="flex justify-between font-semibold">
                  <span>Change Returned</span>
                  <span className="kv-money">{formatINR(invoice.change_returned)}</span>
                </div>
              )}
            {Number(invoice.total_refunded) > 0 && (
              <div className="flex justify-between text-[#2f63ff] font-semibold pt-1">
                <span>Total Refunded</span>
                <span className="kv-money">{formatINR(invoice.total_refunded)}</span>
              </div>
            )}
          </div>

          <p className="mt-4 pt-3 border-t border-dashed border-[#d9dbe0] text-center text-[11px] text-[#5d6270]">
            Thank you for shopping with {invoice.store_name}.
          </p>
        </div>

        <div className="no-print flex flex-col gap-2 sm:flex-row sm:justify-end">
          <button
            type="button"
            className="kv-btn-secondary"
            onClick={handlePrint}
          >
            <Printer className="h-3.5 w-3.5" />
            Print Receipt
          </button>
          {onNewSale ? (
            <button
              type="button"
              className="kv-btn-primary"
              onClick={() => {
                onOpenChange(false);
                onNewSale();
              }}
            >
              New Sale
            </button>
          ) : (
            <button
              type="button"
              className="kv-btn-primary"
              onClick={() => onOpenChange(false)}
            >
              Done
            </button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
