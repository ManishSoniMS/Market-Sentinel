import { day, inr, number, pct, price } from "../lib/format";
import { useTax } from "../lib/queries";
import { useParam, useSelection } from "../shell/context";
import { Load, Page, Sources, Tile } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import type { Sale, TaxData } from "../types/screens";
import { or } from "../ui/Dash";
import { EmptyState } from "../ui/EmptyState";
import { Delta, Metric } from "../ui/Metric";
import { Select } from "../ui/Select";
import { Table } from "../ui/Table";

const lots = (s: Sale) => (
  <ul className="text-footnote m-0 list-none p-0">
    {s.lots.map((l, i) => (
      <li key={i}>
        Bought {day(l.buy_date)}: {number(l.qty, 4)} at {price(l.buy_price, s.currency)}, held {number(l.held_days, 0)} days, {l.term} term, gain {inr(l.gain_inr, 2)}
      </li>
    ))}
  </ul>
);

export function Tax() {
  const [fy, setFy] = useParam("fy", "");
  const query = useTax(fy);
  const { select } = useSelection();
  const d0 = query.data?.data;
  return (
    <>
      <Toolbar title="Tax" envelope={query.data}>
        {d0 && <Select bare label="Financial year" value={d0.fy} onChange={setFy} options={d0.years.map((y) => ({ value: y, label: `FY ${y}` }))} />}
      </Toolbar>
      <Page>
        <Load query={query} what="The tax book" command="register a trade with /buy">
          {(d: TaxData, envelope) => (
            <>
              <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
                <Tile title="Short term"><Metric label="Realised STCG" value={inr(d.stcg_inr, 2)} /></Tile>
                <Tile title="Long term"><Metric label="Realised LTCG" value={inr(d.ltcg_inr, 2)} /></Tile>
                <Tile title="Crypto (Sec 115BBH)">
                  <Metric label="Taxable gains" value={inr(d.crypto_inr, 2)}
                    footnote={`Losses set off against nothing. Lost so far: ${inr(d.crypto_losses_unusable, 2)}`} />
                </Tile>
                <Tile title="Estimated tax">
                  <Metric label={`FY ${d.fy}`} value={inr(d.tax.total_tax, 2)} footnote="At the rates in config.yaml, after the allowance and set-off." />
                </Tile>
              </div>
              <Tile title="Sec 112A allowance">
                <p className="text-callout">
                  {inr(d.tax.allowance_used)} used, {inr(d.tax.allowance_left)} left of {inr(d.allowance_limit)}. It applies to Indian listed equity only.
                </p>
                {Object.entries(d.tax.lines).map(([name, l]) => (
                  <p key={name} className="text-footnote text-label-2">
                    {name.replaceAll("_", " ")}: {inr(l.taxable, 2)} taxable at {pct(l.rate_pct, false)} is {inr(l.tax, 2)}
                  </p>
                ))}
                {(d.tax.unused_st_loss_carry > 0 || d.tax.unused_lt_loss_carry > 0) && (
                  <p className="text-footnote text-label-2">Losses to carry forward: short term {inr(d.tax.unused_st_loss_carry, 2)}, long term {inr(d.tax.unused_lt_loss_carry, 2)}.</p>
                )}
              </Tile>
              <Tile title="Realised sales, matched first in, first out">
                <Table<Sale>
                  label="Realised sales"
                  rows={d.sales_rows}
                  rowKey={(s) => s.id}
                  expand={lots}
                  empty={<EmptyState title={`No sale in FY ${d.fy}.`} />}
                  columns={[
                    { key: "date", header: "Sold", sort: (s) => s.date, render: (s) => or(day(s.date)) },
                    { key: "ticker", header: "Ticker", sort: (s) => s.ticker, render: (s) => <span className="font-mono">{s.ticker}</span> },
                    { key: "qty", header: "Qty", numeric: true, render: (s) => or(number(s.qty, 4)) },
                    { key: "price", header: "Price", numeric: true, render: (s) => or(price(s.price, s.currency)) },
                    { key: "days", header: "Holding days", numeric: true, render: (s) => [...new Set(s.lots.map((l) => number(l.held_days, 0)))].join(", ") },
                    { key: "term", header: "Term", sort: (s) => s.term, render: (s) => s.term },
                    { key: "gain", header: "Gain", numeric: true, sort: (s) => s.gain_inr, render: (s) => <Delta value={s.gain_inr} text={inr(s.gain_inr, 2, true)} /> },
                    { key: "tax", header: "Tax added", numeric: true, sort: (s) => s.tax_added_inr, render: (s) => or(inr(s.tax_added_inr, 2)) },
                  ]}
                />
                <p className="text-footnote text-label-2">Tax added is what each sale added to the year's bill, in date order, so the rows sum to the estimate.</p>
              </Tile>
              <Tile title={`Long term within ${d.near_days} days`}>
                <Table
                  label="Holdings close to long term"
                  rows={d.near_long_term}
                  rowKey={(p) => p.ticker}
                  onOpen={(p) => select("holding", p.ticker)}
                  empty={<EmptyState title={`No holding crosses into long term in the next ${d.near_days} days.`} />}
                  columns={[
                    { key: "ticker", header: "Ticker", render: (p) => <span className="font-mono">{p.ticker}</span> },
                    { key: "qty", header: "Qty", numeric: true, render: (p) => or(number(p.qty, 4)) },
                    { key: "days", header: "Days to go", numeric: true, sort: (p) => p.days_to_long_term, render: (p) => p.days_to_long_term },
                    { key: "first", header: "First bought", render: (p) => or(day(p.first_buy)) },
                  ]}
                />
              </Tile>
              <Sources envelopes={[envelope]} advice />
            </>
          )}
        </Load>
      </Page>
    </>
  );
}
