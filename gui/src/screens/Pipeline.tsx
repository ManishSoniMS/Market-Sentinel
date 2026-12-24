import { day, number } from "../lib/format";
import { usePipeline } from "../lib/queries";
import { useParam } from "../shell/context";
import { Load, Page, Sources, Tile } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import { Banner } from "../ui/Banner";
import { BarList } from "../ui/BarList";
import { or } from "../ui/Dash";
import { EmptyState } from "../ui/EmptyState";
import { Select } from "../ui/Select";
import { Sparkline } from "../ui/Sparkline";
import { StatusPill } from "../ui/StatusPill";
import { Table } from "../ui/Table";

export function Pipeline() {
  const [date, setDate] = useParam("date", "");
  const query = usePipeline(true, date || null);
  const dates = query.data?.archive_dates ?? [];
  return (
    <>
      <Toolbar title="Pipeline" envelope={query.data}>
        <Select bare label="Funnel date" value={date} onChange={setDate}
          options={[{ value: "", label: "Latest run" }, ...dates.map((d) => ({ value: d, label: day(d) ?? d }))]} />
      </Toolbar>
      <Page>
        <Load query={query} what="The pipeline" command="bash scripts/run_daily.sh --force">
          {(d, envelope) => (
            <>
              {d.lite_run && <Banner kind="warn">The last run was a lite run: it spent less Claude usage than a full one.</Banner>}
              <Tile title={`Funnel${d.funnel_view ? `, ${day(d.funnel_view.date)}` : ""}`}>
                {d.funnel_view ? (
                  <>
                    <p className="text-footnote text-label-2">Regime {d.funnel_view.regime}, cause {d.funnel_view.cause}.</p>
                    <BarList label="Funnel stages" rows={d.funnel_view.stages.map((s) => ({ label: s.label, value: s.count, text: number(s.count, 0) ?? "0" }))} />
                    {d.funnel_view.pre_gate_groups.map((g) => (
                      <details key={g.reason} className="text-callout">
                        <summary>Pre-gate removed {g.tickers.length}: {g.reason}</summary>
                        <ul className="text-footnote m-0 pl-4">{g.tickers.map((t) => <li key={t.ticker}><span className="font-mono">{t.ticker}</span>: {t.why}</li>)}</ul>
                      </details>
                    ))}
                    {Object.keys(d.funnel_view.rejected_by_stage).length > 0 && (
                      <p className="text-footnote text-label-2">Analyst rejections: {Object.entries(d.funnel_view.rejected_by_stage).map(([k, v]) => `${k} ${v}`).join(", ")}.</p>
                    )}
                  </>
                ) : <EmptyState title={date ? "No funnel was recorded for that date." : "No funnel recorded yet."} command={date ? undefined : "bash scripts/run_daily.sh --force"} />}
              </Tile>
              {d.history && (
                <Tile title="Last 60 days">
                  <div className="grid grid-cols-2 gap-3 md:grid-cols-3">
                    {d.history.map((h) => (
                      <div key={h.key} className="flex flex-col gap-1">
                        <span className="text-caption text-label-2">{h.label}: {number(h.latest, 0)} latest</span>
                        <Sparkline values={h.values} label={`${h.label} over ${h.values.length} runs`} />
                      </div>
                    ))}
                  </div>
                </Tile>
              )}
              <Tile title="Active lessons">
                <Table
                  label="Active lessons"
                  rows={d.lessons?.check.rows ?? []}
                  rowKey={(l) => l.id}
                  empty={<EmptyState title="No lessons file yet. The weekly run writes it." command="bash scripts/run_weekly.sh" />}
                  columns={[
                    { key: "id", header: "Id", render: (l) => <span className="font-mono">{l.id}</span> },
                    { key: "date", header: "Date", sort: (l) => l.date, render: (l) => or(day(l.date), "undated") },
                    { key: "scope", header: "Scope", render: (l) => (l.scoped ? l.states.join(", ") : "all regimes") },
                    { key: "stale", header: "State", render: (l) => <StatusPill status={l.stale ? "stale" : "ok"}>{l.stale ? `stale, ${l.age_days} days` : "current"}</StatusPill> },
                    { key: "text", header: "Lesson", render: (l) => <span className="text-footnote">{l.text}</span> },
                  ]}
                />
              </Tile>
              <Tile title="Analyst brief, as the analyst saw it">
                {d.brief ? (
                  <pre className="text-footnote m-0 max-h-96 overflow-auto font-mono whitespace-pre-wrap" tabIndex={0}>
                    {[
                      `as of ${d.brief.as_of ?? "?"}`,
                      d.brief.nse_line && `NSE: ${d.brief.nse_line}`,
                      ...(d.brief.chart_lines ?? []).map((l) => `CHART ${l}`),
                      d.brief.world != null && `World: ${JSON.stringify(d.brief.world, null, 1)}`,
                    ].filter(Boolean).join("\n")}
                  </pre>
                ) : <EmptyState title="No brief written yet." command="bash scripts/run_daily.sh --force" />}
              </Tile>
              <Sources envelopes={[envelope]} />
            </>
          )}
        </Load>
      </Page>
    </>
  );
}
