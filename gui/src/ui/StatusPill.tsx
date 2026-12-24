import clsx from "clsx";
import type { ReactNode } from "react";
import { Pulse } from "./Live";

export type Status = "ok" | "stale" | "missing" | "blocked" | "running" | "failed" | "capped" | "shadow";

const DOT: Record<Status, string> = {
  ok: "bg-gain", stale: "bg-warn", missing: "bg-label-3", blocked: "bg-loss",
  running: "bg-accent", failed: "bg-loss", capped: "bg-warn", shadow: "bg-label-2",
};

/** Dot plus word: colour is never the only signal. */
export function StatusPill({ status, children }: { status: Status; children?: ReactNode }) {
  return (
    <span className="bg-fill text-caption inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 whitespace-nowrap">
      {status === "running" ? <Pulse /> : <span className={clsx("size-1.5 rounded-full", DOT[status])} />}
      {children ?? status}
    </span>
  );
}
