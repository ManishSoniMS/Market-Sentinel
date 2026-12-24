import type { ReactNode } from "react";
import { cash, inr, number, pct, price } from "../lib/format";
import type { Idea, NearMiss } from "../types/api";
import { or } from "../ui/Dash";
import { StatusPill } from "../ui/StatusPill";

export const currencyOf = (i: { currency?: string | null }) => i.currency ?? "INR";

export function entryBand(i: Idea): string | null {
  const [lo, hi] = i.entry_zone ?? [];
  const a = price(lo, currencyOf(i));
  const b = price(hi, currencyOf(i));
  if (!a) return null;
  return !b || a === b ? a : `${a} to ${b}`;
}

export function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="m-0 grid grid-cols-[repeat(auto-fill,minmax(7.5rem,1fr))] gap-x-4 gap-y-2">
      {rows.map(([label, value]) => (
        <div key={label}>
          <dt className="text-caption text-label-2">{label}</dt>
          <dd className="text-callout tnum m-0">{or(value)}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Published ideas passed every gate; a near miss names the one it failed. */
export function GatePill({ idea }: { idea: Idea | NearMiss }) {
  const rule = (idea as NearMiss).failed_rule;
  return rule ? <StatusPill status="blocked">failed: {rule}</StatusPill> : <StatusPill status="ok">passed the gates</StatusPill>;
}

export function levelsFacts(i: Idea): [string, ReactNode][] {
  const c = currencyOf(i);
  return [
    ["Setup", i.setup],
    ["Entry band", entryBand(i)],
    ["Stop", price(i.stop_loss, c)],
    ["Target", price(i.target_1, c)],
    ["Net R:R", number(i.net_risk_reward)],
    ["Net edge", pct(i.net_target_pct)],
    ["Holding days", number(i.hold_days, 0)],
  ];
}

/** One idea as a card. The button opens it in the inspector. */
export function IdeaRow({ idea, onOpen, children }: { idea: Idea | NearMiss; onOpen: () => void; children?: ReactNode }) {
  return (
    <article className="bg-content rounded-panel flex flex-col gap-2 p-4">
      <header className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={onOpen} className="text-headline text-accent-text font-mono">{idea.ticker}</button>
        <span className="text-callout text-label-2">{idea.name}</span>
        <span className="flex-1" />
        <GatePill idea={idea} />
      </header>
      <Facts rows={levelsFacts(idea)} />
      {idea.thesis && <p className="prose-width">{idea.thesis}</p>}
      {children}
    </article>
  );
}

export const money = (v: unknown) => inr(v as number);
export const signedMoney = (v: unknown, c = "INR") => cash(v as number, c, undefined, true);
