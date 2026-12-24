import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { post } from "../../lib/api";
import { day, inr, number, pct, price } from "../../lib/format";
import { useApi, useIpo } from "../../lib/queries";
import { useApp } from "../../shell/context";
import { Load, Sources } from "../../shell/Screen";
import type { Fact, IpoView } from "../../types/screens";
import { Button } from "../../ui/Button";
import { EmptyState } from "../../ui/EmptyState";
import { GroupedList } from "../../ui/GroupedList";
import { StatusPill } from "../../ui/StatusPill";
import { band, DocPill, VerdictPill } from "../ipo-shared";

export function FactList({ title, facts }: { title: string; facts: Fact[] }) {
  return (
    <GroupedList title={title}>
      <ul className="m-0 flex list-none flex-col gap-2 p-0">
        {facts.map((f) => (
          <li key={f.label} className="text-callout">
            <span className="flex items-baseline justify-between gap-2">
              <span className="text-label-2">{f.label}</span>
              <span className="tnum min-w-0 text-right break-words">{f.value}</span>
            </span>
            <StatusPill status={f.verified ? "ok" : "capped"}>
              {f.verified ? `verified, page ${f.page}` : `unverified: ${f.reason ?? "no reason"}`}
            </StatusPill>
            {f.quote && <q className="text-footnote text-label-2 mt-1 block font-mono break-words">{f.quote}</q>}
          </li>
        ))}
      </ul>
    </GroupedList>
  );
}

export function IpoDetail({ ipo }: { ipo: IpoView }) {
  return (
    <>
      <div className="flex flex-wrap items-start gap-2"><VerdictPill ipo={ipo} /><DocPill ipo={ipo} /></div>
      {ipo.gate_reason && <p className="text-footnote text-warn-text">{ipo.gate_reason}</p>}
      <GroupedList title="Decision summary" rows={[
        ["Price band", band(ipo)], ["Lot", ipo.lot_size == null ? null : `${number(ipo.lot_size, 0)} shares, ${inr(ipo.lot_cost_inr) ?? ""}`],
        ["Closes", day(ipo.close_date)], ["Lists", day(ipo.listing_date)],
        ["Budget fit", ipo.budget_fit],
        [ipo.pe_from_document ? "P/E at upper band" : "P/E (web, unchecked)", number(ipo.pe_at_upper_band)],
        ["Document checked", ipo.doc.read ? `${ipo.doc.type} of ${day(ipo.doc.date) ?? "?"}, ${ipo.doc.facts_verified}/${ipo.doc.facts_total} facts verified, ${ipo.doc.differs} differ from web` : null],
        ...ipo.pat.map((p): [string, string] => [`PAT ${p.period}`, `${p.value}${p.margin_pct != null ? `, margin ${pct(p.margin_pct, false)}` : ""}`]),
      ]} />
      {ipo.budget_reason && <p className="text-footnote text-label-2">{ipo.budget_reason}</p>}
      {ipo.pre_ipo.filter((p) => p.flag).map((p) => (
        <StatusPill key={p.date} status="failed">Pre-IPO shares at {price(p.price)} on {day(p.date)}: {pct(p.markup_pct, false)} markup to you</StatusPill>
      ))}
      {ipo.thesis && <p className="prose-width">{ipo.thesis}</p>}
      {ipo.red_flags && <GroupedList title="Red flags"><p className="text-callout">{ipo.red_flags}</p></GroupedList>}
      {ipo.what_would_change_it && <p className="text-footnote text-label-2">Would change if: {ipo.what_would_change_it}</p>}
      {!ipo.doc.read && <p className="text-callout text-warn-text">No offer document was read, so nothing below is verified.</p>}
      {ipo.doc.url && /^https?:\/\//i.test(ipo.doc.url) && <a href={ipo.doc.url} target="_blank" rel="noreferrer" className="text-callout">Open the offer document</a>}
      {ipo.fact_groups.map((g) => <FactList key={g.title} title={g.title} facts={g.facts} />)}
      {ipo.peers.length > 0 && (
        <GroupedList title="Peer table (Basis for Offer Price)" rows={ipo.peers.map((p): [string, string] => [
          p.name ?? "?", `P/E ${number(p.pe) ?? "?"}, EPS ${number(p.eps) ?? "?"}, RoNW ${number(p.ronw) ?? "?"} (${p.status === "verified" ? `page ${p.page}` : "unverified"})`,
        ])} />
      )}
      {ipo.risks.length > 0 && (
        <GroupedList title="Material risks">
          <ul className="text-callout m-0 pl-4">{ipo.risks.map((r) => <li key={r.text}>{r.text} <span className="text-label-2">({r.status === "verified" ? `page ${r.page}` : "unverified"})</span></li>)}</ul>
        </GroupedList>
      )}
      {ipo.checks.length > 0 && <GroupedList title="Consistency checks" rows={ipo.checks.map((c): [string, string] => [c.name, `${c.status}: ${c.detail ?? ""}`])} />}
      {ipo.web_vs_doc.length > 0 && (
        <GroupedList title="Document against web" rows={ipo.web_vs_doc.map((d): [string, string] => [
          d.key, d.status === "differs" ? `document ${String(d.document)}, web ${String(d.web)} (${d.source})` : `web only: ${String(d.web)} (${d.source})`,
        ])} />
      )}
      {ipo.gmp && (
        <GroupedList title="Grey market premium: unofficial, never a target">
          <p className="text-callout">{price(ipo.gmp.value)}, source: {ipo.gmp.source}</p>
        </GroupedList>
      )}
    </>
  );
}

function Why({ name }: { name: string }) {
  const app = useApp();
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const why = useApi<{ steps: string[] }>(open ? `/api/ipo/why?name=${encodeURIComponent(name)}` : null);
  const fetchNow = async () => {
    try {
      await post("/api/jobs", { job: "ipo_why_fetch", name });
      app.notify("Fetch started. Its log is under Runs & logs.");
      void client.invalidateQueries({ queryKey: ["api"] });
    } catch (e) {
      app.notify((e as Error).message);
    }
  };
  return (
    <div className="flex flex-col gap-2">
      <div className="flex gap-2">
        <Button onClick={() => setOpen((o) => !o)} aria-expanded={open}>Why</Button>
        <Button disabledReason={app.writeBlock} onClick={() => void fetchNow()}>Fetch now</Button>
      </div>
      {open && (
        <Load query={why} what="The lookup">
          {(d) => <ol className="text-footnote m-0 pl-5 font-mono break-words">{d.steps.map((s, i) => <li key={i} className="whitespace-pre-wrap">{s}</li>)}</ol>}
        </Load>
      )}
    </div>
  );
}

export function IpoPanel({ name }: { name: string }) {
  const query = useIpo();
  return (
    <Load query={query} what="The IPO">
      {(d, envelope) => {
        const ipo = d.ipos.find((i) => i.name === name);
        if (!ipo) return <EmptyState title={`${name} is not in the current IPO calendar.`} />;
        return (
          <div className="flex flex-col gap-4">
            <Why name={ipo.name} />
            <IpoDetail ipo={ipo} />
            <Sources envelopes={[envelope]} advice />
          </div>
        );
      }}
    </Load>
  );
}
