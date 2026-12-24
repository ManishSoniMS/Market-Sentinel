/* The exact text Telegram would receive. Forms check shape only; Python
   decides whether the order makes sense. */
export type Verb = "buy" | "sell" | "deposit" | "withdraw" | "fx" | "alias" | "price";
export type Fields = Partial<Record<"ticker" | "qty" | "price" | "purpose" | "date" | "amount" | "currency" | "rate" | "symbol", string>>;

const TICKER = /^[A-Za-z0-9&.-]{1,20}$/;
const NUMBER = /^\d+(\.\d+)?$/;
const DATE = /^\d{4}-\d{2}-\d{2}$/;

export function buildCommand(verb: Verb, f: Fields): string {
  const t = (f.ticker ?? "").trim().toUpperCase();
  const v = (s?: string) => (s ?? "").trim();
  const words: Record<Verb, string[]> = {
    buy: [t, v(f.qty), v(f.price), v(f.purpose), v(f.date)],
    sell: [t, v(f.qty), v(f.price), v(f.date)],
    deposit: [v(f.amount), f.currency === "USD" ? "usd" : ""],
    withdraw: [v(f.amount), f.currency === "USD" ? "usd" : ""],
    fx: [v(f.rate)],
    alias: [t, v(f.symbol).toUpperCase()],
    price: [t, v(f.price)],
  };
  return [`/${verb}`, ...words[verb].filter(Boolean)].join(" ");
}

export function fieldErrors(verb: Verb, f: Fields): Fields {
  const out: Fields = {};
  const need = (key: keyof Fields, re: RegExp, message: string) => {
    if (!re.test((f[key] ?? "").trim())) out[key] = message;
  };
  if (["buy", "sell", "alias", "price"].includes(verb)) need("ticker", TICKER, "A ticker, such as RELIANCE");
  if (verb === "buy" || verb === "sell") need("qty", NUMBER, "A number above zero");
  if (["buy", "sell", "price"].includes(verb)) need("price", NUMBER, "A number above zero");
  if (verb === "deposit" || verb === "withdraw") need("amount", NUMBER, "A number above zero");
  if (verb === "alias") need("symbol", TICKER, "The symbol the price source uses");
  if (verb === "fx" && f.rate && f.rate.trim() !== "off") need("rate", NUMBER, "A rate, off, or empty");
  if (f.date) need("date", DATE, "YYYY-MM-DD");
  for (const key of ["qty", "price", "amount"] as const) if (!out[key] && f[key]?.trim() === "0") out[key] = "A number above zero";
  return out;
}

/** "buy RELIANCE 12 1418 invest" typed into the palette. */
export function parseVerb(input: string): { verb: Verb; fields: Fields } | null {
  const [head, ...rest] = input.trim().replace(/^\//, "").split(/\s+/);
  const verb = head?.toLowerCase() as Verb;
  if (verb === "buy" || verb === "sell") {
    const fields: Fields = { ticker: rest[0]?.toUpperCase(), qty: rest[1], price: rest[2] };
    for (const word of rest.slice(3)) {
      if (DATE.test(word)) fields.date = word;
      else if (verb === "buy") fields.purpose = word.toLowerCase();
    }
    return { verb, fields };
  }
  if (verb === "deposit" || verb === "withdraw")
    return { verb, fields: { amount: rest[0], currency: rest[1]?.toLowerCase() === "usd" ? "USD" : "INR" } };
  if (verb === "fx") return { verb, fields: { rate: rest[0] } };
  if (verb === "alias") return { verb, fields: { ticker: rest[0]?.toUpperCase(), symbol: rest[1] } };
  if (verb === "price") return { verb, fields: { ticker: rest[0]?.toUpperCase(), price: rest[1] } };
  return null;
}
