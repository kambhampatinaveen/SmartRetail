import { useEffect, useRef, useState } from "react";

interface CountUpNumberProps {
  value: number;
  decimals?: number;
  prefix?: string;
  durationMs?: number;
  className?: string;
}

export function CountUpNumber({
  value,
  decimals = 0,
  prefix = "",
  durationMs = 1600,
  className = "",
}: CountUpNumberProps) {
  const [display, setDisplay] = useState<number>(value);
  const prevRef = useRef<number>(value);

  useEffect(() => {
    const prefersReduced =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    const from = prevRef.current;
    const to = value;
    prevRef.current = value;

    if (prefersReduced || from === to) {
      setDisplay(to);
      return;
    }

    let rafId = 0;
    const startTime = performance.now();

    const tick = (now: number) => {
      const elapsed = now - startTime;
      const t = Math.min(1, elapsed / durationMs);
      // ease-out-cubic
      const eased = 1 - Math.pow(1 - t, 3);
      setDisplay(from + (to - from) * eased);
      if (t < 1) {
        rafId = window.requestAnimationFrame(tick);
      } else {
        setDisplay(to);
      }
    };

    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [value, durationMs]);

  const formatted = display.toLocaleString("en-IN", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });

  return (
    <span className={`kv-money ${className}`}>
      {prefix}
      {formatted}
    </span>
  );
}
