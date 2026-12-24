import type { ReactNode } from "react";

export const NO_VALUE = "\u2013";

/** A missing value: an en dash with the reason, never 0 or NaN. */
export function Dash({ reason }: { reason?: string }) {
  const why = reason || "not available";
  return (
    <span className="text-label-3" title={why} aria-label={`no value: ${why}`}>
      {NO_VALUE}
    </span>
  );
}
export const or = (value: ReactNode, reason?: string) =>
  value === null || value === undefined || value === "" ? <Dash reason={reason} /> : value;
