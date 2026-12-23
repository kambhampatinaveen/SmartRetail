import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { CHART_COLORS, ChartCard } from "@/components/shared/ChartCard";
import {
  formatINR,
  type ProductAnalyticsItem,
  type SalesTrendResponse,
} from "@/lib/analyticsApi";

export function DashboardCharts({
  chartRange,
  loading,
  trend,
  topProds,
}: {
  chartRange: "7d" | "30d";
  loading: boolean;
  trend: SalesTrendResponse | undefined;
  topProds: ProductAnalyticsItem[];
}) {
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      <ChartCard
        className="lg:col-span-7"
        title={`Sales Trend (${chartRange === "7d" ? "Last 7 Days" : "Last 30 Days"})`}
        loading={loading}
        empty={!trend || trend.points.every((p) => p.total === 0)}
        csvFilename={`sales-trend-${chartRange}`}
        csvRows={trend?.points as unknown as Array<Record<string, unknown>>}
        pngFilename={`sales-trend-${chartRange}`}
      >
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={trend?.points ?? []}>
              <CartesianGrid strokeDasharray="3 3" stroke="#d9dbe0" />
              <XAxis dataKey="label" tick={{ fontSize: 11 }} />
              <YAxis
                tick={{ fontSize: 11 }}
                tickFormatter={(v) =>
                  `₹${v >= 1000 ? `${Math.round(v / 1000)}k` : v}`
                }
              />
              <Tooltip formatter={(val) => formatINR(Number(val))} />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              <Area
                type="monotone"
                dataKey="store"
                name="Store (POS)"
                stackId="1"
                stroke={CHART_COLORS.accent}
                fill={CHART_COLORS.accent}
                fillOpacity={0.22}
              />
              <Area
                type="monotone"
                dataKey="online"
                name="Online"
                stackId="1"
                stroke={CHART_COLORS.slate}
                fill={CHART_COLORS.slate}
                fillOpacity={0.18}
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      </ChartCard>

      <ChartCard
        className="lg:col-span-5"
        title="Top 5 Selling Products"
        loading={loading}
        empty={topProds.length === 0}
        csvFilename={`top-products-${chartRange}`}
        csvRows={topProds as unknown as Array<Record<string, unknown>>}
        pngFilename={`top-products-${chartRange}`}
      >
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={topProds} layout="vertical" margin={{ left: 12 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#d9dbe0" />
              <XAxis
                type="number"
                tick={{ fontSize: 11 }}
                tickFormatter={(v) =>
                  `₹${v >= 1000 ? `${Math.round(v / 1000)}k` : v}`
                }
              />
              <YAxis
                type="category"
                dataKey="product_name"
                width={110}
                tick={{ fontSize: 11 }}
              />
              <Tooltip formatter={(val) => formatINR(Number(val))} />
              <Bar
                dataKey="revenue"
                name="Revenue"
                fill={CHART_COLORS.accent}
                radius={[0, 4, 4, 0]}
              />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </ChartCard>
    </div>
  );
}

export default DashboardCharts;
