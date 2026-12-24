import { useEffect, useId, useRef, useState, type ReactNode } from "react";

/** Help tag: 500 ms delay on hover, at once on focus. */
export function Tooltip({ tip, children }: { tip: ReactNode; children: (id: string) => ReactNode }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const show = (delay: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setOpen(true), delay);
  };
  const hide = () => {
    window.clearTimeout(timer.current);
    setOpen(false);
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);
  return (
    <span className="relative inline-flex" onMouseEnter={() => show(500)} onMouseLeave={hide} onFocus={() => show(0)} onBlur={hide}>
      {children(id)}
      {tip && <span
        id={id}
        role="tooltip"
        className={
          open
            ? "text-footnote bg-elevated border-separator shadow-float absolute bottom-full left-1/2 z-30 mb-1 w-max max-w-64 -translate-x-1/2 rounded-control border px-2 py-1"
            : "sr-only"
        }
      >
        {tip}
      </span>}
    </span>
  );
}
