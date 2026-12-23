import { Link } from "react-router-dom";
import { CalendarDays, Sparkles } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { FestivalStockAlertResult } from "@/lib/festivalAlertsApi";

export function FestivalStockAlertBanner({
  alerts,
}: {
  alerts: FestivalStockAlertResult[];
}) {
  if (alerts.length === 0) return null;

  return (
    <div className="space-y-4">
      {alerts.map((alert) => (
        <section
          key={alert.festival_id}
          className="border border-[var(--kv-cobalt)] bg-[var(--kv-wash)]/45 p-4 sm:p-5 space-y-4"
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="space-y-1.5 min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1.5 kv-mono text-[10px] font-semibold text-[var(--kv-cobalt)]">
                  <Sparkles className="h-3.5 w-3.5" />
                  Festival Stock Alert
                </span>
                <Badge variant="default">
                  {alert.days_until === 0
                    ? "Today"
                    : `${alert.days_until} day${alert.days_until === 1 ? "" : "s"} left`}
                </Badge>
                {!alert.has_past_data && (
                  <Badge variant="warning">Not enough past data</Badge>
                )}
              </div>
              <p className="text-sm font-medium text-[var(--kv-ink)] leading-relaxed">
                {alert.alert_message}
              </p>
              {alert.window_start && alert.window_end && (
                <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                  Compared against {alert.window_start} to {alert.window_end}
                </p>
              )}
            </div>

            <Button asChild variant="outline" size="sm">
              <Link to="/manager/festivals">
                <CalendarDays className="h-3.5 w-3.5" />
                Festival Calendar
              </Link>
            </Button>
          </div>

          {!alert.has_past_data ? (
            <div className="border border-dashed border-[var(--kv-hairline)] bg-white p-4 text-sm text-[var(--kv-muted-1)]">
              Not enough past data for {alert.festival_name}. Add last year&apos;s
              festival date in the Festival Calendar or record festival sales to see
              demand recommendations.
            </div>
          ) : (
            <div className="kv-table-wrap border border-[var(--kv-hairline)] bg-white">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-[var(--kv-hairline)] bg-[var(--kv-wash)]/40 text-left kv-mono text-[10px] text-[var(--kv-muted-2)]">
                    <th className="px-4 py-2.5">Product</th>
                    <th className="px-4 py-2.5 text-right">Units Sold Last Year</th>
                    <th className="px-4 py-2.5 text-right">Expected Demand</th>
                    <th className="px-4 py-2.5 text-right">Current Stock</th>
                    <th className="px-4 py-2.5 text-right">Units to Restock</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--kv-hairline)]">
                  {alert.products.map((row) => (
                    <tr key={row.product_id} className="hover:bg-[var(--kv-wash)]/25">
                      <td className="px-4 py-2.5">
                        <p className="font-medium text-[var(--kv-ink)]">
                          {row.product_name}
                        </p>
                        <p className="text-xs text-[var(--kv-muted-2)]">
                          {row.category_name}
                        </p>
                      </td>
                      <td className="px-4 py-2.5 text-right kv-money">
                        {row.units_sold_last_year}
                      </td>
                      <td className="px-4 py-2.5 text-right kv-money">
                        {row.expected_demand}
                      </td>
                      <td className="px-4 py-2.5 text-right kv-money">
                        {row.current_stock}
                      </td>
                      <td className="px-4 py-2.5 text-right font-semibold kv-money text-[var(--kv-cobalt)]">
                        {row.units_to_restock}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ))}
    </div>
  );
}
