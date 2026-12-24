import { useState } from "react";
import { dateTime, day, number, pct, usd } from "../lib/format";
import { useMarkets } from "../lib/queries";
import { useParam, useSelection } from "../shell/context";
import { Load, Page, Sources, Tile } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import type { Markets as Data, Mover } from "../types/screens";
import { or } from "../ui/Dash";
import { EmptyState } from "../ui/EmptyState";
import { GroupedList } from "../ui/GroupedList";
import { Delta } from "../ui/Metric";
import { SegmentedControl } from "../ui/SegmentedControl";
import { StatusPill } from "../ui/StatusPill";
import { Table } from "../ui/Table";
import { TextField } from "../ui/TextField";

type Tab = "world" | "movers" | "calendar" | "news" | "official";
const chg = (v: number | null | undefined) => <Delta value={v} text={pct(v)} />;

function Quotes({ label, rows }: { label: string; rows: { name: string; level: string | null; a?: number; b?: number }[] }) {
  return (
    <Table
      label={label}
      rows={rows}
      rowKey={(r) => r.name}
      empty={<EmptyState title={`No ${label.toLowerCase()} cached.`} command="bash scripts/run_daily.sh --force" />}
      columns={[
        { key: "n", header: label, render: (r) => r.name },
        { key: "l", header: "Last", numeric: true, render: (r) => or(r.level) },
        { key: "a", header: "1 day", numeric: true, render: (r) => chg(r.a) },
        { key: "b", header: "Longer", numeric: true, render: (r) => chg(r.b) },
      ]}
    />
  );
}

function World({ d }: { d: Data }) {
  const c = d.context;
  if (!c) return <EmptyState title="No market context cached." command="bash scripts/run_daily.sh --force" />;
  return (
    <>
      <div className="grid gap-4 md:grid-cols-2">
        {Object.entries(c.regimes ?? {}).filter(([m]) => m !== "crypto").map(([market, r]) => (
          <Tile key={market} title={`${market === "us" ? "US" : "India"} regime: ${r.state ?? "unknown"}`}>
            <p className="text-callout">{r.detail}</p>
            {r.breadth_pct != null && <p className="text-footnote text-label-2">Breadth {pct(r.breadth_pct, false)}</p>}
          </Tile>
        ))}
      </div>
      <Quotes label="Indices" rows={(c.indices ?? []).map((i) => ({ name: i.index, level: number(i.last), a: i.chg_1d_pct, b: i.chg_1w_pct }))} />
      <Quotes label="Commodities" rows={(c.commodities ?? []).map((i) => ({ name: i.commodity, level: usd(i.last_usd), a: i.chg_1d_pct, b: i.chg_1m_pct }))} />
      <Quotes label="Crypto" rows={(c.crypto ?? []).map((i) => ({ name: i.coin, level: usd(i.price_usd, 0), a: i.chg_24h_pct, b: i.chg_30d_pct }))} />
      <GroupedList title="Currency" rows={[["USD/INR", number(d.usd_inr, 3)]]} />
    </>
  );
}

function MoverTable({ label, rows }: { label: string; rows: Mover[] }) {
  const { select } = useSelection();
  return (
    <Table<Mover>
      label={label}
      rows={rows}
      rowKey={(r) => r.ticker}
      onOpen={(r) => select("idea", r.ticker)}
      empty={<EmptyState title={`${label}: none.`} />}
      columns={[
        { key: "t", header: label, render: (r) => <span className="font-mono">{r.ticker}</span> },
        { key: "c", header: "1 day", numeric: true, render: (r) => chg(r.chg_1d_pct) },
        { key: "v", header: "Volume vs 20 days", numeric: true, render: (r) => `${number(r.volume_x, 1)}x` },
      ]}
    />
  );
}

