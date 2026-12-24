import clsx from "clsx";
import type { ReactNode } from "react";

export const control = "bg-content border-separator rounded-control text-body h-7 w-full border px-2";

/** Label above, helper below, error below that. */
export function Field({ id, label, helper, error, children }: { id: string; label: string; helper?: ReactNode; error?: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-2">
      <label htmlFor={id} className="text-callout font-medium">{label}</label>
      {children}
      {helper && <p id={`${id}-help`} className="text-footnote text-label-2">{helper}</p>}
      {error && <p id={`${id}-error`} className={clsx("text-footnote text-loss-text")}>{error}</p>}
    </div>
  );
}
