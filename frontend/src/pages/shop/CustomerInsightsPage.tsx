import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ShoppingBag, Sparkles } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { toast } from "sonner";

import { useCart } from "@/context/CartContext";
import {
  fetchMyCustomerAnalytics,
  formatINR,
  type CustomerAnalyticsResponse,
} from "@/lib/analyticsApi";
import { extractApiError } from "@/lib/api";
import { resolveMediaUrl } from "@/lib/managerApi";

const COBALT_PALETTE = ["#2f63ff", "#111111", "#6b6f78", "#8daeff", "#a5b4fc", "#d9dbe0"];

export function CustomerInsightsPage() {
  const { addItem } = useCart();
  const [data, setData] = useState<CustomerAnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetchMyCustomerAnalytics();
      setData(res);
    } catch (err) {
      toast.error(extractApiError(err, "Could not load your insights."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleBuyAgain = async (productId: number, name: string) => {
    try {
      await addItem(productId, 1);
      toast.success(`Added ${name} to cart.`);
    } catch (err) {
      toast.error(extractApiError(err, "Could not add item to cart."));
    }
  };

  return (
    <div className="space-y-8">
      <div className="border-b border-[var(--kv-hairline)] pb-6 flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-2">
          <p className="kv-mono inline-flex items-center gap-1.5 text-[11px] text-[var(--kv-cobalt)]">
            <Sparkles className="h-3.5 w-3.5" />
            Private Account Overview
          </p>
          <h1 className="kv-display text-4xl sm:text-5xl text-[var(--kv-ink)]">
            My Insights
          </h1>
          <p className="text-sm text-[var(--kv-muted-1)]">
            Your personal spending history, favorite categories, and quick reorders.
          </p>
        </div>
        <Link to="/shop/products" className="kv-btn-primary !px-5 !py-2.5 !text-[11px]">
          Continue Shopping
        </Link>
      </div>

      {loading ? (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div className="h-64 border border-[var(--kv-hairline)] bg-[var(--kv-wash)]/40 animate-pulse" />
          <div className="h-64 border border-[var(--kv-hairline)] bg-[var(--kv-wash)]/40 animate-pulse" />
        </div>
      ) : !data || data.total_orders === 0 ? (
        <div className="kv-hairline-card p-12 text-center space-y-4">
          <ShoppingBag className="mx-auto h-10 w-10 text-[var(--kv-muted-2)]" />
          <p className="text-base font-medium text-[var(--kv-ink)]">
            No orders yet — your insights will appear after your first purchase.
          </p>
          <Link to="/shop/products" className="kv-btn-primary inline-flex !px-6 !py-2.5">
            Browse Products
          </Link>
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4 border-y border-[var(--kv-hairline)] py-5">
            <div>
              <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">Total Orders</p>
              <p className="kv-display text-3xl text-[var(--kv-ink)] mt-1">{data.total_orders}</p>
            </div>
            <div>
              <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">Total Spent</p>
              <p className="kv-display text-3xl text-[var(--kv-cobalt)] mt-1 kv-money">
                {formatINR(data.total_spent)}
              </p>
            </div>
            {Object.entries(data.status_counts)
              .slice(0, 2)
              .map(([statusKey, cnt]) => (
                <div key={statusKey}>
                  <p className="kv-mono text-[10px] text-[var(--kv-muted-2)] uppercase">
                    {statusKey.replace(/_/g, " ")}
                  </p>
                  <p className="kv-display text-3xl text-[var(--kv-ink)] mt-1">{cnt}</p>
                </div>
              ))}
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            <div className="kv-hairline-card p-5 lg:col-span-7 space-y-3">
              <h2 className="kv-mono text-xs font-semibold text-[var(--kv-ink)]">
                Monthly Spending (Last 12 Months)
              </h2>
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.monthly_spending}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
                    <XAxis dataKey="label" tick={{ fontSize: 10 }} />
                    <YAxis tick={{ fontSize: 10 }} />
                    <Tooltip formatter={(val) => formatINR(Number(val))} />
                    <Bar dataKey="spending" name="Spending" fill="#2f63ff" radius={[2, 2, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="kv-hairline-card p-5 lg:col-span-5 space-y-3">
              <h2 className="kv-mono text-xs font-semibold text-[var(--kv-ink)]">
                Spending by Category
              </h2>
              {data.category_spending.length === 0 ? (
                <p className="py-16 text-center text-sm text-[var(--kv-muted-2)]">
                  No completed orders yet.
                </p>
              ) : (
                <div className="h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={data.category_spending}
                        dataKey="amount"
                        nameKey="category_name"
                        innerRadius={50}
                        outerRadius={82}
                        paddingAngle={2}
                      >
                        {data.category_spending.map((_, idx) => (
                          <Cell
                            key={idx}
                            fill={COBALT_PALETTE[idx % COBALT_PALETTE.length]}
                          />
                        ))}
                      </Pie>
                      <Tooltip formatter={(val) => formatINR(Number(val))} />
                      <Legend wrapperStyle={{ fontSize: 11 }} />
                    </PieChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>
          </div>

          {/* Order Status Counts */}
          <div className="flex flex-wrap gap-2">
            {Object.entries(data.status_counts).map(([st, cnt]) => (
              <span
                key={st}
                className="kv-mono border border-[var(--kv-hairline)] bg-white px-3 py-1.5 text-[11px]"
              >
                {st.replace(/_/g, " ").toUpperCase()}: <strong>{cnt}</strong>
              </span>
            ))}
          </div>

          {/* Most Bought Products */}
          <div className="space-y-4">
            <h2 className="kv-display text-2xl sm:text-3xl text-[var(--kv-ink)]">
              Most Bought Products
            </h2>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {data.most_bought.map((p) => (
                <div key={p.product_id} className="kv-hairline-card p-4 flex flex-col justify-between gap-3">
                  <div className="flex items-start gap-3">
                    {p.image_url ? (
                      <img
                        src={resolveMediaUrl(p.image_url) ?? ""}
                        alt={p.product_name}
                        className="h-14 w-14 object-cover border border-[var(--kv-hairline)] shrink-0"
                      />
                    ) : (
                      <div className="h-14 w-14 bg-[var(--kv-wash)] border border-[var(--kv-hairline)] shrink-0" />
                    )}
                    <div className="min-w-0">
                      <Link
                        to={`/shop/products/${p.product_id}`}
                        className="text-sm font-medium text-[var(--kv-ink)] hover:text-[var(--kv-cobalt)] line-clamp-2"
                      >
                        {p.product_name}
                      </Link>
                      <p className="kv-mono text-[10px] text-[var(--kv-muted-2)] mt-0.5">
                        {p.category_name} · Bought {p.times_bought}×
                      </p>
                      <p className="text-sm font-semibold kv-money mt-1">
                        {formatINR(p.price, 2)}
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={!p.in_stock}
                    onClick={() => void handleBuyAgain(p.product_id, p.product_name)}
                    className={
                      p.in_stock
                        ? "kv-btn-primary w-full !py-2 !text-[10px]"
                        : "kv-btn-secondary w-full !py-2 !text-[10px] opacity-50 cursor-not-allowed"
                    }
                  >
                    {p.in_stock ? "Buy Again" : "Out of Stock"}
                  </button>
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
