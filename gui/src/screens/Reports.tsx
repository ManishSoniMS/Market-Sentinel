import type { ReactNode } from "react";
import { useNavigate, useParams } from "react-router";
import { cash, day, inr, number, pct, price, usd } from "../lib/format";
import { useReport } from "../lib/queries";
import { useParam, useSelection } from "../shell/context";
import { Load, Page, Sources, Tile } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import type { Blocks, Idea, IpoEntry, Report, ResultRow, Review, WorldRow } from "../types/api";
import { Banner } from "../ui/Banner";
import { or } from "../ui/Dash";
import { SegmentedControl } from "../ui/SegmentedControl";
import { Select } from "../ui/Select";
import { StatusPill } from "../ui/StatusPill";
import { TelegramText } from "../ui/TelegramText";
import { Facts, IdeaRow } from "./shared";

type Kind = "india" | "us" | "weekly";
const signed = (v: unknown) => pct(v as number);

/** A titled block that is left out when there is nothing to say. */
function Block({ title, when, children }: { title: string; when: unknown; children: ReactNode }) {
  const empty = !when || (Array.isArray(when) && !when.length);
  return empty ? null : <Tile title={title}>{children}</Tile>;
}

function Lines({ items }: { items: ReactNode[] }) {
  return (
    <ul className="text-callout m-0 flex list-none flex-col gap-1.5 p-0">
      {items.map((item, i) => <li key={i} className="prose-width">{item}</li>)}
    </ul>
  );
}
const tk = (t: ReactNode) => <span className="font-mono font-semibold">{t}</span>;

function CapitalLine({ b }: { b: Blocks }) {
  const c = b.capital;
  return (
    <Block title="Planning capital" when={c?.capital_inr}>
      <Facts rows={[
        [`Capital ${c?.how ?? ""}`, inr(c?.capital_inr)], ["Invested", inr(c?.invested_inr)],
        ["Cash", inr(c?.cash_inr)], ["Unallocated", inr(c?.unallocated_inr)],
      ]} />
    </Block>
  );
}

function World({ rows, b }: { rows?: WorldRow[]; b: Blocks }) {
  const shown = (rows ?? []).filter((w) => w.event || w.effect).slice(0, 3);
  return (
    <Block title="World" when={shown}>
      <Lines items={shown.map((w) => <>{w.event} <span className="text-label-2">({b.world_channels[w.channel ?? ""] ?? w.channel})</span> {w.effect}</>)} />
    </Block>
  );
}

function ExitAlerts({ r }: { r: Report }) {
  return (
    <>
      {r.exit_alerts?.map((a) => (
        <Banner key={a.ticker} kind="warn"><strong>Exit alert, {tk(a.ticker)}:</strong> {a.reason}</Banner>
      ))}
    </>
  );
}

function Notices({ b }: { b: Blocks }) {
  return (
    <Block title="System health" when={b.notices}>
      {b.notices.map((n) => <TelegramText key={n} html={n} className="text-callout" />)}
    </Block>
  );
}

function Holdings({ title, rows }: { title: string; rows?: Review[] }) {
  return (
    <Block title={title} when={rows}>
      <Lines items={(rows ?? []).map((h) => (
        <>
          {tk(h.ticker)} <StatusPill status={h.verdict === "EXIT" ? "blocked" : h.verdict === "HOLD" ? "ok" : "capped"}>{h.verdict}</StatusPill> {h.reason}
          {h.tax_note && <span className="text-label-2"> Tax: {h.tax_note}</span>}
          {h.thesis_still_intact && <span className="text-label-2 block">{h.thesis_still_intact}</span>}
        </>
      ))} />
    </Block>
  );
}

