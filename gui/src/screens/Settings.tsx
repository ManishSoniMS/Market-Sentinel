import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { post } from "../lib/api";
import { applyDensity, applyMotion, read, write } from "../lib/prefs";
import { useConfig, useStatus } from "../lib/queries";
import { useApp } from "../shell/context";
import { Load, Page, Sources, Tile } from "../shell/Screen";
import { ThemeSelect } from "../shell/Sidebar";
import { Toolbar } from "../shell/Toolbar";
import type { Config, ConfigKey } from "../types/screens";
import { Button } from "../ui/Button";
import { GroupedList } from "../ui/GroupedList";
import { NumberField } from "../ui/NumberField";
import { Sheet } from "../ui/Sheet";
import { StatusPill } from "../ui/StatusPill";
import { Table } from "../ui/Table";
import { TextField } from "../ui/TextField";
import { Toggle } from "../ui/Toggle";

export const show = (v: unknown) => (v === null || v === undefined ? "not set" : typeof v === "object" ? JSON.stringify(v) : String(v));

/** Shape only; Python checks the type again before writing. */
export function typeError(type: string, raw: string): string | undefined {
  const v = raw.trim();
  if (type === "int") return /^-?\d+$/.test(v) ? undefined : "A whole number";
  if (type === "float") return v !== "" && Number.isFinite(Number(v)) ? undefined : "A number";
  if (type === "list") {
    try {
      return Array.isArray(JSON.parse(v)) ? undefined : "A list, such as [1, 2]";
    } catch {
      return "A list, such as [1, 2]";
    }
  }
  return undefined;
}

interface Pending { key: string; value: string | boolean; diff: string; note: string }

function Value({ k, onPreview }: { k: ConfigKey; onPreview: (key: string, value: string | boolean) => Promise<string | null> }) {
  const initial = typeof k.value === "object" && k.value !== null ? JSON.stringify(k.value) : show(k.value === null ? "" : k.value);
  const [text, setText] = useState(initial);
  const [on, setOn] = useState(k.value === true);
  const [error, setError] = useState<string>();
  const save = async (e: FormEvent) => {
    e.preventDefault();
    const bad = k.type === "bool" ? undefined : typeError(k.type, text);
    setError(bad);
    if (!bad) setError((await onPreview(k.key, k.type === "bool" ? on : text.trim())) ?? undefined);
  };
  const helper = `Default ${show(k.default)}. ${k.source === "local" ? "Overridden in config.local.yaml." : "Using the default."}`;
  const field = { label: k.key, value: text, onChange: setText, helper, error };
  return (
    <form onSubmit={save} className="flex flex-wrap items-end gap-2 py-1" noValidate>
      <div className="min-w-0 flex-1">
        {k.type === "bool" ? (
          <div className="flex flex-col gap-1">
            <Toggle label={k.key} checked={on} onChange={setOn} />
            <p className="text-footnote text-label-2">{helper}</p>
            {error && <p className="text-footnote text-loss-text">{error}</p>}
          </div>
        ) : k.type === "int" || k.type === "float" ? <NumberField {...field} /> : <TextField {...field} />}
      </div>
      <Button type="submit" aria-label={`Save ${k.key}`}>Save</Button>
    </form>
  );
}

function YourValues({ keys }: { keys: ConfigKey[] }) {
  const app = useApp();
  const client = useQueryClient();
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const preview = async (key: string, value: string | boolean) => {
    try {
      const r = await post<{ diff: string; note: string }>("/api/config/local", { key, value, preview: true });
      setPending({ key, value, diff: r.diff, note: r.note });
      return null;
    } catch (e) {
      return (e as Error).message;
    }
  };
  const save = async () => {
    setBusy(true);
    try {
      await post("/api/config/local", { key: pending!.key, value: pending!.value });
      app.notify(`${pending!.key} saved.`);
      void client.invalidateQueries({ queryKey: ["api"] });
      setPending(null);
    } catch (e) {
      app.notify((e as Error).message);
    }
    setBusy(false);
  };
  return (
    <Tile title="Your values">
      <p className="text-footnote text-label-2">Saving rewrites config.local.yaml: comments in it are lost. The previous file is kept as config.local.yaml.bak.</p>
      <div className="divide-separator divide-y">
        {keys.filter((k) => k.editable).map((k) => <Value key={`${k.key}:${show(k.value)}`} k={k} onPreview={preview} />)}
      </div>
      {pending && (
        <Sheet title={`Save ${pending.key}?`} onClose={() => setPending(null)}>
          <pre tabIndex={0} className="bg-grouped rounded-panel text-footnote m-0 max-h-72 overflow-auto p-3 font-mono">{pending.diff || "No change to the file."}</pre>
          <p className="text-footnote text-label-2">config.local.yaml is rewritten and comments in it are lost.</p>
          <div className="flex justify-end gap-2">
            <Button data-autofocus onClick={() => setPending(null)}>Cancel</Button>
            <Button variant="primary" busy={busy} onClick={() => void save()}>Write the file</Button>
          </div>
        </Sheet>
      )}
    </Tile>
  );
}

