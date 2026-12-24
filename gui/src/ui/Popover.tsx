import { useState, type ReactNode } from "react";
import { useEscape } from "../lib/layers";

export function Popover({ label, button, children }: { label: string; button: ReactNode; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  useEscape(open, () => setOpen(false));
  return (
    <span className="relative inline-block" onBlur={(e) => !e.currentTarget.contains(e.relatedTarget) && setOpen(false)}>
      <button type="button" aria-label={label} aria-expanded={open} onClick={() => setOpen(!open)} className="rounded-control hover:bg-fill px-1.5 py-0.5">
        {button}
      </button>
      {open && (
        <div role="dialog" aria-label={label} tabIndex={-1} className="bg-elevated border-separator shadow-float rounded-sheet absolute right-0 z-30 mt-1 w-72 border p-3">
          {children}
        </div>
      )}
    </span>
  );
}
