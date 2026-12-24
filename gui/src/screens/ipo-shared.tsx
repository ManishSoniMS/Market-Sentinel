import { price } from "../lib/format";
import type { IpoView } from "../types/screens";
import { StatusPill } from "../ui/StatusPill";

export const band = (i: IpoView) => (i.band_low == null ? null : `${price(i.band_low)} to ${price(i.band_high)}`);

export function DocPill({ ipo }: { ipo: IpoView }) {
  return ipo.doc.read
    ? <StatusPill status="ok">{ipo.doc.type} read</StatusPill>
    : <StatusPill status="blocked">{ipo.doc.reason ?? "document not read"}</StatusPill>;
}

export function VerdictPill({ ipo }: { ipo: IpoView }) {
  return (
    <span className="flex flex-col items-start gap-0.5">
      <StatusPill status={ipo.verdict === "APPLY" ? "ok" : ipo.verdict === "AVOID" ? "failed" : "capped"}>{ipo.verdict ?? "no verdict"}</StatusPill>
      {ipo.analyst_verdict && <span className="text-footnote text-label-2">Analyst said {ipo.analyst_verdict}</span>}
    </span>
  );
}
