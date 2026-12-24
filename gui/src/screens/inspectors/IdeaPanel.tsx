import { lazy, Suspense, useMemo, useState } from "react";
import { number, pct, price, inr } from "../../lib/format";
import { useIdea, usePrices } from "../../lib/queries";
import { useApp } from "../../shell/context";
import { Load, Sources } from "../../shell/Screen";
import type { IdeaDetail } from "../../types/api";
import { Button } from "../../ui/Button";
import { EmptyState } from "../../ui/EmptyState";
import { GroupedList } from "../../ui/GroupedList";
import type { PriceLine } from "../../ui/PriceChart";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { Skeleton } from "../../ui/Skeleton";
import { GatePill, levelsFacts, Facts } from "../shared";

const PriceChart = lazy(() => import("../../ui/PriceChart"));
type Range = "3m" | "6m" | "1y" | "2y";

export function chartLines(d: IdeaDetail | null | undefined): PriceLine[] {
  const idea = d?.idea ?? d?.near_miss?.idea ?? d?.near_miss;
  const out: PriceLine[] = [];
  for (const p of idea?.entry_zone ?? []) if (p) out.push({ price: p, title: "Entry", kind: "entry" });
  if (idea?.stop_loss) out.push({ price: idea.stop_loss, title: "Stop", kind: "stop" });
  if (idea?.target_1) out.push({ price: idea.target_1, title: "Target", kind: "target" });
  const near = [...(d?.chart?.support ?? []), ...(d?.chart?.resistance ?? [])]
    .sort((a, b) => Math.abs(a.atr_away ?? Infinity) - Math.abs(b.atr_away ?? Infinity))
    .slice(0, 3);
  for (const l of near) out.push({ price: l.price, title: `${l.touches}x`, kind: "level" });
  return out;
}

export function IdeaPanel({ ticker }: { ticker: string }) {
  const app = useApp();
  const [range, setRange] = useState<Range>("6m");
  const [fetchNet, setFetchNet] = useState(false);
  const detail = useIdea(ticker);
  const prices = usePrices(ticker, range, fetchNet);
  const data = detail.data?.data;
  const lines = useMemo(() => chartLines(data), [data]);

  return (
    <div className="flex flex-col gap-4">
      <SegmentedControl label="Chart range" value={range} onChange={setRange}
        options={(["3m", "6m", "1y", "2y"] as Range[]).map((r) => ({ value: r, label: r }))} />
      <Load query={prices} what="Prices">
        {(p) => (
          <Suspense fallback={<Skeleton className="h-64" />}>
            <PriceChart bars={p.bars} lines={lines} label={`Price chart for ${ticker}`} />
          </Suspense>
        )}
      </Load>
      {prices.data?.data === null && !fetchNet && <Button onClick={() => setFetchNet(true)}>Fetch prices from the network</Button>}

      <Load query={detail} what="The idea">
        {(d, envelope) => {
          const idea = d.idea ?? d.near_miss;
          const chart = d.chart;
          const life = d.dossier;
          return (
            <>
              {idea ? (
                <div className="flex flex-col gap-2">
                  <GatePill idea={idea} />
                  <Facts rows={levelsFacts(idea)} />
                  {idea.thesis && <p className="prose-width">{idea.thesis}</p>}
                  <Button variant="primary" disabledReason={app.writeBlock}
                    onClick={() => app.openForm("buy", { ticker: d.ticker, price: String(idea.entry_zone?.[1] ?? idea.current_price ?? "") })}>
                    Plan this buy
                  </Button>
                </div>
              ) : (
                <p className="text-callout text-label-2">Not in today's ideas or near misses.</p>
              )}
              {d.pre_gate && <GroupedList title="Pre-gate" rows={[[d.pre_gate.market, d.pre_gate.kept ? "kept" : d.pre_gate.why]]} />}
              {chart ? (
                <GroupedList title="Chart" rows={[
                  ["Trend", chart.trend], ["Setup", chart.setup], ["Close", number(chart.close)], ["ATR", number(chart.atr)],
                  ["RSI", number(chart.rsi, 1)], ["Room to resistance (ATR)", number(chart.room_to_resistance_atr)],
                  ["Extension (ATR)", number(chart.extension_atr)], ["Relative strength 20d", number(chart.rs20)],
                  ["Relative strength 60d", number(chart.rs60)], ["52 week position", number(chart.pos_52w)],
                  ["Volume balance", number(chart.volume_balance)], ["Breakout", chart.breakout ? "yes" : "no"],
                  ["Squeeze", chart.squeeze ? "yes" : "no"], ["Divergence", chart.divergence],
                  ...(chart.support ?? []).map((l, i): [string, string | null] => [`Support ${i + 1}`, `${number(l.price)} (${l.touches}x)`]),
                  ...(chart.resistance ?? []).map((l, i): [string, string | null] => [`Resistance ${i + 1}`, `${number(l.price)} (${l.touches}x)`]),
                ]} />
              ) : (
                <EmptyState title="No chart features for this ticker." command="python3 scripts/chart.py run" />
              )}
              {life && (
                <GroupedList title="Lifecycle dossier" rows={[
                  ["Sector", life.sector], ["Durability", life.durability?.score == null ? null : `${life.durability.grade ?? ""} ${life.durability.score}/100`],
                  ["Revenue CAGR", pct(life.past?.revenue_cagr_pct)], ["Profit CAGR", pct(life.past?.profit_cagr_pct)],
                  ["Worst drawdown", pct(life.past?.max_drawdown_pct)], ["P/E", number(life.present?.pe)],
                  ["Against own history", life.present?.vs_own_history], ["RoE", pct(life.present?.roe_pct, false)],
                  ["Dividend yield", pct(life.present?.dividend_yield_pct, false)],
                ]} />
              )}
              {d.research && (
                <GroupedList title="Research note">
                  <p className="text-callout prose-width">{d.research.summary}</p>
                  <ul className="text-footnote text-label-2 mt-2 mb-0 pl-4">
                    {d.research.key_facts?.map((f) => <li key={f}>{f}</li>)}
                  </ul>
                </GroupedList>
              )}
              {d.news.length > 0 && (
                <GroupedList title="News">
                  <ul className="m-0 flex list-none flex-col gap-2 p-0">
                    {d.news.map((n) => (
                      <li key={n.headline} className="text-callout">
                        {n.headline}
                        <span className="text-footnote text-label-2 block">
                          {n.links?.slice(0, 2).map((l) => (
                            <a key={l.url} href={/^https?:\/\//i.test(l.url) ? l.url : undefined} target="_blank" rel="noreferrer" className="mr-2">{l.source}</a>
                          ))}
                          {n.age_h != null && `${number(n.age_h, 0)}h ago`}
                        </span>
                      </li>
                    ))}
                  </ul>
                </GroupedList>
              )}
              {d.chart_shadow && (
                <GroupedList title="Shadow checks (recorded only)" rows={Object.entries(d.chart_shadow)
                  .filter(([k]) => !["id", "call_id", "ticker"].includes(k))
                  .map(([k, v]): [string, string | null] => [k.replaceAll("_", " "), v == null ? null : String(v)])} />
              )}
              {idea?.deployment && (
                <GroupedList title="If you put money in" rows={[
                  ["You spend", inr(idea.deployment.you_spend_inr as number)],
                  ["Breakeven", price(idea.deployment.breakeven_price as number, "INR")],
                  ["Back at target", inr(idea.deployment.net_back_inr as number)],
                ]} />
              )}
              <Sources envelopes={[envelope, prices.data]} advice />
            </>
          );
        }}
      </Load>
    </div>
  );
}
