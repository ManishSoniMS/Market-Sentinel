import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { post } from "../../lib/api";
import { buildCommand, fieldErrors, type Fields, type Verb } from "../../lib/commands";
import { inr, number, pct, price } from "../../lib/format";
import { useApp } from "../../shell/context";
import type { Reply } from "../../shell/TerminalSheet";
import { Banner } from "../../ui/Banner";
import { Button } from "../../ui/Button";
import { DateField } from "../../ui/DateField";
import { ErrorState } from "../../ui/ErrorState";
import { GroupedList } from "../../ui/GroupedList";
import { NumberField } from "../../ui/NumberField";
import { Select } from "../../ui/Select";
import { Sheet } from "../../ui/Sheet";
import { SkeletonBlock } from "../../ui/Skeleton";
import { TelegramText } from "../../ui/TelegramText";
import { TextField } from "../../ui/TextField";

export const TITLES: Record<Verb, string> = {
  buy: "Register buy", sell: "Register sale", deposit: "Deposit cash", withdraw: "Withdraw cash",
  fx: "USD/INR rate", alias: "Price alias", price: "Manual price",
};

function useDebounced(value: string, ms: number) {
  const [out, setOut] = useState(value);
  useEffect(() => {
    const t = window.setTimeout(() => setOut(value), ms);
    return () => window.clearTimeout(t);
  }, [value, ms]);
  return out;
}

export function LedgerSheet({ verb, initial = {}, onClose }: { verb: Verb; initial?: Fields; onClose: () => void }) {
  const app = useApp();
  const client = useQueryClient();
  const [fields, setFields] = useState<Fields>(initial);
  const [touched, setTouched] = useState<Record<string, boolean>>({});
  const [sending, setSending] = useState(false);
  const [reply, setReply] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  const errors = fieldErrors(verb, fields);
  const valid = Object.keys(errors).length === 0;
  const command = buildCommand(verb, fields);
  const previews = verb === "buy" || verb === "sell";
  const body = previews && valid
    ? JSON.stringify({ ticker: fields.ticker, qty: fields.qty, price: fields.price, purpose: fields.purpose || undefined })
    : "";
  const settled = useDebounced(body, 300);
  const plan = useQuery({
    queryKey: ["plan", verb, settled],
    queryFn: () => post<{ plan: any }>(`/api/plan/${verb}`, JSON.parse(settled)),
    enabled: previews && !!settled,
    retry: false,
  });
  const preview = settled === body && plan.data ? plan.data.plan : null;

  const blocked =
    app.writeBlock ??
    (!valid ? "Fill in the form first." : null) ??
    (previews && !preview ? "Waiting for the preview from Python." : null) ??
    (verb === "sell" && preview && preview.enough_held === false ? "You do not hold this many." : null);

  async function send(event: FormEvent) {
    event.preventDefault();
    if (blocked || sending) return;
    setSending(true);
    setFailure(null);
    try {
      const r = await post<Reply>("/api/command", { text: command });
      setReply(r.html);
      app.notify(`Sent ${command}`);
      void client.invalidateQueries({ queryKey: ["api"] });
    } catch (e) {
      setFailure((e as Error).message);
    } finally {
      setSending(false);
    }
  }

  const bind = (key: keyof Fields) => ({
    value: fields[key] ?? "",
    onChange: (v: string) => {
      setFields((f) => ({ ...f, [key]: v }));
      setTouched((t) => ({ ...t, [key]: true }));
    },
    error: touched[key] ? errors[key] : undefined,
  });
  const currency = (
    <Select label="Currency" value={fields.currency ?? "INR"} onChange={(v) => setFields((f) => ({ ...f, currency: v }))}
      options={[{ value: "INR", label: "Rupees" }, { value: "USD", label: "US dollars" }]} />
  );

  if (reply !== null) {
    return (
      <Sheet title={TITLES[verb]} onClose={onClose}>
        <Banner kind="info">Sent. The reply from Python says what happened.</Banner>
        <div aria-live="polite"><TelegramText html={reply} className="text-callout" /></div>
        <div className="flex justify-end"><Button variant="primary" data-autofocus onClick={onClose}>Done</Button></div>
      </Sheet>
    );
  }
  return (
    <Sheet title={TITLES[verb]} onClose={onClose}>
      <form onSubmit={send} className="flex flex-col gap-3">
        {["buy", "sell", "alias", "price"].includes(verb) && <TextField label="Ticker" {...bind("ticker")} />}
        {previews && (
          <div className="grid grid-cols-2 gap-3">
            <NumberField label="Quantity" {...bind("qty")} />
            <NumberField label="Price per unit" {...bind("price")} />
          </div>
        )}
        {verb === "buy" && (
          <Select label="Purpose" value={fields.purpose ?? ""} onChange={(v) => setFields((f) => ({ ...f, purpose: v }))}
            options={[{ value: "", label: "Default (trade)" }, ...["trade", "invest", "crypto", "ipo"].map((p) => ({ value: p, label: p }))]} />
        )}
        {previews && <DateField label="Date" helper="Leave empty for today." {...bind("date")} />}
        {(verb === "deposit" || verb === "withdraw") && (
          <>
            <NumberField label="Amount" {...bind("amount")} />
            {currency}
          </>
        )}
        {verb === "fx" && <TextField label="Rate" helper="A number, off for live spot, or empty to show the current rate." {...bind("rate")} />}
        {verb === "alias" && <TextField label="Price source symbol" helper="For example TATASILV.NS" {...bind("symbol")} />}
        {verb === "price" && <NumberField label="Price" {...bind("price")} />}

        {previews && (
          <div aria-live="polite">
            {plan.isFetching && <SkeletonBlock rows={3} />}
            {plan.isError && settled === body && <ErrorState what="The preview" error={plan.error} onRetry={() => void plan.refetch()} />}
            {preview && <PlanPreview verb={verb} plan={preview} dated={!!fields.date} />}
          </div>
        )}
        {failure && <p role="alert" className="text-callout text-loss-text">{failure}</p>}

        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" busy={sending} disabledReason={blocked}>Register</Button>
        </div>
        <p className="text-footnote text-label-2">
          Same as Telegram: <code data-testid="command" className="font-mono">{command}</code>
        </p>
      </form>
    </Sheet>
  );
}

