import { Link } from "react-router";
import { cash, dateTime, day, etTime, minutes, number, pct, price } from "../lib/format";
import { useReport, useToday } from "../lib/queries";
import { useSelection } from "../shell/context";
import { Load, Page, Sources, Tile } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import type { NearMiss, Today as TodayData } from "../types/api";
import { Dash, or } from "../ui/Dash";
import { EmptyState } from "../ui/EmptyState";
import { Delta, Metric } from "../ui/Metric";
import { StatusPill } from "../ui/StatusPill";
import { entryBand } from "./shared";

const MARKETS = [
  { key: "india", name: "India", index: "NIFTY 50", report: "India" },
  { key: "us", name: "US", index: "S&P 500", report: "US" },
];

function MarketState({ d }: { d: TodayData }) {
  const status = d.market_status;
  const openFlag: Record<string, boolean | undefined> = { india: status?.nse_open_today, us: status?.us_open_today };
  return (
    <Tile title="Market state">
      <div className="grid gap-4 sm:grid-cols-2">
        {MARKETS.map((m) => {
          const regime = d.regimes?.live?.[m.key];
          const level = d.indices?.find((i) => i.index === m.index);
          const session = status?.us_session;
          return (
            <div key={m.key} className="flex flex-col gap-1">
              <div className="flex items-center gap-2">
                <span className="text-headline">{m.name}</span>
                {openFlag[m.key] === undefined ? <Dash reason="no market calendar file" /> : (
                  <StatusPill status={openFlag[m.key] ? "ok" : "missing"}>{openFlag[m.key] ? "trading day" : "closed today"}</StatusPill>
                )}
              </div>
              <span className="text-metric">{or(regime?.state, "no regime computed")}</span>
              <span className="text-callout text-label-2">{regime?.detail}{regime?.carried_from && `, carried from ${day(regime.carried_from)}`}</span>
              <span className="text-callout tnum">
                {m.index} {or(number(level?.last))} <Delta value={level?.chg_1d_pct} text={pct(level?.chg_1d_pct)} />
                <span className="text-label-2"> today, </span>
                <Delta value={level?.chg_1w_pct} text={pct(level?.chg_1w_pct)} />
                <span className="text-label-2"> week</span>
              </span>
              {m.key === "us" && session?.open_ist_iso && (
                <span className="text-footnote text-label-2">
                  Session {dateTime(session.open_ist_iso)} ({etTime(session.open_ist_iso)}){session.early_close ? ", early close" : ""}
                </span>
              )}
              {m.key === "india" && status?.date && <span className="text-footnote text-label-2">Calendar for {day(status.date)}</span>}
            </div>
          );
        })}
      </div>
      <p className="text-footnote text-label-2 flex flex-wrap items-center gap-2">
        India mechanical: {or(d.regimes?.mechanical?.state)}. Breadth: {or(d.regimes?.shadow_breadth)}
        <StatusPill status="shadow">shadow</StatusPill>
      </p>
    </Tile>
  );
}

function Health({ d }: { d: TodayData }) {
  const count = d.health.warnings.length;
  return (
    <Tile title="Health">
      {d.last_runs?.map((r) => (
        <div key={r.kind} className="text-callout flex flex-wrap items-center gap-2">
          <StatusPill status={r.ok ? "ok" : "failed"}>{r.kind}</StatusPill>
          <span className="tnum">{day(r.date)}, {or(minutes(r.wall_s))}, {or(number(r.turns, 0))} turns</span>
        </div>
      )) ?? <p className="text-callout text-label-2">No run has been recorded.</p>}
      <p className="text-footnote text-label-2">{d.health.self_update?.line}</p>
      <Link to="/health" className="text-callout">{count ? `${count} warning(s)` : "No warnings"}</Link>
    </Tile>
  );
}

