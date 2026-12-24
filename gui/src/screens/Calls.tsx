import { useState } from "react";
import { day, number, pct, price } from "../lib/format";
import { useCalls } from "../lib/queries";
import { useParam, useSelection } from "../shell/context";
import { Load, Page, Sources, Tile } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import type { Call } from "../types/api";
import { or } from "../ui/Dash";
import { EmptyState } from "../ui/EmptyState";
import { Delta } from "../ui/Metric";
import { SegmentedControl } from "../ui/SegmentedControl";
import { Select } from "../ui/Select";
import { Table } from "../ui/Table";
import { TextField } from "../ui/TextField";
import { Facts } from "./shared";

const bucket = (s: string) => (s === "TRIGGERED" ? "open" : s === "PENDING" ? "pending" : "closed");

export function Calls() {
  const [market, setMarket] = useParam("market", "");
  const [status, setStatus] = useParam("status", "");
  const [epoch, setEpoch] = useParam("epoch", "current");
  const [search, setSearch] = useState("");
  const query = useCalls(market, "", epoch === "all" ? "" : epoch);
  const { select, kind, id } = useSelection();
  const current = query.data?.data?.current_epoch;
  return (
    <>
      <Toolbar title="Calls" envelope={query.data}>
        <Select bare label="Market" value={market} onChange={setMarket}
          options={[{ value: "", label: "All markets" }, { value: "india", label: "India" }, { value: "us", label: "US" }, { value: "crypto", label: "Crypto" }]} />
        <SegmentedControl label="Status" value={status} onChange={setStatus}
          options={[{ value: "", label: "All" }, { value: "open", label: "Open" }, { value: "pending", label: "Pending" }, { value: "closed", label: "Closed" }]} />
        <Select bare label="Ruleset" value={epoch} onChange={setEpoch}
          options={[
            { value: "current", label: `Current ruleset${current ? ` (${current})` : ""}` },
            { value: "all", label: "All time (mixes rulesets)" },
            ...(query.data?.data?.epochs ?? []).filter((e) => e !== current).map((e) => ({ value: e, label: e })),
          ]} />
      </Toolbar>
      <Page>
        <Load query={query} what="Calls" command="bash scripts/run_daily.sh --force">
          {(d, envelope) => {
            const rows = d.calls.filter((c) => (!status || bucket(c.status) === status) && `${c.ticker} ${c.name}`.toLowerCase().includes(search.toLowerCase()));
            return (
              <>
                {epoch === "all" && <p className="text-callout text-warn-text">All time mixes rulesets: these figures do not describe today's rules.</p>}
                <div className="grid gap-4 md:grid-cols-2">
                  {Object.entries(d.summary).map(([name, s]) => (
                    <Tile key={name} title={name === "us" ? "US" : name === "india" ? "India" : "Crypto"}>
                      <Facts rows={[["Calls", s.calls], ["Closed", s.closed], ["Hit rate", pct(s.hit_rate_pct, false)], ["Average return", pct(s.avg_return_pct)], ["Expectancy (R)", number(s.expectancy_r)]]} />
                    </Tile>
                  ))}
                </div>
                <TextField label="Search calls" type="search" data-search value={search} onChange={setSearch} />
                <Table<Call>
                  label="Calls"
                  rows={rows}
                  rowKey={(c) => String(c.id)}
                  selected={kind === "call" ? id : null}
                  onOpen={(c) => select("call", String(c.id))}
                  empty={<EmptyState title="No call matches these filters. All time shows every ruleset." />}
                  columns={[
                    { key: "id", header: "Id", numeric: true, sort: (c) => c.id, render: (c) => <span className="font-mono">{c.id}</span> },
                    { key: "pub", header: "Published", sort: (c) => c.pub_date, render: (c) => or(day(c.pub_date)) },
                    { key: "ticker", header: "Ticker", sort: (c) => c.ticker, render: (c) => <span className="font-mono font-semibold">{c.ticker}</span> },
                    { key: "market", header: "Market", sort: (c) => c.market, render: (c) => c.market },
                    { key: "entry", header: "Entry", numeric: true, render: (c) => or(c.entry_fill != null ? price(c.entry_fill, c.currency) : c.entry_lo != null ? `${price(c.entry_lo, c.currency)} to ${price(c.entry_hi, c.currency)}` : null) },
                    { key: "stop", header: "Stop", numeric: true, render: (c) => or(price(c.stop_loss, c.currency)) },
                    { key: "target", header: "Target", numeric: true, render: (c) => or(price(c.target_1, c.currency)) },
                    { key: "status", header: "Status", sort: (c) => c.status, render: (c) => c.status },
                    { key: "ret", header: "Return", numeric: true, sort: (c) => c.pct_return, render: (c) => <Delta value={c.pct_return} text={pct(c.pct_return)} /> },
                    { key: "r", header: "R", numeric: true, sort: (c) => c.r_multiple, render: (c) => or(number(c.r_multiple)) },
                    { key: "days", header: "Days held", numeric: true, sort: (c) => c.days_held, render: (c) => or(number(c.days_held, 0), "not filled") },
                    { key: "setup", header: "Chart setup", sort: (c) => c.chart_setup, render: (c) => or(c.chart_setup) },
                  ]}
                />
                <Sources envelopes={[envelope]} advice />
              </>
            );
          }}
        </Load>
      </Page>
    </>
  );
}
