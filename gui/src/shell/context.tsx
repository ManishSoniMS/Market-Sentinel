import { createContext, useCallback, useContext } from "react";
import { useSearchParams } from "react-router";
import type { Fields, Verb } from "../lib/commands";

export const READER_REASON =
  "This device is a reader. Trades, cash and voids are off here; register them on the writer device or by Telegram.";

export interface App {
  /** Why writes are off, or null on the writer. Unknown counts as off. */
  writeBlock: string | null;
  openForm: (verb: Verb, fields?: Fields) => void;
  runTerminal: (command: string) => void;
  openPalette: () => void;
  toggleInspector: () => void;
  notify: (message: string) => void;
}

export const AppContext = createContext<App>({
  writeBlock: READER_REASON,
  openForm: () => {},
  runTerminal: () => {},
  openPalette: () => {},
  toggleInspector: () => {},
  notify: () => {},
});
export const useApp = () => useContext(AppContext);

export type Kind = "idea" | "call" | "holding" | "entry" | "ipo";

/** The selection lives in the URL, so the back button closes the inspector. */
export function useSelection() {
  const [params, setParams] = useSearchParams();
  const raw = params.get("sel");
  const [kind, id] = raw ? [raw.slice(0, raw.indexOf(":")) as Kind, raw.slice(raw.indexOf(":") + 1)] : [null, null];
  const select = useCallback(
    (k: Kind | null, value?: string) =>
      setParams((old) => {
        const next = new URLSearchParams(old);
        if (k) next.set("sel", `${k}:${value}`);
        else next.delete("sel");
        return next;
      }),
    [setParams],
  );
  return { kind, id, select, selected: raw };
}

export function useParam(name: string, fallback: string): [string, (v: string) => void] {
  const [params, setParams] = useSearchParams();
  const set = (value: string) =>
    setParams(
      (old) => {
        const next = new URLSearchParams(old);
        if (value === fallback) next.delete(name);
        else next.set(name, value);
        return next;
      },
      { replace: true },
    );
  return [params.get(name) ?? fallback, set];
}
