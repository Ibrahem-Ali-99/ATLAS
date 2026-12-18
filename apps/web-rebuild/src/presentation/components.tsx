import { useEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { ChevronRight, X, type LucideIcon } from "lucide-react";

export function ModuleHeading({
  kicker,
  title,
  description,
  children,
}: {
  kicker?: ReactNode;
  title: string;
  description?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className="module-heading module-recovery-heading">
      <div>
        {kicker ? <div className="kicker">{kicker}</div> : null}
        <h1>{title}</h1>
        {description ? <p>{description}</p> : null}
      </div>
      {children ? <div className="page-actions">{children}</div> : null}
    </header>
  );
}

export function ModuleMetrics({ children, secondary, className = "" }: { children: ReactNode; secondary?: boolean; className?: string }) {
  return (
    <section className={`mod-metrics${secondary ? " mod-metrics-secondary" : ""} ${className}`.trim()} aria-label="Summary metrics">
      {children}
    </section>
  );
}

export function ModuleMetric({
  label,
  value,
  detail,
  icon: Icon,
  onClick,
}: {
  label: string;
  value: string | number;
  detail?: string;
  icon?: LucideIcon;
  onClick?: () => void;
}) {
  const body = (
    <>
      {Icon ? (
        <span className="mod-metric-icon" aria-hidden="true">
          <Icon size={17} />
        </span>
      ) : null}
      <span>
        <span className="mod-metric-label">{label}</span>
        <strong>{typeof value === "number" ? value.toLocaleString("en-US") : value}</strong>
        {detail ? <small>{detail}</small> : null}
      </span>
      {onClick ? <ChevronRight className="mod-metric-arrow" size={16} aria-hidden="true" /> : null}
    </>
  );
  if (onClick) {
    return (
      <button type="button" className="mod-metric" onClick={onClick}>
        {body}
      </button>
    );
  }
  return <article className="mod-metric mod-metric-static">{body}</article>;
}

export type Tone = "neutral" | "blue" | "green" | "amber" | "red" | "purple";

export function Button({
  children,
  variant = "secondary",
  size = "md",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md" | "icon";
}) {
  return (
    <button className={`button button-${variant} button-${size} ${className}`} {...props}>
      {children}
    </button>
  );
}

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: Tone }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function Avatar({
  initials,
  tone = "neutral",
  size = "md",
}: {
  initials: string;
  tone?: Tone;
  size?: "sm" | "md";
}) {
  return <span className={`avatar avatar-${tone} avatar-${size}`}>{initials}</span>;
}

export function MetricCard({
  label,
  value,
  meta,
  icon: Icon,
  onClick,
}: {
  label: string;
  value: string;
  meta: string;
  icon: LucideIcon;
  onClick: () => void;
}) {
  return (
    <button className="metric-card group" onClick={onClick}>
      <span className="metric-icon">
        <Icon size={16} />
      </span>
      <span className="metric-copy">
        <span className="metric-label">{label}</span>
        <strong>{value}</strong>
        <span className="metric-meta">{meta}</span>
      </span>
      <ChevronRight className="metric-arrow" size={16} />
    </button>
  );
}

export function Modal({
  open,
  title,
  description,
  onClose,
  children,
}: {
  open: boolean;
  title: string;
  description?: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const dialogRef = useRef<HTMLElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  // Read while rendering: an autoFocus field inside the dialog takes focus before any effect runs.
  const [opening, setOpening] = useState<{ open: boolean; from: HTMLElement | null }>({ open: false, from: null });
  if (opening.open !== open) {
    setOpening({ open, from: open && typeof document !== "undefined" ? (document.activeElement as HTMLElement | null) : null });
  }
  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onCloseRef.current();
      if (event.key !== "Tab" || !dialogRef.current) return;
      const focusable = [...dialogRef.current.querySelectorAll<HTMLElement>("button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], [tabindex]:not([tabindex='-1'])")];
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    window.setTimeout(() => dialogRef.current?.querySelector<HTMLElement>("[autofocus], input, select, button")?.focus(), 0);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      opening.from?.focus();
    };
  }, [open, opening.from]);
  if (!open) return null;
  return (
    <div className="overlay" role="presentation" onMouseDown={onClose}>
      <section
        ref={dialogRef}
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="dialog-title"
        aria-describedby={description ? "dialog-description" : undefined}
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="dialog-header">
          <div>
            <h2 id="dialog-title">{title}</h2>
            {description && <p id="dialog-description">{description}</p>}
          </div>
          <Button size="icon" variant="ghost" aria-label="Close dialog" onClick={onClose}>
            <X size={17} />
          </Button>
        </div>
        {children}
      </section>
    </div>
  );
}
