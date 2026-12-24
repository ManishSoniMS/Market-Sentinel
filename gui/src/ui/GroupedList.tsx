import type { ReactNode } from "react";
import { or } from "./Dash";

/** HIG inset grouped list: label on the left, value on the right. */
export function GroupedList({ title, rows, children }: { title?: string; rows?: [string, ReactNode, string?][]; children?: ReactNode }) {
  return (
    <section className="flex flex-col gap-1">
      {title && <h3 className="text-caption text-label-2 px-3">{title}</h3>}
      <div className="bg-content rounded-panel divide-separator divide-y overflow-hidden">
        {rows?.map(([label, value, reason]) => (
          <div key={label} className="flex items-baseline justify-between gap-3 px-3 py-1.5">
            <span className="text-callout text-label-2">{label}</span>
            <span className="text-callout tnum min-w-0 text-right break-words">{or(value, reason)}</span>
          </div>
        ))}
        {children && <div className="px-3 py-2">{children}</div>}
      </div>
    </section>
  );
}
