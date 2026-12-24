import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent, type KeyboardEvent } from "react";
import { post } from "../lib/api";
import { useHelp, usePortfolio } from "../lib/queries";
import { useSelection } from "../shell/context";
import { Load, Page, Sources } from "../shell/Screen";
import { ChartImage, type Reply } from "../shell/TerminalSheet";
import { Toolbar } from "../shell/Toolbar";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { control } from "../ui/Field";
import { TelegramText } from "../ui/TelegramText";

interface Entry { n: number; command: string; reply?: Reply; error?: string }

/* Kept in memory only: it lasts for this session and never touches disk. */
let session: Entry[] = [];
export const resetTerminal = () => { session = []; };

export const normalise = (text: string) => `/${text.trim().replace(/^\//, "")}`;
const codeOf = (command: string) => command.slice(1).split(/\s+/)[0].toLowerCase();
const CHIPS = ["des", "fa", "gp", "hp", "rv", "n", "ern", "dvd"];

export function Terminal() {
  const help = useHelp(true);
  const client = useQueryClient();
  const { select, kind, id } = useSelection();
  const held = usePortfolio().data?.data?.positions ?? [];
  const [log, setLog] = useState<Entry[]>(session);
  const [text, setText] = useState("");
  const [back, setBack] = useState(0); // how far up the history
  const [busy, setBusy] = useState(false);
  const codes = help.data?.data?.terminal_codes ?? [];
  const ask = help.data?.data?.ask;
  const ticker = (kind === "idea" || kind === "holding") && id ? id : held[0]?.ticker;
  const isAsk = text.trim() !== "" && codeOf(normalise(text)) === "ask";
  const askBlock = !isAsk || !ask ? null : !ask.enabled
    ? "/ask is off: terminal.ask_enabled is false in config."
    : ask.left < 1 ? `/ask limit reached: ${ask.used} of ${ask.limit} today.` : null;

  const show = (entries: Entry[]) => { session = entries; setLog(entries); };
  const run = async (raw: string) => {
    if (!raw.trim() || busy) return;
    const command = normalise(raw);
    const entry: Entry = { n: session.length + 1, command };
    show([...session, entry]);
    setText("");
    setBack(0);
    setBusy(true);
    try {
      entry.reply = await post<Reply>("/api/command", { text: command });
    } catch (e) {
      entry.error = (e as Error).message;
    }
    show([...session]);
    setBusy(false);
    if (codeOf(command) === "ask") void client.invalidateQueries({ queryKey: ["api", "/api/help"] });
  };

  const onKey = (e: KeyboardEvent) => {
    if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      e.preventDefault();
      const next = Math.max(0, Math.min(session.length, back + (e.key === "ArrowUp" ? 1 : -1)));
      setBack(next);
      setText(next ? session[session.length - next].command.slice(1) : "");
    } else if (e.key === "Tab" && !e.shiftKey && text && !text.includes(" ")) {
      const hit = codes.find((c) => c.startsWith(text.replace(/^\//, "").toLowerCase()) && c !== text);
      if (!hit) return;
      e.preventDefault();
      setText(`${hit} `);
    }
  };

  return (
    <>
      <Toolbar title="Terminal" />
      <Page>
        <Load query={help} what="The Terminal">
          {() => (
            <>
              <div role="log" aria-live="polite" aria-label="Terminal replies" className="flex flex-col gap-3">
                {log.length === 0 && <p className="text-callout text-label-2">Type a code and press Enter: {codes.join(" ")}. Up and Down walk the history, Tab completes a code.</p>}
                {log.map((e) => (
                  <article key={e.n} aria-label={e.command} className="bg-content rounded-panel flex flex-col gap-2 p-3">
                    <h2 className="text-headline font-mono">{e.command}</h2>
                    {e.error && <p className="text-callout text-loss-text">{e.error}</p>}
                    {e.reply && <TelegramText html={e.reply.html} className="text-callout" />}
                    {e.reply?.photo && (
                      <>
                        <ChartImage name={e.reply.photo} />
                        {e.reply.ticker && <span><Button variant="plain" onClick={() => select("idea", e.reply!.ticker!)}>Open as live chart</Button></span>}
                      </>
                    )}
                    {!e.reply && !e.error && <p className="text-footnote text-label-2">Running.</p>}
                  </article>
                ))}
              </div>
              {ask && isAsk && !askBlock && (
                <Banner kind="warn">/ask uses Claude Pro usage ({ask.model}). {ask.left} of {ask.limit} left today.</Banner>
              )}
              {askBlock && <Banner kind="warn">{askBlock}</Banner>}
              <form onSubmit={(e: FormEvent) => { e.preventDefault(); if (!askBlock) void run(text); }} className="flex items-center gap-2">
                <input aria-label="Terminal command" data-search value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKey}
                  list="terminal-codes" autoComplete="off" spellCheck={false} placeholder="des TCS" className={`${control} font-mono`} />
                <datalist id="terminal-codes">{codes.map((c) => <option key={c} value={c} />)}</datalist>
                <Button type="submit" variant="primary" busy={busy} disabledReason={askBlock}>Run</Button>
              </form>
              {ticker && (
                <div role="group" aria-label={`Quick picks for ${ticker}`} className="flex flex-wrap items-center gap-2">
                  <span className="text-footnote text-label-2 font-mono">{ticker}</span>
                  {CHIPS.filter((c) => codes.includes(c)).map((c) => (
                    <Button key={c} small onClick={() => void run(`${c} ${ticker}`)}>{c}</Button>
                  ))}
                </div>
              )}
              <Sources envelopes={[help.data]} advice />
            </>
          )}
        </Load>
      </Page>
    </>
  );
}
