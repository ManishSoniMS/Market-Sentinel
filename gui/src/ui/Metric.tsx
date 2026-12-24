import { ArrowDown, ArrowUp } from "@phosphor-icons/react";
import clsx from "clsx";
import type { ReactNode } from "react";
import { tone } from "../lib/format";
import { or } from "./Dash";

export function Delta({ value, text }: { value: number | null | undefined; text: string | null }) {
  const t = tone(value);
  if (text === null) return <>{or(null)}</>;
  return (
    <span className={clsx("tnum inline-flex items-center gap-0.5", t === "gain" && "text-gain-text", t === "loss" && "text-loss-text", t === "flat" && "text-label-2")}>
      {t === "gain" && <ArrowUp size={12} aria-hidden />}
      {t === "loss" && <ArrowDown size={12} aria-hidden />}
      {text}
    </span>
  );
}

export function Metric({ label, value, delta, footnote, reason }: { label: string; value: ReactNode; delta?: ReactNode; footnote?: ReactNode; reason?: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <span className="text-caption text-label-2">{label}</span>
      <span className="text-metric">{or(value, reason)}</span>
      {delta && <span className="text-callout">{delta}</span>}
      {footnote && <span className="text-footnote text-label-2">{footnote}</span>}
    </div>
  );
}
