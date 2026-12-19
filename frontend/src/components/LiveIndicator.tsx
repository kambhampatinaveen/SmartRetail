interface LiveIndicatorProps {
  isLive: boolean;
}

export function LiveIndicator({ isLive }: LiveIndicatorProps) {
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full border border-border bg-background px-2.5 py-0.5 font-mono text-[10px] font-medium uppercase tracking-widest text-muted-foreground"
      title={isLive ? "Connected to live updates" : "Reconnecting (polling fallback active)"}
    >
      <span
        className={`h-2 w-2 rounded-full transition-colors ${
          isLive ? "bg-emerald-500 animate-pulse" : "bg-muted-foreground/40"
        }`}
      />
      LIVE
    </span>
  );
}
