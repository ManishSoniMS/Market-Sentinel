import { useState } from "react";
import { cash, day, number, price } from "../lib/format";
import { useLedger } from "../lib/queries";
import { useApp, useParam, useSelection } from "../shell/context";
import { Load, Page, Sources } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import type { LedgerEntry } from "../types/api";
import { Button } from "../ui/Button";
import { or } from "../ui/Dash";
import { EmptyState } from "../ui/EmptyState";
import { SegmentedControl } from "../ui/SegmentedControl";
import { Table } from "../ui/Table";
import { TextField } from "../ui/TextField";
import { UndoAlert, useWrite, VoidAlert } from "./forms/EntryActions";

const VIEWS = [
  { value: "all", label: "All" }, { value: "trades", label: "Trades" }, { value: "cash", label: "Cash" },
  { value: "ipo", label: "IPO" }, { value: "voided", label: "Voided" },
];

export function Ledger() {
  const app = useApp();
  const [view, setView] = useParam("view", "all");
  const [search, setSearch] = useState("");
  const [voiding, setVoiding] = useState<string | null>(null);
  const [undoing, setUndoing] = useState(false);
  const write = useWrite();
  const query = useLedger(view === "voided" ? "all" : view, view === "voided");
  const { select, kind, id } = useSelection();
  const forms = [
    ["Buy", "buy"], ["Sell", "sell"], ["Deposit", "deposit"], ["Withdraw", "withdraw"], ["FX", "fx"], ["Alias", "alias"], ["Price", "price"],
  ] as const;
  return (
    <>
      <Toolbar title="Ledger" envelope={query.data}>
        <SegmentedControl label="Entries" value={view} onChange={setView} options={VIEWS} />
      </Toolbar>
      <Page>
        <div role="toolbar" aria-label="Ledger actions" className="flex flex-wrap gap-2">
          {forms.map(([label, verb]) => (
            <Button key={verb} disabledReason={app.writeBlock} onClick={() => app.openForm(verb)}>{label}</Button>
          ))}
          <Button disabledReason={app.writeBlock} onClick={() => setUndoing(true)}>Undo</Button>
        </div>
        <Load query={query} what="The ledger" command="/buy RELIANCE 12 1418">
          {(d, envelope) => (
            <>
              <TextField label="Search entries" type="search" data-search value={search} onChange={setSearch} />
              <Table<LedgerEntry>
                label="Ledger entries"
                rows={d.entries.filter((e) => `${e.id} ${e.ticker ?? e.name ?? ""} ${e.date}`.toLowerCase().includes(search.toLowerCase()))}
                rowKey={(e) => e.id}
                selected={kind === "entry" ? id : null}
                onOpen={(e) => select("entry", e.id)}
                actions={(e) => [
                  { label: "Show details", run: () => select("entry", e.id) },
                  e.voided
                    ? { label: "Restore", disabledReason: app.writeBlock, run: () => void write.run(`Restore ${e.id}`, "/api/ledger/restore", { id: e.id }) }
                    : { label: "Void", destructive: true, disabledReason: app.writeBlock, run: () => setVoiding(e.id) },
                ]}
                empty={<EmptyState title={view === "voided" ? "No voided entries." : "No entries here yet."} command={view === "voided" ? undefined : "/buy RELIANCE 12 1418"} />}
                columns={[
                  { key: "id", header: "Id", sort: (e) => e.id, render: (e) => <span className="font-mono">{e.id}</span> },
                  { key: "date", header: "Date", sort: (e) => e.date, render: (e) => or(day(e.date)) },
                  { key: "kind", header: "Kind", sort: (e) => e.kind, render: (e) => e.side ?? (e.kind === "cash" ? `cash, ${e.type?.toLowerCase()}` : e.kind) },
                  { key: "ticker", header: "Ticker", sort: (e) => e.ticker ?? e.name, render: (e) => <span className="font-mono">{or(e.ticker ?? e.name, "no ticker")}</span> },
                  { key: "qty", header: "Qty", numeric: true, render: (e) => or(number(e.qty, 4), "not a trade") },
                  { key: "price", header: "Price", numeric: true, render: (e) => or(price(e.price, e.currency), "not a trade") },
                  { key: "amount", header: "Amount", numeric: true, sort: (e) => e.value ?? e.amount, render: (e) => or(cash(e.value ?? e.amount, e.currency, 2)) },
                  { key: "linked", header: "Linked", render: (e) => <span className="font-mono">{or(e.linked_id, "no linked entry")}</span> },
                  { key: "voided", header: "Voided", render: (e) => (e.voided ? "voided" : or(null, "not voided")) },
                ]}
              />
              <Sources envelopes={[envelope]} />
            </>
          )}
        </Load>
      </Page>
      {voiding && (
        <VoidAlert id={voiding} busy={write.busy} onClose={() => setVoiding(null)}
          onConfirm={() => void write.run(`Void ${voiding}`, "/api/ledger/void", { id: voiding, confirm: true }).then(() => setVoiding(null))} />
      )}
      {undoing && <UndoAlert busy={write.busy} onClose={() => setUndoing(false)} onConfirm={() => void write.run("Undo", "/api/ledger/undo", {}).then(() => setUndoing(false))} />}
      {write.sheet}
    </>
  );
}
