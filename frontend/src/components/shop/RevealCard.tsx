import { useEffect, useRef, useState, type ReactNode } from "react";

interface RevealCardProps {
  children: ReactNode;
  className?: string;
  delayMs?: number;
}

/** Fades content up 12px once when scrolled into view; disabled under prefers-reduced-motion. */
export function RevealCard({
  children,
  className = "",
  delayMs = 0,
}: RevealCardProps) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [visible, setVisible] = useState<boolean>(() => {
    if (typeof window === "undefined") return true;
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  });

  useEffect(() => {
    if (visible) return;
    const node = ref.current;
    if (!node || typeof IntersectionObserver === "undefined") {
      setVisible(true);
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { threshold: 0.08 }
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [visible]);

  return (
    <div
      ref={ref}
      style={{ animationDelay: `${delayMs}ms` }}
      className={`${visible ? "kv-fade-up" : "opacity-0"} ${className}`}
    >
      {children}
    </div>
  );
}
