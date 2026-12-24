import clsx from "clsx";
import { dateTime } from "../lib/format";
import type { Envelope } from "../types/api";

/** The newest file behind the screen. Python decides whether it is stale. */
export function StaleStamp({ envelope }: { envelope?: Envelope<unknown> }) {
  const when = dateTime(envelope?.as_of);
  if (!when) return null;
  const stale = envelope!.sources.find((s) => s.mtime === envelope!.as_of)?.stale;
  return (
    <span className={clsx("text-footnote", stale ? "text-warn-text" : "text-label-2")}>
      as of {when}
      {stale && " (stale)"}
    </span>
  );
}