function Movers({ d }: { d: Data }) {
  if (!d.movers) return <EmptyState title="No price cache yet." command="bash scripts/run_daily.sh --force" />;
  return (
    <>
      <p className="text-footnote text-label-2">Price cache as of {dateTime(d.movers.as_of) ?? "unknown"}.</p>
      {Object.entries(d.movers.markets).map(([market, m]) => (
        <section key={market} className="flex flex-col gap-2">
          <h2 className="text-title2">{market === "us" ? "US" : "India"}, {m.names} names</h2>
          <div className="grid gap-4 xl:grid-cols-2 xl:[&>*:last-child]:col-span-2">
            <MoverTable label="Gainers" rows={m.gainers} />
            <MoverTable label="Losers" rows={m.losers} />
            <MoverTable label="Volume spikes" rows={m.spikes} />
          </div>
        </section>
      ))}
    </>
  );
}

function Calendar({ d }: { d: Data }) {
  const events = [
    ...(d.week?.calendar ?? []).map((c) => ({ when: c.day ?? "", event: `${c.event ?? ""}${c.holding ? " (holding)" : ""}` })),
    ...d.events_ahead.map((e) => ({ when: day(e.date) ?? e.date ?? "", event: `${e.event ?? ""}${e.region ? ` (${e.region})` : ""}` })),
  ];
  return (
    <>
      <Table
        label="Economic events"
        rows={events}
        rowKey={(e) => `${e.when} ${e.event}`}
        empty={<EmptyState title="No events cached. The Sunday run writes the week ahead." command="bash scripts/run_weekly.sh" />}
        columns={[{ key: "w", header: "When", render: (e) => e.when }, { key: "e", header: "Event", render: (e) => e.event }]}
      />
      <Table
        label="Results due"
        rows={d.earnings?.upcoming ?? []}
        rowKey={(u) => `${u.ticker} ${u.date}`}
        empty={<EmptyState title="No upcoming results in the earnings file." command="python3 scripts/earnings.py scan" />}
        columns={[
          { key: "t", header: "Results due", render: (u) => <span className="font-mono">{u.ticker}</span> },
          { key: "d", header: "Date", render: (u) => or(day(u.date)) },
          { key: "w", header: "Timing", render: (u) => or(u.timing) },
        ]}
      />
    </>
  );
}

const Chips = ({ items }: { items?: string[] }) => (
  <>{items?.map((c) => <span key={c} className="bg-fill text-caption rounded-full px-2 py-0.5">{c.replaceAll("_", " ")}</span>)}</>
);

