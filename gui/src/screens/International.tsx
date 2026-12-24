import { useState, type FormEvent } from "react";
import { inr, number, pct, usd } from "../lib/format";
import { useCompliance, useIntl, useIntlRoutes } from "../lib/queries";
import { Load, Page, Sources, Tile } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import type { Route } from "../types/screens";
import { Button } from "../ui/Button";
import { or } from "../ui/Dash";
import { EmptyState } from "../ui/EmptyState";
import { GroupedList } from "../ui/GroupedList";
import { NumberField } from "../ui/NumberField";
import { StatusPill } from "../ui/StatusPill";
import { Table } from "../ui/Table";

function Routes() {
  const [amount, setAmount] = useState("");
  const [asked, setAsked] = useState<string | null>(null);
  const [error, setError] = useState<string>();
  const routes = useIntlRoutes(asked);
  const go = (e: FormEvent) => {
    e.preventDefault();
    const ok = /^(?=.*[1-9])\d+(\.\d+)?$/.test(amount.trim());
    setError(ok ? undefined : "A number above zero");
    if (ok) setAsked(amount.trim());
  };
  return (
    <Tile title="Route costs for an amount">
      <form onSubmit={go} className="flex flex-wrap items-end gap-2" noValidate>
        <NumberField label="Amount in rupees" value={amount} onChange={setAmount} error={error} />
        <Button type="submit" variant="primary">Compare routes</Button>
      </form>
      {asked && (
        <Load query={routes} what="Route costs">
          {(d) => (
            <Table<Route>
              label={`Cost of each route for ${inr(d.amount_inr)}`}
              rows={d.routes}
              rowKey={(r) => r.route}
              columns={[
                { key: "route", header: "Route", render: (r) => <span>{r.route}<span className="text-footnote text-label-2 block">{r.warning}</span></span> },
                { key: "ok", header: "Affordable", render: (r) => <StatusPill status={r.affordable ? "ok" : "blocked"}>{r.affordable ? "yes" : `needs ${inr(r.min_investment_inr)}`}</StatusPill> },
                { key: "cost", header: "First year, all in", numeric: true, render: (r) => or(inr(r.total_first_year_inr)) },
                { key: "pct", header: "Of amount", numeric: true, render: (r) => or(pct(r.total_first_year_pct, false, 2)) },
                { key: "tax", header: "Tax", render: (r) => <span className="text-footnote">{or(r.tax)}</span> },
              ]}
            />
          )}
        </Load>
      )}
    </Tile>
  );
}

export function International() {
  const intl = useIntl();
  const compliance = useCompliance();
  return (
    <>
      <Toolbar title="International" envelope={intl.data} />
      <Page>
        <Routes />
        <Tile title="India-listed international ETFs: premium over NAV">
          <Load query={intl} what="ETF premiums" command="python3 scripts/intl.py analyse">
            {(d) => (
              <Table
                label="ETF premium against NAV"
                rows={d.etf_premiums ?? []}
                rowKey={(p) => p.ticker}
                empty={<EmptyState title="No ETF is on the premium watch." command="python3 scripts/intl.py analyse" />}
                columns={[
                  { key: "t", header: "ETF", render: (p) => <span className="font-mono">{p.ticker}</span> },
                  { key: "price", header: "Price", numeric: true, render: (p) => or(inr(p.market_price, 2)) },
                  { key: "nav", header: "NAV", numeric: true, render: (p) => or(inr(p.nav, 2), "no NAV") },
                  { key: "prem", header: "Premium", numeric: true, render: (p) => or(pct(p.premium_pct, true, 2), "unknown without a NAV") },
                  // fail closed: a missing NAV is blocked, never a zero premium
                  { key: "v", header: "Verdict", render: (p) => (p.nav == null || p.premium_pct == null
                    ? <StatusPill status="blocked">blocked: no NAV</StatusPill>
                    : <span className="text-footnote">{p.verdict}</span>) },
                ]}
              />
            )}
          </Load>
        </Tile>
        <Tile title="LRS headroom and Schedule FA">
          <Load query={compliance} what="Compliance" command="python3 scripts/portfolio.py export">
            {(d) => (
              <>
                <GroupedList rows={[
                  ["LRS used this year", usd(d.status.lrs_used_usd_this_fy)],
                  ["LRS headroom", usd(d.status.lrs_headroom_usd)],
                  ["LRS limit", usd(d.status.lrs_limit_usd, 0)],
                  ["Schedule FA required", d.status.schedule_fa_required ? "yes" : "no"],
                  ["Foreign positions", number(d.status.foreign_position_count, 0)],
                  ["Reporting period", d.status.reporting_period],
                  ["ITR form", d.status.itr_form],
                  ["ITR due", d.status.itr_due_date],
                  ["Days to due date", number(d.status.days_to_itr_due, 0)],
                ]} />
                <p className="text-callout">Foreign holdings are reportable; nothing here hides them.</p>
              </>
            )}
          </Load>
        </Tile>
        <Sources envelopes={[intl.data, compliance.data]} advice />
      </Page>
    </>
  );
}
