import { useState } from "react";
import { useNavigate } from "react-router";
import { parseVerb } from "../lib/commands";
import { useHelp, usePipeline, usePortfolio, useReport } from "../lib/queries";
import { CommandPalette as Palette, type Command } from "../ui/CommandPalette";
import { useApp, useSelection } from "./context";
import { ALL } from "./nav";

/** Tickers in any shortlist shape: the pipeline owns that file. */
export function tickersIn(value: unknown, into: Set<string> = new Set(), depth = 0): Set<string> {
  if (depth > 4 || !value || typeof value !== "object") return into;
  if (!Array.isArray(value) && typeof (value as { ticker?: unknown }).ticker === "string") into.add((value as { ticker: string }).ticker);
  for (const child of Object.values(value)) tickersIn(child, into, depth + 1);
  return into;
}

export function AppPalette({ onClose }: { onClose: () => void }) {
  const app = useApp();
  const navigate = useNavigate();
  const { select } = useSelection();
  const [wanted, setWanted] = useState(false);
  const codes = useHelp(true).data?.data?.terminal_codes ?? [];
  const holdings = usePortfolio().data?.data?.positions ?? [];
  const shortlist = usePipeline(wanted).data?.data?.shortlist;
  const reports = [useReport("india").data?.data?.report, useReport("us").data?.data?.report];
  const tickers = tickersIn([holdings, shortlist, reports]);

  const items: Command[] = [
    ...ALL.map((n) => ({ id: `go${n.path}`, label: n.label, hint: "screen", run: () => navigate(n.path) })),
    ...[...tickers].map((t) => ({ id: `t-${t}`, label: t, hint: "ticker", run: () => select("idea", t) })),
  ];
  const typed = (query: string): Command[] => {
    const words = query.trim().split(/\s+/);
    const head = words[0]?.replace(/^\//, "").toLowerCase() ?? "";
    const verb = parseVerb(query);
    if (verb && words.length > 1) {
      return [{ id: "verb", label: `/${query.trim().replace(/^\//, "")}`, hint: app.writeBlock ? "writes are off" : "open the form", run: () => app.openForm(verb.verb, verb.fields) }];
    }
    if (codes.includes(head)) {
      return [{ id: "code", label: `/${query.trim().replace(/^\//, "")}`, hint: "Terminal", run: () => app.runTerminal(`/${query.trim().replace(/^\//, "")}`) }];
    }
    return [];
  };
  return <Palette items={items} typed={typed} onClose={onClose} onQuery={(q) => q && setWanted(true)} />;
}