function Results({ r, market }: { r: Report; market: "india" | "us" }) {
  const mine = (t: string) => /\.(NS|BO)$/.test(t) === (market === "india");
  const rows: ResultRow[] = (r.results_block ?? []).filter((x) => mine(x.ticker));
  const missed = (r.results_unaddressed ?? []).filter((x) => mine(x.ticker));
  return (
    <Block title="Results just out" when={rows.length || missed.length || r.earnings_blind}>
      {r.earnings_blind && <Banner kind="warn">Results feeds were unreachable; fresh results may be missing.</Banner>}
      <Lines items={rows.map((x) => (
        <>
          {tk(x.ticker)} {x.quarter ?? "result"}: revenue {or(signed(x.revenue_growth_pct))}, operating profit {or(signed(x.op_profit_growth_pct))}, PAT {or(signed(x.pat_growth_pct))} (from {x.profit_from ?? "operations"}).{" "}
          {x.reacted && x.ret_pct != null
            ? <>Reacted {signed(x.ret_pct)} ({number(x.ret_atr, 1)} ATR, volume {number(x.volume_x) ?? "unknown"}x, against the index {signed(x.rel_ret_pct)}), day {x.sessions_since} since the result.</>
            : "Price has not reacted yet."}{" "}
          <StatusPill status={x.stance === "NEGATIVE" ? "blocked" : x.stance === "QUALITY CONCERN" ? "capped" : "ok"}>{x.stance}</StatusPill>
          {x.stance === "WATCH" && " Do not chase the jump; a pullback entry is sought."}
          {x.stance === "QUALITY CONCERN" && x.quality_reason && ` ${x.quality_reason}`}
          {x.held && " You hold this."}
          {x.filed_flags?.map((f) => <span key={f} className="text-warn-text block">{f}</span>)}
        </>
      ))} />
      <Lines items={missed.map((m) => <>{tk(m.ticker)}: you hold this and it just reported; this report has no review of the result. Check it before the open.</>)} />
    </Block>
  );
}

function WhyNoIdeas({ r, b, us }: { r: Report; b: Blocks; us?: boolean }) {
  const fn = r.funnel;
  if (r.ideas?.length || (!us && !fn)) return null;
  const cause = us || !fn ? null : {
    filter: `System-driven: Claude found ${fn.proposed ?? 0} idea(s), but the safety filters removed all of them.`,
    judgment: `Market-driven: Claude considered ${fn.considered ?? 0} candidate(s) and rejected every one on research grounds.`,
    empty: "Nothing reached consideration: the screen produced no candidate worth researching.",
  }[fn.cause ?? ""];
  return (
    <Tile title={us ? "Why no US ideas" : "Why no ideas today"}>
      {cause && <p className="text-callout prose-width">{cause}</p>}
      {!us && fn && (
        <Facts rows={[["Regime", fn.regime], ["Screened", fn.screened], ["Considered", fn.considered], ["Proposed", fn.proposed], ["Published", fn.published]]} />
      )}
      <Lines items={[
        ...(us ? [] : Object.entries(fn?.dropped_by_gate ?? {}).map(([g, n]) => <>{n} removed: {b.gate_labels[g] ?? g}</>)),
        ...(r.rejected_candidates ?? []).slice(0, 5).map((c) => <>{tk(c.ticker)} {b.stage_labels[(c.stage ?? "").toLowerCase()] ?? c.stage}: {c.reason}</>),
      ]} />
    </Tile>
  );
}

