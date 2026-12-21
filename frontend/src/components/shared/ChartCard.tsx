import { useRef, type ReactNode } from "react";
import { Download, ImageDown } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { exportChartContainerToPng, exportRowsToCsv } from "@/lib/analyticsApi";

interface ChartCardProps {
  title: string;
  description?: string;
  loading?: boolean;
  empty?: boolean;
  emptyText?: string;
  csvFilename?: string;
  csvRows?: Array<Record<string, unknown>>;
  pngFilename?: string;
  className?: string;
  children: ReactNode;
}

export function ChartCard({
  title,
  description,
  loading = false,
  empty = false,
  emptyText = "No sales in this period yet",
  csvFilename,
  csvRows,
  pngFilename,
  className,
  children,
}: ChartCardProps) {
  const bodyRef = useRef<HTMLDivElement | null>(null);

  return (
    <Card className={className}>
      <CardHeader className="flex flex-row items-start justify-between gap-2 pb-2">
        <div className="min-w-0">
          <CardTitle className="text-sm font-semibold">{title}</CardTitle>
          {description && (
            <CardDescription className="text-xs">{description}</CardDescription>
          )}
        </div>
        <div className="flex items-center gap-1 shrink-0">
          {csvRows && csvRows.length > 0 && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-7 px-2 text-[11px] text-muted-foreground"
              onClick={() => exportRowsToCsv(csvFilename || title.toLowerCase().replace(/\s+/g, "-"), csvRows)}
              title="Export CSV"
            >
              <Download className="h-3 w-3" />
              CSV
            </Button>
          )}
          {pngFilename && !empty && !loading && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-7 px-2 text-[11px] text-muted-foreground"
              onClick={() => exportChartContainerToPng(bodyRef.current, pngFilename)}
              title="Export PNG"
            >
              <ImageDown className="h-3 w-3" />
              PNG
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent>
        <div ref={bodyRef} className="w-full">
          {loading ? (
            <div className="h-56 w-full animate-pulse rounded-lg bg-muted/40" />
          ) : empty ? (
            <div className="flex h-56 items-center justify-center rounded-lg border border-dashed text-sm text-muted-foreground">
              {emptyText}
            </div>
          ) : (
            children
          )}
        </div>
      </CardContent>
    </Card>
  );
}

/** Restrained chart palette with one primary accent colour (cobalt/slate). */
export const CHART_COLORS = {
  accent: "#2f63ff",
  accentSoft: "#8daeff",
  slate: "#334155",
  slateLight: "#94a3b8",
  muted: "#cbd5e1",
  warning: "#d97706",
  danger: "#dc2626",
  success: "#16a34a",
  palette: ["#2f63ff", "#334155", "#64748b", "#8daeff", "#94a3b8", "#cbd5e1"],
};
