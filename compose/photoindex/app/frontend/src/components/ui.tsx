import { fmt, useCountUp } from "@/lib/hooks";

export function Count({ value, digits = 0, className }: { value: number | undefined; digits?: number; className?: string }) {
  const shown = useCountUp(value);
  return <span className={`n ${className ?? ""}`}>{value === undefined ? "–" : fmt(shown, digits)}</span>;
}

export function Skeleton({ height }: { height: number }) {
  return <div className="skeleton" style={{ height }} aria-hidden />;
}

export function Problem({ text }: { text: string }) {
  return <div className="empty problem" role="alert">{text}</div>;
}
