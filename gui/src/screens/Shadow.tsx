import { day, number, pct } from "../lib/format";
import { useShadow } from "../lib/queries";
import { Load, Page, Sources, Tile } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import type { Gated, Shadow as Data } from "../types/screens";
import { Banner } from "../ui/Banner";
import { or } from "../ui/Dash";
import { EmptyState } from "../ui/EmptyState";
import { Table } from "../ui/Table";

function Group({ g }: { g: Gated }) {
  if (g.note) return <span className="text-footnote text-label-2">{g.note}</span>;
  return <span className="tnum">{number(g.n, 0)} calls, hit rate {pct(g.hit_rate_pct, false)}, average {pct(g.avg_return_pct)}</span>;
}

/** Return after each disagreement, around a zero line. Positions only. */
function DotPlot({ rows }: { rows: Data["breadth_shadow"]["rows"] }) {
  const points = rows.filter((r) => r.next_return_pct != null);
  if (!points.length) return null;
  const top = Math.max(1, ...points.map((r) => Math.abs(r.next_return_pct!)));
  return (
    <svg viewBox="0 0 300 100" className="h-32 w-full" role="img" aria-label="NIFTY return over the next 10 sessions after each disagreement. The values are in the table.">
      <line x1="0" x2="300" y1="50" y2="50" stroke="var(--separator)" />
      {points.map((r, i) => (
        <circle key={r.date} cx={((i + 0.5) / points.length) * 300} cy={50 - (r.next_return_pct! / top) * 45} r="3"
          fill={r.next_return_pct! >= 0 ? "var(--gain)" : "var(--loss)"}>
          <title>{`${day(r.date)}: ${pct(r.next_return_pct)}`}</title>
        </circle>
      ))}
    </svg>
  );
}

export function Shadow() {
  const query = useShadow();
  return (
    <>
      <Toolbar title="Shadow checks" envelope={query.data} />
      <Page>
        <Banner kind="info">Shadow features never change live calls. Promoting one is your decision and bumps the ruleset epoch.</Banner>
        <Load query={query} what="Shadow checks" command="bash scripts/run_daily.sh --force">
          {(d, envelope) => (
            <>
              <Tile title="Chart checks: all together">
                <p className="text-callout">Would block: <Group g={d.chart_shadow.would_block} /></p>
                <p className="text-callout">Would pass: <Group g={d.chart_shadow.would_pass} /></p>
                <p className="text-footnote text-label-2">{d.chart_shadow.recommendation}</p>
              </Tile>
              <Tile title="Chart checks: one at a time">
                <Table
                  label="Closed calls by chart check"
                  rows={d.checks}
                  rowKey={(c) => c.check}
                  empty={<EmptyState title={`No closed call carries a chart check yet. Rates appear at ${d.min_group} closed calls in a group.`} />}
                  columns={[
                    { key: "check", header: "Check", render: (c) => c.check.replaceAll("_", " ") },
                    { key: "block", header: "Would block", render: (c) => <Group g={c.would_block} /> },
                    { key: "pass", header: "Would pass", render: (c) => <Group g={c.would_pass} /> },
                  ]}
                />
              </Tile>
              <Tile title="Breadth regime: days it disagreed with the live regime">
                <DotPlot rows={d.breadth_shadow.rows} />
                <Table
                  label="Regime disagreements"
                  rows={d.breadth_shadow.rows}
                  rowKey={(r) => r.date}
                  empty={<EmptyState title="The shadow and live regimes have not disagreed on a recorded day." />}
                  columns={[
                    { key: "date", header: "Date", sort: (r) => r.date, render: (r) => or(day(r.date)) },
                    { key: "live", header: "Live regime", render: (r) => r.live },
                    { key: "shadow", header: "Breadth regime", render: (r) => r.shadow },
                    { key: "ret", header: "NIFTY, next 10 sessions", numeric: true, render: (r) => or(pct(r.next_return_pct), "10 sessions have not passed") },
                  ]}
                />
              </Tile>
              <Sources envelopes={[envelope]} />
            </>
          )}
        </Load>
      </Page>
    </>
  );
}
