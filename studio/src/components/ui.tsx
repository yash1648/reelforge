import type { ButtonHTMLAttributes, ReactNode } from "react";

export function fmtTime(sec: number): string {
  const s = Math.max(0, sec || 0);
  const m = Math.floor(s / 60);
  const r = s - m * 60;
  return `${String(m).padStart(2, "0")}:${r.toFixed(1).padStart(4, "0")}`;
}

export function fmtBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
}

export function classificationTone(cls?: string): "ok" | "warn" | "err" | "muted" {
  if (cls === "verified") return "ok";
  if (cls === "verified_with_warnings") return "warn";
  if (cls === "human_review_required" || cls === "repair_failed" || cls === "rejected")
    return "err";
  return "muted";
}

export function Badge({
  tone = "muted",
  children,
}: {
  tone?: "ok" | "warn" | "err" | "accent" | "muted";
  children: ReactNode;
}) {
  const cls: Record<string, string> = {
    ok: "bg-emerald-500/15 text-emerald-400 border-emerald-500/30",
    warn: "bg-amber-500/15 text-amber-400 border-amber-500/30",
    err: "bg-red-500/15 text-red-400 border-red-500/30",
    accent: "bg-[var(--rf-accent-soft)] text-[var(--rf-accent-hover)] border-[var(--rf-accent)]/30",
    muted: "bg-[var(--rf-elevated)] text-[var(--rf-muted)] border-[var(--rf-border)]",
  };
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium ${cls[tone]}`}
    >
      {children}
    </span>
  );
}

export function Button({
  variant = "secondary",
  size = "md",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger" | "ghost";
  size?: "sm" | "md";
}) {
  const base =
    "inline-flex items-center justify-center gap-2 rounded-lg font-medium transition-colors disabled:opacity-45 disabled:pointer-events-none cursor-pointer";
  const sizes = size === "sm" ? "h-8 px-3 text-xs" : "h-9 px-4 text-sm";
  const variants: Record<string, string> = {
    primary: "bg-[var(--rf-accent)] text-white hover:bg-[var(--rf-accent-hover)]",
    secondary:
      "bg-[var(--rf-elevated)] text-[var(--rf-text)] border border-[var(--rf-border)] hover:bg-[var(--rf-hover)]",
    danger: "bg-red-500/15 text-red-400 border border-red-500/30 hover:bg-red-500/25",
    ghost: "text-[var(--rf-muted)] hover:bg-[var(--rf-hover)] hover:text-[var(--rf-text)]",
  };
  return <button className={`${base} ${sizes} ${variants[variant]} ${className}`} {...props} />;
}

export function Panel({
  title,
  actions,
  children,
  className = "",
}: {
  title?: string;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={`rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface)] ${className}`}
    >
      {(title || actions) && (
        <header className="flex items-center justify-between border-b border-[var(--rf-border)] px-4 py-3">
          {title && <h2 className="text-sm font-semibold tracking-tight">{title}</h2>}
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}
