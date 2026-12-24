import { useState } from "react";
import { cash, day, inr, number, pct, price, usd } from "../lib/format";
import { useAttribution, usePortfolio } from "../lib/queries";
import { useSelection } from "../shell/context";
import { Load, Page, Sources, Tile } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import type { Position } from "../types/api";
import { BarList } from "../ui/BarList";
import { or } from "../ui/Dash";
import { EmptyState } from "../ui/EmptyState";
import { Delta, Metric } from "../ui/Metric";
import { StatusPill } from "../ui/StatusPill";
import { Table } from "../ui/Table";
import { TextField } from "../ui/TextField";
import { Toggle } from "../ui/Toggle";

export function Portfolio() {
  const [live, setLive] = useState(false);
  const [search, setSearch] = useState("");
  const query = usePortfolio(live);
  const diagnose = useAttribution();
  const { select, kind, id } = useSelection();
  return (
    <>
      <Toolbar title="Portfolio" envelope={query.data}>
        <Toggle label="Live prices (fetches from the network)" checked={live} onChange={setLive} />
      </Toolbar>
      <Page>
        <Load query={query} what="Portfolio" command="/buy RELIANCE 12 1418">
          {(d, envelope) => {
            const diag = diagnose.data?.data;
            return (
              <>
                <div className="bg-content rounded-panel flex flex-wrap gap-x-8 gap-y-4 p-4">
                  {Object.entries(d.totals).map(([ccy, t]) => (
                    <div key={ccy} className="contents">
                      <Metric label={`Value (${ccy})`} value={cash(t.value, ccy)} footnote={t.unpriced ? `${t.unpriced} valued at cost: no price` : undefined} />
                      <Metric label={`Invested (${ccy})`} value={cash(t.invested, ccy)} />
                      <Metric label={`Unrealised (${ccy})`} value={cash(t.unrealized, ccy, undefined, true)} delta={<Delta value={t.unrealized_pct} text={pct(t.unrealized_pct)} />} />
                    </div>
                  ))}
                  <Metric label={`Realised, FY ${d.realized_fy.fy}`} value={inr(d.realized_fy.inr, 0, true)} footnote={`${d.realized_fy.sales} sale(s)`} />
                  <Metric label="Cash (INR)" value={inr(d.wallet.balances?.INR)} reason="no rupee wallet entry" />
                  <Metric label="Cash (USD)" value={usd(d.wallet.balances?.USD)} reason="no dollar wallet entry" />
                  <Metric label="Sec 112A allowance left" value={inr(d.wallet.allowance_left_inr)} />
                </div>
                <TextField label="Search holdings" type="search" data-search value={search} onChange={setSearch} />
                <Table<Position>
                  label="Holdings"
                  rows={d.positions.filter((p) => p.ticker.toLowerCase().includes(search.toLowerCase()))}
                  rowKey={(p) => p.ticker}
                  selected={kind === "holding" ? id : null}
                  onOpen={(p) => select("holding", p.ticker)}
                  empty={<EmptyState title="No open holdings." command="/buy RELIANCE 12 1418" />}
                  expand={(p) => (
                    <ul aria-label={`Lots of ${p.ticker}`} className="text-footnote tnum m-0 list-none p-0">
                      {(p.lot_rows ?? []).map((l, i) => <li key={i}>Lot {i + 1}: {day(l.date)}, {number(l.qty, 4)} at {price(l.price, p.currency)}</li>)}
                    </ul>
                  )}
                  columns={[
                    { key: "ticker", header: "Ticker", sort: (p) => p.ticker, render: (p) => (
                      <span className="flex items-center gap-2"><span className="font-mono font-semibold">{p.ticker}</span>{p.ipo_listing_window && <StatusPill status="capped">listing window</StatusPill>}</span>
                    ) },
                    { key: "purpose", header: "Purpose", sort: (p) => p.purpose, render: (p) => or(p.purpose) },
                    { key: "qty", header: "Qty", numeric: true, sort: (p) => p.qty, render: (p) => number(p.qty, 4) },
                    { key: "avg", header: "Average cost", numeric: true, render: (p) => price(p.avg_cost, p.currency) },
                    { key: "last", header: "Last price", numeric: true, render: (p) => (
                      <>{or(price(p.last_price, p.currency), "no price feed")}<span className="text-footnote text-label-2 block">{p.price_source?.startsWith("manual") ? p.price_source : day(p.price_as_of)}</span></>
                    ) },
                    { key: "value", header: "Value", numeric: true, sort: (p) => p.market_value, render: (p) => or(cash(p.market_value, p.currency)) },
                    { key: "pnl", header: "P&L", numeric: true, sort: (p) => p.unrealized_amt, render: (p) => <Delta value={p.unrealized_amt} text={cash(p.unrealized_amt, p.currency, undefined, true)} /> },
                    { key: "pnlp", header: "P&L %", numeric: true, sort: (p) => p.unrealized_pct, render: (p) => <Delta value={p.unrealized_pct} text={pct(p.unrealized_pct)} /> },
                    { key: "ltcg", header: "Days to long term", numeric: true, sort: (p) => p.days_to_ltcg, render: (p) => or(number(p.days_to_ltcg, 0)) },
                  ]}
                />
                <div className="grid gap-4 md:grid-cols-2">
                  {([["By holding", d.allocation.by_holding], ["By market", d.allocation.by_market]] as const).map(([title, rows]) => (
                    <Tile key={title} title={title}>
                      <BarList label={`Allocation ${title.toLowerCase()}`} rows={rows.map((r) => ({ label: r.label, value: r.weight_pct, text: pct(r.weight_pct, false)! }))} />
                      {d.allocation.usd_inr && <p className="text-footnote text-label-2">Dollar holdings converted at {number(d.allocation.usd_inr)} rupees.</p>}
                    </Tile>
                  ))}
                </div>
                <Tile title="Diagnose">
                  {diag?.summary && diag.diagnose ? (
                    <>
                      {diag.summary.map((s) => <p key={s} className="prose-width">{s}</p>)}
                      <div className="flex flex-wrap gap-8">
                        <Metric label="Market part" value={inr(diag.diagnose.market_part_inr, 0, true)} />
                        <Metric label="Pick part" value={inr(diag.diagnose.picks_part_inr, 0, true)} />
                      </div>
                    </>
                  ) : <EmptyState title="No diagnosis yet." command="python3 scripts/portfolio.py export" />}
                </Tile>
                <Sources envelopes={[envelope, diagnose.data]} />
              </>
            );
          }}
        </Load>
      </Page>
    </>
  );
}