function AllConfig({ config }: { config: Config }) {
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const q = search.toLowerCase();
  const rows = config.keys.filter((k) => `${k.key} ${show(k.value)}`.toLowerCase().includes(q));
  const section = config.sections.find((s) => s.anchor === open);
  return (
    <Tile title="All config">
      <TextField label="Search the config" type="search" data-search value={search} onChange={setSearch} />
      <Table<ConfigKey>
        label="Every config key"
        rows={rows}
        rowKey={(k) => k.key}
        columns={[
          { key: "key", header: "Key", sort: (k) => k.key, render: (k) => (k.anchor
            ? <button type="button" className="text-accent-text font-mono whitespace-nowrap" title="Show its section of docs/reference.md" onClick={() => setOpen(k.anchor)}>{k.key}</button>
            : <span className="font-mono whitespace-nowrap">{k.key}</span>) },
          { key: "value", header: "Value", render: (k) => <span className="font-mono block max-w-64 truncate" title={show(k.value)}>{show(k.value)}</span> },
          { key: "source", header: "Source", sort: (k) => k.source, render: (k) => k.source },
          { key: "type", header: "Type", sort: (k) => k.type, render: (k) => k.type },
        ]}
      />
      {section && (
        <Sheet title={section.title} onClose={() => setOpen(null)} width={720}>
          <p className="text-footnote text-label-2">From docs/reference.md#{section.anchor}</p>
          <pre tabIndex={0} className="text-footnote m-0 max-h-[60dvh] overflow-auto font-mono whitespace-pre-wrap">{section.text}</pre>
          <div className="flex justify-end"><Button data-autofocus onClick={() => setOpen(null)}>Close</Button></div>
        </Sheet>
      )}
    </Tile>
  );
}

function Appearance() {
  const [reduce, setReduce] = useState(read("motion") === "reduce");
  const [compact, setCompact] = useState(read("density") === "compact");
  return (
    <Tile title="Appearance">
      <div className="flex flex-wrap items-center gap-4">
        <ThemeSelect />
        <Toggle label="Reduce motion" checked={reduce} onChange={(v) => { setReduce(v); write("motion", v ? "reduce" : "system"); applyMotion(v); }} />
        <Toggle label="Compact density" checked={compact} onChange={(v) => { setCompact(v); write("density", v ? "compact" : "regular"); applyDensity(v); }} />
      </div>
    </Tile>
  );
}

export function Settings() {
  const query = useConfig();
  const status = useStatus().data?.data;
  return (
    <>
      <Toolbar title="Settings" envelope={query.data} />
      <Page>
        <Appearance />
        <Load query={query} what="Config">
          {(d, envelope) => (
            <>
              <YourValues keys={d.keys} />
              <AllConfig config={d} />
              <Sources envelopes={[envelope]} />
            </>
          )}
        </Load>
        <GroupedList title="About" rows={[
          ["Version", status?.version], ["Commit", status?.commit], ["Build hash", status?.about?.build_hash?.slice(0, 12)],
          ["Server PID", status?.about?.pid], ["Token file", status?.about?.token_path],
        ]} />
        <p className="text-footnote text-label-2 flex items-center gap-2"><StatusPill status="ok">local only</StatusPill>{status?.about?.disclaimer}</p>
      </Page>
    </>
  );
}
