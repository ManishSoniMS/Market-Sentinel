import { useState } from "react";
import { number, pct, price } from "../lib/format";
import { useReport } from "../lib/queries";
import { useParam, useSelection } from "../shell/context";
import { Page, Sources } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import type { Idea, NearMiss } from "../types/api";
import { or } from "../ui/Dash";
import { EmptyState } from "../ui/EmptyState";
import { ErrorState } from "../ui/ErrorState";
import { SegmentedControl } from "../ui/SegmentedControl";
import { SkeletonBlock } from "../ui/Skeleton";
import { Table } from "../ui/Table";
import { TextField } from "../ui/TextField";
import { entryBand, GatePill } from "./shared";

type Row = (Idea | NearMiss) & { market: string; kind: string };

export function Ideas() {
  const india = useReport("india");
  const us = useReport("us");
  const [market, setMarket] = useParam("market", "all");
  const [search, setSearch] = useState("");
  const { select, kind, id } = useSelection();
  const rows: Row[] = ([["India", india], ["US", us]] as const).flatMap(([name, q]) => {
    const r = q.data?.data?.report;
    return [
      ...((r?.ideas ?? []) as Idea[]).map((i) => ({ ...i, market: name, kind: "idea" })),
      ...((r?.near_misses ?? []) as NearMiss[]).map((i) => ({ ...i, market: name, kind: "your call" })),
    ];
  });
  const shown = rows.filter((r) => (market === "all" || r.market.toLowerCase() === market) && `${r.ticker} ${r.name} ${r.setup}`.toLowerCase().includes(search.toLowerCase()));
  const failed = [india, us].find((q) => q.isError);
  return (
    <>
      <Toolbar title="Ideas" envelope={india.data}>
        <SegmentedControl label="Market filter" value={market} onChange={setMarket}
          options={[{ value: "all", label: "Both" }, { value: "india", label: "India" }, { value: "us", label: "US" }]} />
      </Toolbar>
      <Page>
        <TextField label="Search ideas" type="search" data-search value={search} onChange={setSearch} />
        {india.isPending || us.isPending ? <SkeletonBlock /> : failed ? (
          <ErrorState what="Ideas" error={failed.error} onRetry={() => void failed.refetch()} />
        ) : (
          <Table<Row>
            label="Today's ideas and near misses"
            rows={shown}
            rowKey={(r) => `${r.market}:${r.ticker}`}
            selected={kind === "idea" ? shown.filter((r) => r.ticker === id).map((r) => `${r.market}:${r.ticker}`)[0] : null}
            onOpen={(r) => select("idea", r.ticker)}
            empty={<EmptyState title={rows.length ? "No idea matches the filter." : "No ideas or near misses in today's reports. A no-trade day is normal."} command={rows.length ? undefined : "bash scripts/run_daily.sh --force"} />}
            columns={[
              { key: "ticker", header: "Ticker", sort: (r) => r.ticker, render: (r) => <span className="font-mono font-semibold">{r.ticker}</span> },
              { key: "market", header: "Market", sort: (r) => r.market, render: (r) => r.market },
              { key: "setup", header: "Setup", sort: (r) => r.setup, render: (r) => or(r.setup) },
              { key: "entry", header: "Entry", numeric: true, render: (r) => or(entryBand(r)) },
              { key: "stop", header: "Stop", numeric: true, render: (r) => or(price(r.stop_loss, r.currency)) },
              { key: "target", header: "Target", numeric: true, render: (r) => or(price(r.target_1, r.currency)) },
              { key: "rr", header: "Net R:R", numeric: true, sort: (r) => r.net_risk_reward, render: (r) => or(number(r.net_risk_reward)) },
              { key: "edge", header: "Net edge", numeric: true, sort: (r) => r.net_target_pct, render: (r) => or(pct(r.net_target_pct)) },
              { key: "gate", header: "Gates", sort: (r) => r.kind, render: (r) => <GatePill idea={r} /> },
            ]}
          />
        )}
        <Sources envelopes={[india.data, us.data]} advice />
      </Page>
    </>
  );
}