function News({ d }: { d: Data }) {
  const [search, setSearch] = useState("");
  const clusters = (d.news?.clusters ?? []).filter((c) => c.headline.toLowerCase().includes(search.toLowerCase()));
  const geo = d.news?.geopolitics;
  return (
    <>
      <TextField label="Search news" type="search" data-search value={search} onChange={setSearch} />
      {geo?.note && <p className="text-footnote text-warn-text">GDELT: {geo.note}</p>}
      {geo?.queries?.some((q) => q.tone != null) && (
        <GroupedList title="GDELT tone" rows={geo.queries.filter((q) => q.tone != null).map((q): [string, string | null] => [q.name, number(q.tone)])} />
      )}
      {clusters.length === 0 && <EmptyState title={search ? "No story matches." : "No stories cached."} command={search ? undefined : "bash scripts/run_daily.sh --force"} />}
      <ul className="m-0 flex list-none flex-col gap-2 p-0">
        {clusters.map((c) => (
          <li key={c.headline} className="bg-content rounded-panel flex flex-col gap-2 p-4">
            <p className="text-headline">{c.headline}</p>
            <div className="flex flex-wrap gap-1">
              <Chips items={c.channels} />
              <Chips items={[...(c.india_sectors ?? []), ...(c.us_sectors ?? [])].filter((v, i, a) => a.indexOf(v) === i)} />
              {c.holdings?.map((h) => <StatusPill key={h} status="capped">holding {h}</StatusPill>)}
            </div>
            <p className="text-footnote text-label-2 flex flex-wrap gap-2">
              <span>{number(c.sources, 0)} sources</span>
              {c.age_h != null && <span>{number(c.age_h, 0)}h ago</span>}
              {c.tone != null && <span>tone {number(c.tone)}</span>}
              {c.links?.filter((l) => /^https?:\/\//i.test(l.url)).map((l) => <a key={l.url} href={l.url} target="_blank" rel="noreferrer">{l.source}</a>)}
            </p>
          </li>
        ))}
      </ul>
    </>
  );
}

const STATE = (s: string) => (s === "ok" ? "ok" : s === "failed" ? "failed" : "blocked");

function Official({ d }: { d: Data }) {
  const o = d.official;
  if (!o) return <EmptyState title="No official data yet." command="python3 scripts/official.py run" />;
  const nse = o.nse?.context ?? {};
  const actions = Object.entries(o.corporate_actions ?? {}).flatMap(([ticker, rows]) => rows.map((r) => ({ ticker, r })));
  return (
    <>
      <GroupedList title="Official sources">
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {Object.entries(o.sources ?? {}).map(([name, s]) => (
            <li key={name} className="text-callout flex flex-wrap items-baseline gap-2">
              <StatusPill status={STATE(s.status)}>{s.status}</StatusPill>
              <span className="font-medium">{name.replaceAll("_", " ")}</span>
              <span className="text-footnote text-label-2 min-w-0 break-words">{s.why ?? s.notes?.join("; ")}</span>
            </li>
          ))}
        </ul>
      </GroupedList>
      <GroupedList title="NSE context" rows={[
        ["Date", day(nse.date as string)], ["Advances", number(nse.advances)], ["Declines", number(nse.declines)],
        ["Advance to decline", number(nse.ad_ratio)], ["NIFTY P/E", number(nse.nifty_pe)], ["NIFTY P/B", number(nse.nifty_pb)],
        ["NIFTY dividend yield", pct(nse.nifty_div_yield as number, false, 2)], ["VIX", number(nse.vix as number)],
        ["History", nse.history_days == null ? null : `${nse.history_days} of 60 days`],
      ]} />
      <Table
        label="Close mismatches"
        rows={o.close_check ?? []}
        rowKey={(r) => r.ticker}
        empty={<EmptyState title="Exchange and Yahoo closes agree." />}
        columns={[
          { key: "t", header: "Close mismatch", render: (r) => <span className="font-mono">{r.ticker}</span> },
          { key: "e", header: "Exchange", numeric: true, render: (r) => or(number(r.exchange_close)) },
          { key: "y", header: "Yahoo", numeric: true, render: (r) => or(number(r.yahoo_close)) },
          { key: "d", header: "Difference", numeric: true, sort: (r) => r.diff_pct, render: (r) => or(pct(r.diff_pct, true, 2)) },
        ]}
      />
      {actions.length > 0 && (
        <GroupedList title="Corporate actions" rows={actions.map(({ ticker, r }, i): [string, string] => [
          `${i + 1}. ${ticker}`, Object.values(r).join(", "),
        ])} />
      )}
    </>
  );
}

export function Markets() {
  const query = useMarkets();
  const [tab, setTab] = useParam("tab", "world");
  const View = { world: World, movers: Movers, calendar: Calendar, news: News, official: Official }[tab as Tab] ?? World;
  return (
    <>
      <Toolbar title="Markets" envelope={query.data}>
        <SegmentedControl label="Section" value={tab as Tab} onChange={setTab}
          options={[{ value: "world", label: "World" }, { value: "movers", label: "Movers" }, { value: "calendar", label: "Calendar" }, { value: "news", label: "News" }, { value: "official", label: "Official" }]} />
      </Toolbar>
      <Page>
        <Load query={query} what="Markets" command="bash scripts/run_daily.sh --force">
          {(d, envelope) => (
            <>
              <View d={d} />
              <Sources envelopes={[envelope]} advice />
            </>
          )}
        </Load>
      </Page>
    </>
  );
}
