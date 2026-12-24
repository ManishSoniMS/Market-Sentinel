import { inr, number, pct } from "../lib/format";
import { useAttribution, useScorecard } from "../lib/queries";
import { Load, Page, Sources, Tile } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import type { ScoreGroup } from "../types/screens";
import { BarList } from "../ui/BarList";
import { EmptyState } from "../ui/EmptyState";
import { StatusPill } from "../ui/StatusPill";
import { Facts } from "./shared";

const MARKET: Record<string, string> = { india: "India", us: "US", crypto: "Crypto" };

function Group({ g }: { g: ScoreGroup }) {
  const title = `${MARKET[g.market] ?? g.market}, ruleset ${g.epoch}${g.current ? " (current)" : ""}`;
  return (
    <Tile title={title}>
      <Facts rows={[
        ["Calls", number(g.calls, 0)], ["Closed", number(g.closed, 0)], ["Hit rate", pct(g.hit_rate_pct, false)],
        ["Average return", pct(g.avg_return_pct)], ["Expectancy (R)", number(g.expectancy_r)],
      ]} />
      {g.closed > 0
        ? <BarList label={`R distribution, ${title}`} rows={g.r_distribution.map((b) => ({ label: b.label, value: b.count, text: String(b.count) }))} />
        : <p className="text-footnote text-label-2">No closed call yet.</p>}
    </Tile>
  );
}

function Attribution() {
  const query = useAttribution();
  return (
    <Load query={query} what="Attribution" command="bash scripts/run_weekly.sh">
      {(d: any) => {
        const ft = d.weekly?.follow_through;
        const t = d.weekly?.entry_timing;
        const split = d.diagnose;
        return (
          <div className="grid gap-4 md:grid-cols-2 md:[&>*:last-child]:col-span-2">
            <Tile title="Follow-through">
              {ft ? (
                <Facts rows={[
                  ["Followed calls", number(ft.followed?.count, 0)], ["Their return", pct(ft.followed?.return_pct)],
                  ["Own picks", number(ft.self_picked?.count, 0)], ["Their return ", pct(ft.self_picked?.return_pct)],
                  ["Follow rate", pct(ft.follow_rate_pct, false)],
                ]} />
              ) : <p className="text-footnote text-label-2">The weekly run writes this.</p>}
            </Tile>
            <Tile title="Entry timing (MAE)">
              {t?.available ? (
                <Facts rows={[
                  ["Calls measured", number(t.calls_measured, 0)], ["Average worst fall", pct(t.avg_mae_pct)],
                  ["Average best rise", pct(t.avg_mfe_pct)], ["Red on day one", pct(t.pct_red_on_day1, false)],
                  ["Came near the stop", pct(t.near_stop_pct, false)],
                ]} />
              ) : <p className="text-footnote text-label-2">No triggered call has been measured yet.</p>}
            </Tile>
            <Tile title="Profit and loss split">
              {split?.available ? (
                <Facts rows={[
                  ["Total", inr(split.total_pnl_inr, 0, true)], ["From the market", inr(split.market_part_inr, 0, true)],
                  ["From stock picking", inr(split.picks_part_inr, 0, true)],
                ]} />
              ) : <p className="text-footnote text-label-2">Needs holdings with prices.</p>}
              {d.summary?.map((line: string) => <p key={line} className="text-footnote">{line}</p>)}
            </Tile>
          </div>
        );
      }}
    </Load>
  );
}

export function Scorecard() {
  const query = useScorecard();
  return (
    <>
      <Toolbar title="Scorecard" envelope={query.data} />
      <Page>
        <p className="text-callout text-label-2">Each ruleset and each market is counted on its own. Nothing here is pooled.</p>
        <Load query={query} what="The scorecard" command="bash scripts/run_weekly.sh">
          {(d, envelope) => (
            <>
              {d.groups.length === 0 && <EmptyState title="No published call yet." command="bash scripts/run_daily.sh --force" />}
              <div className="grid gap-4 md:grid-cols-2">{d.groups.map((g) => <Group key={`${g.epoch}-${g.market}`} g={g} />)}</div>
              <Tile title="Invariants">
                {d.invariants ? (
                  <ul className="m-0 flex list-none flex-col gap-1 p-0">
                    {d.invariants.map((i) => (
                      <li key={i.name} className="text-callout flex flex-wrap items-center gap-2">
                        <StatusPill status={i.ok ? "ok" : "failed"}>{i.ok ? "pass" : "fail"}</StatusPill>
                        {i.name}{i.detail && <span className="text-loss-text">{i.detail}</span>}
                      </li>
                    ))}
                  </ul>
                ) : <p className="text-footnote text-label-2">Checked by the weekly run: bash scripts/run_weekly.sh</p>}
              </Tile>
              <Sources envelopes={[envelope]} advice />
            </>
          )}
        </Load>
        <Attribution />
      </Page>
    </>
  );
}