function PlanPreview({ verb, plan, dated }: { verb: Verb; plan: any; dated: boolean }) {
  const note = dated ? "The preview uses today's rates and holding periods, not the date entered." : null;
  if (verb === "buy") {
    return (
      <>
        <GroupedList title="Preview from Python" rows={[
          ["You spend", inr(plan.you_spend_inr, 2)],
          ["Fees", `${inr(plan.fees?.total, 2) ?? ""} (${pct(plan.fee_pct, false, 2) ?? ""})`],
          ["Invested", inr(plan.actually_invested_inr, 2)],
          ["Quantity", number(plan.quantity, 4)],
          ["Breakeven price", price(plan.breakeven_price, plan.currency)],
          ["Wallet now", inr(plan.cash_available_inr, 2)],
          ["Wallet check", plan.affordable === false ? `short by ${inr(plan.shortfall_inr)}` : plan.affordable ? "enough" : null, "the wallet has no balance"],
        ]} />
        {plan.note && <p className="text-footnote text-label-2 mt-1">{plan.note}</p>}
        {note && <p className="text-footnote text-warn-text mt-1">{note}</p>}
      </>
    );
  }
  return (
    <>
      <GroupedList title="Preview from Python" rows={[
        ["Gross proceeds", inr(plan.gross_proceeds_inr, 2)],
        ["Fees", inr(plan.fees?.total, 2)],
        ["Tax on this sale", inr(plan.tax?.marginal_tax_inr, 2)],
        ["Back to wallet", inr(plan.net_to_wallet_inr, 2)],
        ["Held now", number(plan.holding_qty, 4)],
      ]} />
      {note && <p className="text-footnote text-warn-text mt-1">{note}</p>}
    </>
  );
}
