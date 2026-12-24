import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import type { Fields, Verb } from "./lib/commands";
import { useStatus } from "./lib/queries";
import { AppRoutes } from "./routes";
import { LedgerSheet } from "./screens/forms/LedgerSheet";
import { AppPalette } from "./shell/CommandPalette";
import { AppContext, READER_REASON, useSelection, type App as AppValue } from "./shell/context";
import { Inspector } from "./shell/Inspector";
import { ReaderBanner } from "./shell/ReaderBanner";
import { ShortcutsSheet } from "./shell/ShortcutsSheet";
import { Sidebar } from "./shell/Sidebar";
import { TabBar } from "./shell/TabBar";
import { TerminalSheet } from "./shell/TerminalSheet";
import { Banner } from "./ui/Banner";

const GOTO: Record<string, string> = { t: "/", r: "/reports", p: "/portfolio", l: "/ledger", c: "/calls" };

export function App() {
  const navigate = useNavigate();
  const role = useStatus().data?.data?.role;
  const { kind } = useSelection();
  const [pinned, setPinned] = useState(false);
  const [palette, setPalette] = useState(false);
  const [shortcuts, setShortcuts] = useState(false);
  const [form, setForm] = useState<{ verb: Verb; fields?: Fields } | null>(null);
  const [terminal, setTerminal] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const g = useRef(0);
  const open = pinned || kind !== null;
  const { select } = useSelection();

  const toggleInspector = useCallback(() => {
    if (kind) {
      setPinned(false);
      select(null);
    } else setPinned((p) => !p);
  }, [kind, select]);

  const value = useMemo<AppValue>(() => ({
    writeBlock: role === "writer" ? null : role === "reader" ? READER_REASON : "Waiting for the device role from the server.",
    openForm: (verb, fields) => setForm({ verb, fields }),
    runTerminal: setTerminal,
    openPalette: () => setPalette(true),
    toggleInspector,
    notify: setToast,
  }), [role, toggleInspector]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((p) => !p);
        return;
      }
      if (mod && e.key.toLowerCase() === "i") {
        e.preventDefault();
        toggleInspector();
        return;
      }
      const target = e.target instanceof Element ? e.target : document.body;
      if (mod || e.altKey || target.closest("input,textarea,select,[role=dialog],[role=alertdialog]")) return;
      if (Date.now() - g.current < 1000 && GOTO[e.key]) {
        navigate(GOTO[e.key]);
        g.current = 0;
      } else if (e.key === "g") g.current = Date.now();
      else if (e.key === "?") setShortcuts(true);
      else if (e.key === "/") {
        const search = document.querySelector<HTMLInputElement>("[data-search]");
        if (!search) return;
        e.preventDefault();
        search.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate, toggleInspector]);

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 5000);
    return () => window.clearTimeout(t);
  }, [toast]);

  return (
    <AppContext.Provider value={value}>
      <div className="shell" data-inspector={open ? "open" : "closed"}>
        <Sidebar />
        <main className="bg-window min-w-0">
          {role === "reader" && <div className="px-4 pt-3 sm:px-6"><ReaderBanner /></div>}
          <AppRoutes />
        </main>
        {open && <Inspector onClose={() => setPinned(false)} />}
      </div>
      <TabBar />
      {palette && <AppPalette onClose={() => setPalette(false)} />}
      {shortcuts && <ShortcutsSheet onClose={() => setShortcuts(false)} />}
      {form && <LedgerSheet key={form.verb} verb={form.verb} initial={form.fields} onClose={() => setForm(null)} />}
      {terminal && <TerminalSheet command={terminal} onClose={() => setTerminal(null)} />}
      <div aria-live="polite" className="fixed right-4 bottom-20 z-50 max-w-sm md:bottom-4">
        {toast && <Banner kind="ok" onClose={() => setToast(null)}>{toast}</Banner>}
      </div>
    </AppContext.Provider>
  );
}
