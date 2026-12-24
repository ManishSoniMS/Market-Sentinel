import { day, inr } from "../lib/format";
import { useIpo } from "../lib/queries";
import { useSelection } from "../shell/context";
import { Load, Page, Sources, Tile } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import type { IpoView } from "../types/screens";
import { or } from "../ui/Dash";
import { EmptyState } from "../ui/EmptyState";
import { Table } from "../ui/Table";
import { IpoActions } from "./forms/IpoActions";
import { band, DocPill, VerdictPill } from "./ipo-shared";

export function Ipos() {
  const query = useIpo();
  const { select, kind, id } = useSelection();
  return (
    <>
      <Toolbar title="IPOs" envelope={query.data} />
      <Page>
        <Load query={query} what="IPOs" command="python3 scripts/ipo.py calendar">
          {(d, envelope) => (
            <>
              <IpoActions ipos={d.ipos} />
              <Table<IpoView>
                label="Live and upcoming IPOs"
                rows={d.ipos}
                rowKey={(i) => i.name}
                selected={kind === "ipo" ? id : null}
                onOpen={(i) => select("ipo", i.name)}
                empty={<EmptyState title="No mainboard IPO is live or upcoming." command="python3 scripts/ipo.py calendar" />}
                columns={[
                  { key: "name", header: "Name", sort: (i) => i.name, render: (i) => <span className="font-semibold">{i.name}</span> },
                  { key: "open", header: "Opens", sort: (i) => i.open_date, render: (i) => or(day(i.open_date)) },
                  { key: "close", header: "Closes", sort: (i) => i.close_date, render: (i) => or(day(i.close_date)) },
                  { key: "band", header: "Price band", numeric: true, render: (i) => or(band(i)) },
                  { key: "lot", header: "Lot cost", numeric: true, sort: (i) => i.lot_cost_inr, render: (i) => or(inr(i.lot_cost_inr)) },
                  { key: "fit", header: "Budget fit", render: (i) => <span title={i.budget_reason ?? undefined} className="text-footnote">{or(i.budget_fit)}</span> },
                  { key: "verdict", header: "Verdict", sort: (i) => i.verdict, render: (i) => <VerdictPill ipo={i} /> },
                  { key: "doc", header: "Offer document", render: (i) => <DocPill ipo={i} /> },
                ]}
              />
              <Tile title="Applications">
                <p className="text-callout text-label-2">
                  {inr(d.budget.blocked_inr)} blocked of the {inr(d.budget.max_application_inr)} application budget.
                </p>
                <Table
                  label="Open applications"
                  rows={d.open_applications}
                  rowKey={(a) => `${a.id ?? a.name}`}
                  empty={<EmptyState title="No application is open." />}
                  columns={[
                    { key: "name", header: "Name", render: (a) => a.name },
                    { key: "amt", header: "Blocked", numeric: true, render: (a) => or(inr(a.amount_blocked)) },
                    { key: "on", header: "Applied", render: (a) => or(day(a.applied_on)) },
                    { key: "by", header: "Released by", render: (a) => or(day(a.release_by)) },
                  ]}
                />
              </Tile>
              <Tile title="Past verdicts">
                <Table
                  label="Past IPO verdicts"
                  rows={d.gates}
                  rowKey={(g) => String(g.name)}
                  empty={<EmptyState title="No verdict is logged yet." command="bash scripts/run_daily.sh --force" />}
                  columns={[
                    { key: "date", header: "Logged", sort: (g) => String(g.logged_on ?? ""), render: (g) => or(day(g.logged_on as string)) },
                    { key: "name", header: "Name", sort: (g) => String(g.name), render: (g) => String(g.name) },
                    { key: "verdict", header: "Verdict", render: (g) => or(g.verdict_gated ?? g.verdict_final ?? g.verdict) },
                    { key: "analyst", header: "Analyst", render: (g) => or(g.verdict_analyst ?? g.verdict) },
                    { key: "doc", header: "Document", render: (g) => or((g.doc_check as { doc_status?: string } | undefined)?.doc_status?.replaceAll("_", " ")) },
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
