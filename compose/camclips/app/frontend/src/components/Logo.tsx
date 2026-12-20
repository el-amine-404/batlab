import { useId } from "react";

import { cn } from "@/lib/utils";

/** A camera with a play mark, sky to teal; the favicon is the same drawing. */
export function Logo({ className }: { className?: string }) {
  const id = useId();
  return (
    <svg viewBox="0 0 64 64" className={cn("shrink-0", className)} aria-hidden>
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#38bdf8" />
          <stop offset="1" stopColor="#2dd4bf" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="16" fill={`url(#${id})`} />
      <rect x="10" y="20" width="32" height="24" rx="6" fill="#06222a" />
      <path d="M44 28l10-6v20l-10-6z" fill="#06222a" />
      <path d="M22 26.5v11l9-5.5z" fill="#5eead4" />
    </svg>
  );
}
