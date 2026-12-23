import * as React from "react";

import { cn } from "@/lib/utils";

const Input = React.forwardRef<HTMLInputElement, React.ComponentProps<"input">>(
  ({ className, type, ...props }, ref) => {
    return (
      <input
        type={type}
        className={cn(
          "flex h-9 w-full border border-[var(--kv-hairline)] bg-white px-3 py-1 text-sm text-[var(--kv-ink)] transition-colors file:border-0 file:bg-transparent file:text-sm file:font-medium placeholder:text-[var(--kv-muted-2)] focus-visible:outline-none focus-visible:border-[var(--kv-cobalt)] focus-visible:ring-2 focus-visible:ring-[var(--kv-cobalt)]/15 disabled:cursor-not-allowed disabled:opacity-50",
          className
        )}
        ref={ref}
        {...props}
      />
    );
  }
);
Input.displayName = "Input";

export { Input };