function ValueDetail({ i }: { i: Idea }) {
  const v = i.value;
  if (!v) return null;
  return (
    <div className="flex flex-col gap-2">
      <Facts rows={[
        ["Durability", v.durability == null ? null : `${v.durability}/100`], ["Price", inr(v.price)],
        ["Fair value", v.fair_low == null ? null : `${inr(v.fair_low)} to ${inr(v.fair_high)}`],
        ["Own median P/E", number(v.own_median_pe)], ["Sector P/E", number(v.sector_pe)],
        ["Upside to midpoint", signed(v.upside_pct)], ["After LTCG tax", signed(v.after_tax_upside_pct)],
      ]} />
      <Lines items={[
        v.cyclical && <>Cyclical: normalised earnings per share {number(v.eps_used)}.</>,
        v.adjusted && <>Analyst adjusted the range (system's own: {inr(v.original_fair?.low)} to {inr(v.original_fair?.high)}): {v.adjust_reason}</>,
        <>Why it is cheap: {or(i.why_cheap)} Trap risk: {or(i.trap_risk?.toLowerCase())} {i.trap_reason}</>,
        (i.moat || i.management) && <>Moat: {or(i.moat)} Management: {or(i.management)}</>,
        !!v.tranches?.length && <>Buy in {v.tranches.length} parts: {v.tranches.map((t) => (t.drop_pct ? `${inr(t.amount_inr)} at ${inr(t.level)} (${pct(-t.drop_pct)})` : `${inr(t.amount_inr)} now`)).join("; ")}. Each part also fires after {v.tranche_days ?? 30} days.</>,
        <>Exit if: {or(i.thesis_break)}</>,
        i.value_cap_flag,
        v.index_alt && <>Index alternative: a NIFTY 50 index fund, {inr(v.index_alt.amount_inr ?? v.planned_inr)} in {v.index_alt.tranches ?? v.tranches?.length} parts.</>,
      ].filter(Boolean)} />
    </div>
  );
}

function IdeaDetails({ i }: { i: Idea }) {
  if (i.section === "value") return <ValueDetail i={i} />;
  const c = i.currency ?? "INR";
  const dep = i.deployment as Record<string, number | boolean> | null | undefined;
  const life = i.lifecycle;
  const n = (k: string) => inr(dep?.[k] as number);
  return (
    <div className="flex flex-col gap-2">
      <Facts rows={[
        ["Section", i.section], ["Risk tier", i.risk_tier], ["Price now", price(i.current_price, c)],
        ["Distance to entry", signed(i.delta_to_entry_pct)], ["Second target", price(i.target_2, c)],
        ["R:R before costs", number(i.risk_reward)], ["Horizon", i.horizon], ["Allocation", pct(i.alloc_pct, false)],
        ["Minimum amount", inr(i.min_amount_inr)], ["Valuation", i.valuation], ["Gross target", signed(i.gross_target_pct)],
        ["Breakeven move", pct(i.breakeven_move_pct, false)], ["Tax rate", pct(i.tax_rate_applied_pct, false)],
      ]} />
      <Lines items={[
        i.valuation_basis,
        dep && <>If you put in {n("you_spend_inr")}: fees {n("entry_fees_inr")}, {n("actually_invested_inr")} invested{dep.net_back_inr != null && <>; at target {n("at_target_gross_inr")} gross, fees {n("exit_fees_inr")}, tax {n("exit_tax_inr")}, {n("net_back_inr")} back (profit {n("net_profit_inr")}, {signed(dep.net_profit_pct)})</>}.</>,
        dep?.affordable === false && <span className="text-warn-text">Exceeds your wallet balance.</span>,
        !dep && i.money && <>Put in {inr(i.money.put_in_inr)}, charges {inr(i.money.total_charges_inr)}, at target {inr(i.money.at_target_profit_inr, 0, true)} net, at stop {inr(i.money.at_stop_loss_inr)}.</>,
        i.keep_it && <>Or keep it: {inr(i.keep_it.amount_inr)} in a liquid fund for {i.keep_it.days} days, about {inr(i.keep_it.after_tax_inr, 0, true)} after tax.</>,
        i.alloc_flag,
        life?.past?.track_record && <>Past: {life.past.track_record}</>,
        life?.past?.drawdown_behaviour && <>Has fallen: {life.past.drawdown_behaviour}</>,
        life?.present?.valuation_read && <>Now: {life.present.valuation_read}</>,
        life?.present?.balance_sheet && <>Books: {life.present.balance_sheet}</>,
        life?.present?.flags_addressed && <>Flags: {life.present.flags_addressed}</>,
        life?.future?.drivers && <>Ahead: {life.future.drivers}</>,
        life?.future?.what_must_go_right && <>Must go right: {life.future.what_must_go_right}</>,
        life?.future?.what_would_break_it && <>Breaks if: {life.future.what_would_break_it}</>,
        life?.future?.three_year_view && <>3 year view: {life.future.three_year_view}</>,
        life?.data_gap && <span className="text-warn-text">{life.data_gap}</span>,
        i.swap_suggestion && <>Swap: {i.swap_suggestion}</>,
        i.governor_flag && <span className="text-warn-text">{i.governor_flag}</span>,
        i.section === "short" && <span className="text-loss-text">Intraday short: square off by 15:20 IST the same day. High risk.</span>,
        i.catalysts && <>Catalysts: {i.catalysts}</>,
        i.risks && <>Risks: {i.risks}</>,
        i.sentiment && <>Sentiment: {i.sentiment}</>,
        i.off_groww ? "Not on Groww: execute on your crypto exchange." : i.verify_on_groww && "US name: confirm availability on Groww first.",
      ].filter(Boolean)} />
    </div>
  );
}

function IdeaList({ r }: { r: Report }) {
  const { select } = useSelection();
  return (
    <>
      {r.ideas?.map((i) => (
        <IdeaRow key={i.ticker} idea={i} onOpen={() => select("idea", i.ticker)}><IdeaDetails i={i} /></IdeaRow>
      ))}
      {!!r.near_misses?.length && (
        <>
          <h2 className="text-title1">Your call</h2>
          <p className="text-callout text-label-2">The system would not take these. Not endorsed, tracked as paper calls.</p>
          {r.near_misses.map((i) => <IdeaRow key={i.ticker} idea={i} onOpen={() => select("idea", i.ticker)} />)}
        </>
      )}
    </>
  );
}

function Ipo({ ipo }: { ipo: Blocks["ipo"] }) {
  const rows: IpoEntry[] = ipo?.ipos ?? [];
  return (
    <Block title="IPO watch" when={rows.length || ipo?.auto_released?.length}>
      {ipo?.max_application_inr && <p className="text-footnote text-label-2">IPO budget {inr(ipo.max_application_inr)} per application.</p>}
      {!!ipo?.auto_released?.length && <p className="text-callout">Budget freed automatically: {ipo.auto_released.map((a) => a.name).join(", ")}. Send /ipo released if that is wrong.</p>}
      {rows.map((i) => (
        <div key={i.name} className="border-separator flex flex-col gap-2 border-t pt-3">
          <h3 className="text-headline">{i.name} <StatusPill status={i.verdict_final?.startsWith("APPLY") ? "ok" : i.verdict_final === "AVOID" ? "blocked" : "capped"}>{i.verdict_final ?? i.verdict}</StatusPill></h3>
          <Facts rows={[
            ["Price band", i.price_band_low == null ? null : `${inr(i.price_band_low)} to ${inr(i.price_band_high)}`], ["Lot size", number(i.lot_size, 0)],
            ["Lot cost", inr(i.lot_cost_inr)], ["Of your book", pct(i.pct_of_your_portfolio, false)], ["Closes", day(i.close_date)], ["Funds blocked", inr(i.funds_blocked_inr)],
          ]} />
          <Lines items={[
            i.affordability_reason,
            i.gmp != null && <>GMP {inr(i.gmp, 2)} (source: {or(i.gmp_source)}). Unofficial, unregulated and often manipulated; never a target.</>,
            i.red_flags && <>Red flags: {i.red_flags}</>,
            i.thesis,
            ...(i.data_problems ?? []).map((p) => `Data check: ${p}`),
          ].filter(Boolean)} />
        </div>
      ))}
    </Block>
  );
}

function IntlBlock({ intl }: { intl?: Blocks["intl"] }) {
  const routes = intl?.routes ?? [];
  return (
    <Block title="Global diversification" when={routes}>
      <p className="text-footnote text-label-2">Modelled on {inr(intl?.amount_modelled_inr)}, {pct(intl?.planned_allocation_pct, false)} of your capital.</p>
      <Lines items={[
        ...routes.map((r) => r.affordable
          ? <>{r.route === intl?.recommended_route && <StatusPill status="ok">recommended</StatusPill>} {r.route}: first year {inr(r.total_first_year_inr)} ({pct(r.total_first_year_pct, false)}){r.premium_risk_inr ? `, including ${inr(r.premium_risk_inr)} premium risk` : ""}</>
          : <>{r.route}: out of reach at your size (minimum {inr(r.min_investment_inr)})</>),
        ...(intl?.etf_premiums ?? []).map((p) => <>{tk(p.ticker)} premium to NAV: {p.premium_pct == null ? p.verdict : pct(p.premium_pct)}</>),
        intl?.premium_blocked && "A premium is a potential loss, not a fee.",
        "Verify a fund is accepting subscriptions before planning.",
      ].filter(Boolean)} />
    </Block>
  );
}

function ComplianceBlock({ c }: { c?: Blocks["compliance"] }) {
  const s = c?.status;
  return (
    <Block title="Foreign asset compliance" when={s?.holds_foreign_assets}>
      <p className="text-callout">Schedule FA is required: {String(s?.foreign_position_count)} foreign holding(s). File on ITR-2 or ITR-3.</p>
      <Facts rows={[
        ["Reporting window", s?.reporting_period as string], ["Aggregate peak", inr(s?.aggregate_peak_inr as number)],
        ["ITR due", day(s?.itr_due_date as string)], ["LRS headroom", usd(s?.lrs_headroom_usd as number, 0)],
      ]} />
      <Lines items={(c?.schedule_fa?.holdings ?? []).map((h) => <>{tk(h.ticker)} initial {inr(h.initial_value_inr as number)}, peak {inr(h.peak_value_inr as number)}, closing {inr(h.closing_value_inr as number)}</>)} />
      <p className="text-footnote text-label-2">Figures are approximate; filing needs SBI TT rates. Not tax advice.</p>
    </Block>
  );
}

function Watchlist({ r }: { r: Report }) {
  return (
    <Block title="Watchlist" when={r.watchlist}>
      <Lines items={(r.watchlist ?? []).slice(0, 5).map((w) => <>{tk(w.ticker)} {w.note}</>)} />
    </Block>
  );
}

function India({ r, b }: { r: Report; b: Blocks }) {
  const g = r.governor;
  const balances = Object.entries(r.wallet?.balances ?? {});
  return (
    <>
      <CapitalLine b={b} />
      <Tile title="Regime"><p className="prose-width">{or(r.regime)}</p></Tile>
      <World rows={r.world} b={b} />
      <ExitAlerts r={r} />
      {g && (g.open_count ?? 0) >= (g.cap ?? 99) && (
        <Banner kind="warn">{g.open_count} open calls against a cap of {g.cap}: {r.ideas?.length ? "new ideas include swap suggestions; prefer replacing over adding." : "exits first, no new slots."}</Banner>
      )}
      <Notices b={b} />
      {b.news_blind && <Banner kind="warn">News feeds returned nothing today; treat conviction with extra caution.</Banner>}
      {!!b.cheap_etfs?.length && (
        <Banner>Global window open: {b.cheap_etfs.map((p) => `${p.ticker} at ${pct(p.premium_pct)} to NAV`).join(", ")}.</Banner>
      )}
      <Block title="Wallet" when={balances}><Facts rows={balances.map(([c, v]) => [c, cash(v, c)])} /></Block>
      <Holdings title="Your holdings" rows={r.holdings_review} />
      {r.portfolio_note && <Banner>{r.portfolio_note}</Banner>}
      <Results r={r} market="india" />
      <Block title="Rebalance" when={b.rebalance}><Lines items={(b.rebalance ?? []).map((x) => x.line)} /></Block>
      <WhyNoIdeas r={r} b={b} />
      {(r.no_trade_day || !r.ideas?.length) && <Banner>No high-conviction setups today. Staying out is a position.</Banner>}
      <IdeaList r={r} />
      <Ipo ipo={b.ipo} />
      <Watchlist r={r} />
    </>
  );
}

function Us({ r, b }: { r: Report; b: Blocks }) {
  return (
    <>
      {!!b.us_session?.early_close && <Banner>Early close today (13:00 ET): short session.</Banner>}
      <CapitalLine b={b} />
      <Notices b={b} />
      <Tile title="US tape"><p className="prose-width">{or(r.us_regime)}</p></Tile>
      <World rows={r.world} b={b} />
      <Block title="Today" when={r.macro_today}><p className="prose-width">{r.macro_today}</p></Block>
      {r.india_regime_note && <p className="text-callout text-label-2">{r.india_regime_note}</p>}
      <ExitAlerts r={r} />
      <Holdings title="Your US holdings" rows={r.holdings_review} />
      <Results r={r} market="us" />
      <WhyNoIdeas r={r} b={b} us />
      {!r.ideas?.length && <Banner>No US setup worth the FX round trip tonight.</Banner>}
      <IdeaList r={r} />
      <IntlBlock intl={b.intl} />
      <ComplianceBlock c={b.compliance} />
      <Watchlist r={r} />
      <p className="text-footnote text-label-2">US orders execute on INDmoney (LRS). Foreign holdings require Schedule FA disclosure in your ITR. Long-term needs 730 days, and the Rs 1.25 lakh equity allowance does not apply.</p>
    </>
  );
}

function Weekly({ wa, sc, b }: { wa: any; sc: any; b: Blocks }) {
  const pf = sc?.portfolio;
  const att = b.attribution;
  const ft = att?.follow_through;
  const et = att?.entry_timing;
  const risk = b.risk;
  const fw = sc?.funnel_week;
  const cs = sc?.chart_shadow;
  const bs = sc?.breadth_shadow;
  const dd = wa?.deep_dive;
  const stats = (s: any): [string, ReactNode][] => [
    ["Closed", s?.closed], ["Won", s?.wins], ["Lost", s?.losses], ["Hit rate", pct(s?.hit_rate_pct, false)],
    ["Expectancy (R)", number(s?.expectancy_r)],
  ];
  return (
    <>
      <Notices b={b} />
      <Block title="Your portfolio" when={pf}>
        <Facts rows={[
          ["Positions", pf?.position_count], ["Invested", inr(pf?.invested_total)], ["Value", inr(pf?.market_value_total)],
          ["Unrealised", inr(pf?.unrealized_total, 0, true)], ["Unrealised %", signed(pf?.unrealized_pct)],
          ["Realised to date", inr(pf?.realized?.realized_pnl, 0, true)], ["Winners", pf?.winners], ["Losers", pf?.losers],
          ["Best", pf?.biggest_winner], ["Worst", pf?.biggest_loser],
        ]} />
        <Lines items={[
          ...Object.entries(pf?.segments ?? {}).map(([k, s]: [string, any]) => <>{k}: {signed(s.unrealized_pct)} ({inr(s.unrealized_amt, 0, true)}) on {s.positions} positions</>),
          ...(pf?.unresolved ?? []).map((u: string) => <span className="text-loss-text">{u} is valued at cost: no price feed. Fix with /alias.</span>),
          (pf?.concentration_top_pct ?? 0) > 25 && <>Concentration: the largest position is {pct(pf.concentration_top_pct, false)} of the portfolio.</>,
          ...(pf?.tax_opportunities ?? []).slice(0, 3).map((t: any) => <>{tk(t.ticker)}: {t.days} days to long-term while {signed(t.unrealized_pct)} up.</>),
          ...(pf?.near_stop ?? []).slice(0, 4).map((n: any) => <>{tk(n.ticker)} only {pct(n.pct_above_stop, false)} above its stop {number(n.stop)}.</>),
        ].filter(Boolean)} />
      </Block>
      <Block title="Risk x-ray" when={risk?.position_count}>
        {risk?.coverage_warning && <Banner kind="warn">Incomplete: no price for {(risk.excluded_tickers ?? []).join(", ")}.</Banner>}
        <Facts rows={[
          ["Effective bets", number(risk?.effective_bets)], ["Positions", risk?.position_count], ["Volatility a year", pct(risk?.annualised_vol_pct, false)],
          ["Bad day (95% VaR)", pct(risk?.var95_daily_pct)], ["Worst day in a year", pct(risk?.worst_day_1y_pct)],
        ]} />
        <Lines items={[
          ...(risk?.risk_contribution ?? []).filter((x: any) => x.risk_vs_weight > 1.25).slice(0, 3).map((x: any) => <>{tk(x.ticker)}: {pct(x.weight_pct, false)} of capital but {pct(x.risk_pct, false)} of risk.</>),
          ...(risk?.correlated_pairs ?? []).slice(0, 2).map((p: any) => <>{p.a} and {p.b} correlation {number(p.corr)}: one bet, not two.</>),
          ...(risk?.scenarios ?? []).slice(0, 2).map((s: any) => <>{s.scenario}: {signed(s.portfolio_pct)} ({inr(s.portfolio_amt, 0, true)})</>),
        ]} />
      </Block>
      <Block title="Attribution" when={ft?.followed?.count || ft?.self_picked?.count}>
        <Lines items={[
          <>Following system calls: {pct(ft?.follow_rate_by_value_pct, false)} of your money.</>,
          ...([["From system calls", ft?.followed], ["Your own picks", ft?.self_picked]] as [string, any][]).filter(([, g]) => g?.count)
            .map(([label, g]) => <>{label}: {inr(g.invested_inr)}, {inr(g.pnl_inr, 0, true)} ({or(signed(g.return_pct))})</>),
          et?.available ? <>Entry timing over {et.calls_measured} calls: {pct(et.pct_red_on_day1, false)} red on day one, average day one {signed(et.avg_day1_pct)}. Average worst drawdown {signed(et.avg_mae_pct)} against best run-up {signed(et.avg_mfe_pct)}.</> : <>Entry timing is unavailable: {et?.reason ?? "no data"}</>,
          et?.by_epoch?.verdict,
        ].filter(Boolean)} />
      </Block>
      <Block title="Why the portfolio is where it is" when={b.diagnose_summary}><Lines items={b.diagnose_summary ?? []} /></Block>
      <Block title="Your call ideas, tracked" when={sc?.near_misses?.near_miss?.calls && sc?.near_misses?.verdict}>
        <p className="text-callout">{sc?.near_misses?.verdict}</p>
      </Block>
      <Block title="Day one red by regime state" when={Object.keys(et?.by_regime_state ?? {})}>
        <Lines items={Object.entries(et?.by_regime_state ?? {}).map(([k, s]: [string, any]) => <>{k}: {pct(s.pct_red_on_day1, false)} over {s.calls_measured} call(s){s.calls_measured < 20 && " (sample small)"}</>)} />
      </Block>
      <Block title="Value book (against NIFTY 50)" when={sc?.value_book}>
        <Lines items={[
          ...(sc?.value_alerts ?? []).map((a: any) => <span className="text-warn-text">{a.line}</span>),
          ...(sc?.value_book ?? []).map((v: any) => <>{tk(v.ticker)} part {v.tranche} (filled {day(v.fill_date)}): {or(signed(v.return_pct))} against NIFTY {or(signed(v.nifty_pct))}</>),
        ]} />
      </Block>
      <IntlBlock intl={b.intl} />
      <ComplianceBlock c={b.compliance} />
      <Block title="Idea funnel" when={fw}>
        <Facts rows={[["Trading days", fw?.days], ["Screened", fw?.screened], ["Considered", fw?.considered], ["Proposed", fw?.proposed], ["Published", fw?.published], ["Of them value", fw?.published_value]]} />
        <Lines items={[
          ...Object.entries(fw?.rejected_by_stage ?? {}).slice(0, 4).map(([k, n]) => <>Claude said no, {b.stage_labels[k] ?? k}: {String(n)}</>),
          ...Object.entries(fw?.dropped_by_gate ?? {}).slice(0, 4).map(([k, n]) => <>Filters removed, {b.gate_labels[k] ?? k}: {String(n)}</>),
          b.funnel_verdict && <>Verdict: {b.funnel_verdict}</>,
        ].filter(Boolean)} />
      </Block>
      <Block title="Shadow checks (recorded only)" when={cs || bs}>
        <Lines items={[
          cs && <>Chart checks: would block {cs.would_block.n} closed (hit {or(pct(cs.would_block.hit_rate_pct, false))}), others {cs.would_pass.n} (hit {or(pct(cs.would_pass.hit_rate_pct, false))}).</>,
          cs?.recommendation,
          bs && <>Breadth regime disagreed with the live regime on {bs.days} day(s).</>,
          ...(bs?.rows ?? []).slice(-3).map((r: any) => <>{day(r.date)}: live {r.live}, shadow {r.shadow}, NIFTY next 10 sessions {or(signed(r.next_return_pct))}</>),
        ].filter(Boolean)} />
      </Block>
      <Block title="Signal performance (paper tracked)" when={sc}>
        <Facts rows={[["Published", sc?.published_this_week], ["Expired untriggered", sc?.expired_untriggered], ...stats(sc), ["Average win", signed(sc?.avg_win_pct)], ["Average loss", signed(sc?.avg_loss_pct)], ["Fast stop-outs", sc?.fast_stopouts]]} />
        <Lines items={(sc?.integrity_warnings ?? []).map((w: string) => <span className="text-loss-text">Scorecard integrity: {w}</span>)} />
      </Block>
      <Block title={`Current ruleset ${sc?.epoch ?? ""}`} when={sc?.epoch_stats}>
        <Facts rows={stats(sc?.epoch_stats)} />
        <h3 className="text-caption text-label-2">Closed in the last 28 days</h3>
        <Facts rows={stats(sc?.rolling_28d)} />
        <h3 className="text-caption text-label-2">All time, including retired rules</h3>
        <Facts rows={stats(sc?.alltime_stats)} />
      </Block>
      <Block title="Post-earnings setup" when={sc?.by_setup?.post_earnings?.closed}>
        <Facts rows={[["Closed", sc?.by_setup?.post_earnings?.closed], ["Won", sc?.by_setup?.post_earnings?.wins], ["Hit rate", pct(sc?.by_setup?.post_earnings?.hit_rate_pct, false)], ["Average R", number(sc?.by_setup?.post_earnings?.avg_r)]]} />
      </Block>
      <Block title="Performance by market" when={sc?.segments}>
        {Object.entries(sc?.segments ?? {}).map(([name, s]: [string, any]) => {
          const bench = sc.benchmarks?.find((x: any) => x.segment === name);
          return (
            <div key={name} className="border-separator border-t pt-2">
              <h3 className="text-headline">{name}</h3>
              <Facts rows={[["Model, week", signed(s.model_week_pct)], ["Model, inception", signed(s.model_inception_pct)],
                [`${bench?.name ?? "Benchmark"}, week`, signed(bench?.week_pct)], ["Benchmark, inception", signed(bench?.inception_pct)],
                ...stats(s), ["Open", s.open]]} />
            </div>
          );
        })}
      </Block>
      <Block title="US closed calls by section" when={Object.keys(sc?.us_by_section?.sections ?? {})}>
        <Lines items={[...Object.entries(sc?.us_by_section?.sections ?? {}).map(([k, s]: [string, any]) => <>{k}: {s.closed} closed, {pct(s.hit_rate_pct, false)} won, average {signed(s.avg_return_pct)}</>), sc?.us_by_section?.recommendation].filter(Boolean)} />
      </Block>
      <Block title="Verdict" when={sc}>
        <p className="text-callout">Combined model: {signed(sc?.model_week_pct)} this week, {signed(sc?.model_inception_pct)} since {day(sc?.inception)}.</p>
        <p className="text-callout">Health: {or(b.health_verdict)}</p>
        {sc?.value_summary?.names > 0 && <p className="text-callout">Value book: {sc.value_summary.names} name(s), {sc.value_summary.tranches_filled} tranche(s) filled, average {or(signed(sc.value_summary.avg_return_pct))} against NIFTY {or(signed(sc.value_summary.avg_nifty_pct))}. Judged against the index, not a hit rate.</p>}
        {sc?.worst_call && <p className="text-callout">Worst call: {sc.worst_call.ticker} {signed(sc.worst_call.pct)} (published {day(sc.worst_call.pub_date)}).</p>}
      </Block>
      <Block title="Open positions" when={sc?.open_positions}>
        <Lines items={(sc?.open_positions ?? []).map((p: any) => <>{tk(p.ticker)} {p.status}: entry {number(p.entry)}, now {or(number(p.last))} {signed(p.unrealized_pct)}, stop {or(number(p.stop))}, target {or(number(p.target))}</>)} />
      </Block>
      <Holdings title="Your positions, week verdicts" rows={wa?.portfolio_review} />
      <Block title={`Deep dive: ${dd?.ticker ?? ""}`} when={dd?.ticker}>
        <Lines items={[
          dd?.why_this_one, dd?.past && <>Past: {dd.past}</>, dd?.present && <>Present: {dd.present}</>, dd?.future && <>Future: {dd.future}</>,
          dd?.what_must_go_right && <>Must go right: {dd.what_must_go_right}</>, dd?.sell_condition && <>Sell if: {dd.sell_condition}</>,
          <>Verdict: {or(dd?.verdict)} (confidence {or(dd?.confidence)})</>, dd?.sources && <>Sources: {dd.sources}</>,
        ].filter(Boolean)} />
      </Block>
      <Block title="Themes" when={wa?.portfolio_theme || wa?.opportunity_theme || wa?.theme}>
        <Lines items={[wa?.portfolio_theme && <>For money deployed: {wa.portfolio_theme}</>, wa?.opportunity_theme && <>For new opportunities: {wa.opportunity_theme}</>, wa?.theme && <>Theme: {wa.theme}</>, wa?.open_positions_note].filter(Boolean)} />
      </Block>
      <World rows={wa?.world} b={b} />
      <Block title="Central banks and data" when={b.events_ahead?.events}>
        <Lines items={(b.events_ahead?.events ?? []).slice(0, 8).map((e) => <>{day(e.date)}: {e.event} <span className="text-label-2">{e.region}</span></>)} />
        {b.events_ahead?.stale && <Banner kind="warn">calendar/global_events.yaml needs its yearly update.</Banner>}
      </Block>
      <Block title="Week ahead" when={wa?.calendar || wa?.levels}>
        <Lines items={[
          ...(wa?.calendar ?? []).slice(0, 8).map((e: any) => <>{e.day}: {e.event} <span className="text-label-2">{e.market}{e.holding && ", you hold"}</span></>),
          ...(wa?.levels ?? []).map((l: any) => <>{l.index}: support {number(l.support)}, resistance {number(l.resistance)}. {l.bias}</>),
        ]} />
      </Block>
    </>
  );
}

export function Reports() {
  const { kind: raw } = useParams();
  const kind: Kind = raw === "us" || raw === "weekly" ? raw : "india";
  const navigate = useNavigate();
  const [date, setDate] = useParam("date", "");
  const query = useReport(kind, date || null);
  const envelope = query.data;
  return (
    <>
      <Toolbar title="Reports" envelope={envelope}>
        <SegmentedControl label="Report" value={kind} onChange={(k) => navigate(`/reports/${k}`)}
          options={[{ value: "india", label: "India" }, { value: "us", label: "US" }, { value: "weekly", label: "Weekly" }]} />
        <Select bare label="Report date" value={date} onChange={setDate}
          options={[{ value: "", label: "Latest" }, ...(envelope?.archive_dates ?? []).map((d) => ({ value: d, label: day(d) ?? d }))]} />
      </Toolbar>
      <Page>
        <Load query={query} what="The report" command={kind === "us" ? "bash scripts/run_us.sh --force" : kind === "weekly" ? "bash scripts/run_weekly.sh" : "bash scripts/run_daily.sh --force"}>
          {(d, env) => (
            <>
              <p className="text-title2">{kind === "weekly" ? `Week ending ${day(d.scorecard?.week_ending) ?? "unknown"}` : (day(d.report.date) ?? "Undated report")}</p>
              {d.blocks.archived && <p className="text-footnote text-label-2">Archived copy: blocks that were not saved that day are left out.</p>}
              {kind === "india" && <India r={d.report} b={d.blocks} />}
              {kind === "us" && <Us r={d.report} b={d.blocks} />}
              {kind === "weekly" && <Weekly wa={d.report} sc={d.scorecard} b={d.blocks} />}
              <Sources envelopes={[env]} />
            </>
          )}
        </Load>
        <p className="text-footnote text-label-2">Research automation, not SEBI-registered advice.</p>
      </Page>
    </>
  );
}