export function Today() {
  const today = useToday();
  const india = useReport("india");
  const us = useReport("us");
  const { select } = useSelection();
  const near: NearMiss[] = [india, us].flatMap((q) => q.data?.data?.report?.near_misses ?? []);
  return (
    <>
      <Toolbar title="Today" envelope={today.data} />
      <Page>
        <Load query={today} what="Today" command="bash scripts/run_daily.sh --force">
          {(d, envelope) => (
            <>
              <div className="bento-2-1">
                <MarketState d={d} />
                <Health d={d} />
              </div>
              <div className="bento-1-14">
                <Tile title="Portfolio">
                  {d.portfolio ? Object.entries(d.portfolio.totals).map(([ccy, t]) => {
                    const change = d.portfolio!.day_change.by_currency[ccy];
                    return (
                      <Metric key={ccy} label={`Value (${ccy})`} value={cash(t.value, ccy)}
                        delta={<><Delta value={change?.change} text={cash(change?.change, ccy, undefined, true)} /> <span className="text-label-2">since the last session</span></>}
                        footnote={`Prices to ${day(d.portfolio!.day_change.as_of) ?? "unknown"}`} />
                    );
                  }) : <EmptyState title="No trades registered." command="/buy RELIANCE 12 1418" />}
                  <Metric label="Cash for planning" value={cash(d.capital?.cash_inr, "INR")} reason="no wallet balance" />
                </Tile>
                <Tile title="Today's reports">
                  {MARKETS.map((m) => {
                    const r = d.reports[m.key];
                    return (
                      <div key={m.key} className="text-callout flex flex-wrap items-center gap-2">
                        <Link to={`/reports/${m.key}`} className="text-headline">{m.report}</Link>
                        {r ? (
                          <span className="tnum">{day(r.date)}: {r.ideas} ideas, {r.value_cards} value cards, {r.near_misses} your call, {r.exit_alerts} exit alerts</span>
                        ) : <span className="text-label-2">not written yet</span>}
                      </div>
                    );
                  })}
                  <h3 className="text-caption text-label-2">Your call</h3>
                  {near.length ? (
                    <ul className="m-0 list-none p-0">
                      {near.map((n) => (
                        <li key={n.ticker}>
                          <button type="button" onClick={() => select("idea", n.ticker)} className="hover:bg-fill rounded-control text-callout w-full px-1 py-1 text-left">
                            <span className="font-mono font-semibold">{n.ticker}</span> {entryBand(n)} <span className="text-label-2">failed: {n.failed_rule}</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  ) : <p className="text-callout text-label-2">No near misses today.</p>}
                </Tile>
              </div>
              <Tile title="Coming up">
                <div className="grid gap-4 md:grid-cols-2">
                  <div>
                    <h3 className="text-caption text-label-2">Events</h3>
                    {d.events.length ? (
                      <ul className="text-callout m-0 list-none p-0">
                        {d.events.map((e) => <li key={`${e.date}${e.event}`} className="py-1">{day(e.date)}: {e.event} <span className="text-label-2">{e.region}</span></li>)}
                      </ul>
                    ) : <p className="text-callout text-label-2">No upcoming events in out/news.json.</p>}
                  </div>
                  <div>
                    <h3 className="text-caption text-label-2">Live IPOs</h3>
                    {d.ipos?.length ? (
                      <ul className="text-callout m-0 list-none p-0">
                        {d.ipos.map((i) => (
                          <li key={i.name} className="flex flex-wrap items-center gap-2 py-1">
                            <span className="text-headline">{i.name}</span>
                            <span className="tnum text-label-2">{day(i.open_date)} to {day(i.close_date)}</span>
                            {i.verdict_final && <StatusPill status={i.verdict_final.startsWith("APPLY") ? "ok" : i.verdict_final === "AVOID" ? "blocked" : "capped"}>{i.verdict_final}</StatusPill>}
                            <StatusPill status={i.doc_status?.startsWith("ok") ? "ok" : "missing"}>{i.doc_status?.startsWith("ok") ? "document read" : "document not read"}</StatusPill>
                          </li>
                        ))}
                      </ul>
                    ) : <p className="text-callout text-label-2">No IPO is open.</p>}
                  </div>
                </div>
              </Tile>
              <Tile title="Open calls">
                <p className="text-callout tnum">
                  {d.open_calls_by_market && Object.keys(d.open_calls_by_market).length
                    ? Object.entries(d.open_calls_by_market).map(([m, n]) => `${m}: ${n}`).join(", ")
                    : "No open calls."}
                </p>
                {!!d.nearest_calls?.length && (
                  <ul className="m-0 list-none p-0">
                    {d.nearest_calls.map((c) => (
                      <li key={c.id}>
                        <button type="button" onClick={() => select("call", String(c.id))} className="hover:bg-fill rounded-control text-callout tnum w-full px-1 py-1 text-left">
                          <span className="font-mono font-semibold">{c.ticker}</span> at {price(c.last_price, c.currency)}: {pct(c.distance_pct, false)} from its {c.nearest} {price(c.level, c.currency)}
                          {c.distance_atr != null && <span className="text-label-2"> ({number(c.distance_atr, 1)} ATR)</span>}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </Tile>
              <Sources envelopes={[envelope, india.data, us.data]} advice />
            </>
          )}
        </Load>
      </Page>
    </>
  );
}
