import { day, inr, number, pct, price } from "../lib/format";
import { useValue } from "../lib/queries";
import { useSelection } from "../shell/context";
import { Load, Page, Sources, Tile } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import type { ValueRow } from "../types/screens";
import { or } from "../ui/Dash";
import { EmptyState } from "../ui/EmptyState";
import { StatusPill } from "../ui/StatusPill";
import { Table } from "../ui/Table";

const currency = (t: string) => (/\.(NS|BO)$/.test(t) ? "INR" : "USD");

function next(row: ValueRow): string | null {
  const n = row.tranches.next;
  if (!n) return null;
  const at = price(n.level, currency(row.ticker));
  return [at && `at ${at}`, n.deadline && `or by ${day(n.deadline)}`, n.amount_inr != null && `(${inr(n.amount_inr)})`].filter(Boolean).join(" ") || null;
}

export function Value() {
  const query = useValue();
  const { select, kind, id } = useSelection();
  return (
    <>
      <Toolbar title="Value book" envelope={query.data} />
      <Page>
        <Load query={query} what="The value book" command="python3 scripts/value.py">
          {(d, envelope) => (
            <>
              {d.rows.some((r) => r.flags.length > 0) && (
                <Tile title="Check these fair values">
                  <ul className="m-0 flex list-none flex-col gap-2 p-0">
                    {d.rows.filter((r) => r.flags.length).map((r) => (
                      <li key={r.ticker} className="text-callout flex flex-wrap items-baseline gap-2">
                        <StatusPill status="capped">{r.ticker}</StatusPill>
                        <span className="min-w-0 flex-1">{r.flags.join(" ")}</span>
                      </li>
                    ))}
                  </ul>
                </Tile>
              )}
              <Table<ValueRow>
                label="Value book"
                rows={d.rows}
                rowKey={(r) => r.ticker}
                selected={kind === "idea" ? id : null}
                onOpen={(r) => select("idea", r.ticker)}
                empty={<EmptyState title="No name is published or passes today's value screen." command="python3 scripts/value.py" />}
                columns={[
                  { key: "ticker", header: "Ticker", sort: (r) => r.ticker, render: (r) => <span className="font-mono font-semibold">{r.ticker}</span> },
                  { key: "fair", header: "Fair value", numeric: true, sort: (r) => r.fair_mid, render: (r) => or(price(r.fair_mid, currency(r.ticker)), "no fair value") },
                  { key: "method", header: "Method and date", render: (r) => <span className="text-footnote">{or(r.method)}{r.fair_as_of && `, ${day(r.fair_as_of)}`}</span> },
                  { key: "price", header: "Price", numeric: true, sort: (r) => r.price, render: (r) => <span title={day(r.price_as_of) ?? undefined}>{or(price(r.price, currency(r.ticker)))}</span> },
                  { key: "mos", header: "Margin of safety", numeric: true, sort: (r) => r.margin_of_safety_pct, render: (r) => or(pct(r.margin_of_safety_pct, false)) },
                  { key: "tranches", header: "Tranches", numeric: true, render: (r) => `${r.tranches.bought} of ${r.tranches.planned}${r.published ? "" : " (not published)"}` },
                  { key: "next", header: "Next tranche", render: (r) => or(next(r), r.tranches.planned ? "no tranche waiting" : "no plan") },
                  { key: "verdict", header: "Verdict", sort: (r) => r.verdict, render: (r) => <span className="text-footnote">{or(r.verdict, "not on today's screen")}</span> },
                ]}
              />
              <Tile title="Metals rebalance">
                {d.rebalance.length ? (
                  <ul className="m-0 list-none p-0">
                    {d.rebalance.map((r) => (
                      <li key={r.metal ?? r.line} className="text-callout">
                        {r.line} <span className="text-label-2">({pct(r.current_pct, false)} now, {number(r.target_pct)}% target)</span>
                      </li>
                    ))}
                  </ul>
                ) : <p className="text-callout text-label-2">Gold and silver are inside the rebalance band.</p>}
              </Tile>
              {d.screen?.how_to_read && <p className="text-footnote text-label-2 prose-width">{d.screen.how_to_read}</p>}
              <Sources envelopes={[envelope]} advice />
            </>
          )}
        </Load>
      </Page>
    </>
  );
}
