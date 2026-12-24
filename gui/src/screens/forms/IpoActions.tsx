import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { post } from "../../lib/api";
import { useApp } from "../../shell/context";
import type { Reply } from "../../shell/TerminalSheet";
import type { IpoView } from "../../types/screens";
import { Button } from "../../ui/Button";
import { NumberField } from "../../ui/NumberField";
import { Sheet } from "../../ui/Sheet";
import { TelegramText } from "../../ui/TelegramText";
import { TextField } from "../../ui/TextField";

type Action = "applied" | "released" | "allotted" | "doc";
const LABEL: Record<Action, string> = {
  applied: "Record application", released: "Record release", allotted: "Record allotment", doc: "Supply document",
};
const NEEDS: Record<Action, string[]> = {
  applied: ["name", "amount"], released: ["name"], allotted: ["name", "qty", "price"], doc: ["name", "url"],
};
const POSITIVE = /^(?=.*[1-9])\d+(\.\d+)?$/;

export function ipoErrors(action: Action, f: Record<string, string>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const key of NEEDS[action]) {
    const v = (f[key] ?? "").trim();
    if (key === "url" && !/^https?:\/\/\S+$/i.test(v)) out.url = "A link starting http:// or https://";
    // /ipo applied, released and allotted split on spaces, as on Telegram
    else if (key === "name" && action !== "doc" && !/^\S+$/.test(v)) out.name = "One word, such as the first word of the company name";
    else if (key === "name" && !v) out.name = "The IPO name";
    else if (["amount", "qty", "price"].includes(key) && !POSITIVE.test(v)) out[key] = "A number above zero";
  }
  return out;
}

export const ipoCommand = (action: Action, f: Record<string, string>) =>
  `/ipo ${action} ${NEEDS[action].map((k) => (f[k] ?? "").trim()).join(" ")}`;

export function IpoActions({ ipos, initial }: { ipos: IpoView[]; initial?: string }) {
  const app = useApp();
  const [action, setAction] = useState<Action | null>(null);
  return (
    <div role="toolbar" aria-label="IPO actions" className="flex flex-wrap gap-2">
      {(Object.keys(LABEL) as Action[]).map((a) => (
        <Button key={a} disabledReason={app.writeBlock} onClick={() => setAction(a)}>{LABEL[a]}</Button>
      ))}
      {action && <IpoSheet action={action} name={initial ?? ipos[0]?.name ?? ""} onClose={() => setAction(null)} />}
    </div>
  );
}

function IpoSheet({ action, name, onClose }: { action: Action; name: string; onClose: () => void }) {
  const client = useQueryClient();
  const [fields, setFields] = useState<Record<string, string>>({ name: action === "doc" ? name : (name.split(/\s+/)[0] ?? "") });
  const [tried, setTried] = useState(false);
  const [busy, setBusy] = useState(false);
  const [reply, setReply] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const errors = ipoErrors(action, fields);
  const bind = (key: string) => ({
    value: fields[key] ?? "",
    error: tried ? errors[key] : undefined,
    onChange: (v: string) => setFields((f) => ({ ...f, [key]: v })),
  });
  const send = async (e: FormEvent) => {
    e.preventDefault();
    setTried(true);
    if (Object.keys(errors).length) return;
    setBusy(true);
    setFailure(null);
    try {
      const r = await post<Reply>("/api/command", { text: ipoCommand(action, fields) });
      setReply(r.html);
      void client.invalidateQueries({ queryKey: ["api"] });
    } catch (err) {
      setFailure((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Sheet title={LABEL[action]} onClose={onClose}>
      {reply !== null ? (
        <>
          <div aria-live="polite"><TelegramText html={reply} className="text-callout" /></div>
          <div className="flex justify-end"><Button variant="primary" data-autofocus onClick={onClose}>Done</Button></div>
        </>
      ) : (
        <form onSubmit={send} className="flex flex-col gap-3" noValidate>
          <TextField label="IPO name" {...bind("name")} />
          {action === "applied" && <NumberField label="Amount blocked (rupees)" {...bind("amount")} />}
          {action === "allotted" && <><NumberField label="Shares allotted" {...bind("qty")} /><NumberField label="Price per share" {...bind("price")} /></>}
          {action === "doc" && <TextField label="Offer document link" type="url" {...bind("url")} />}
          {failure && <p role="alert" className="text-callout text-loss-text">{failure}</p>}
          <div className="flex justify-end gap-2">
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" variant="primary" busy={busy}>{LABEL[action]}</Button>
          </div>
          <p className="text-footnote text-label-2">Same as Telegram: <code className="font-mono break-all">{ipoCommand(action, fields)}</code></p>
        </form>
      )}
    </Sheet>
  );
}
