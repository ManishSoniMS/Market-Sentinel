/* gui-design.md section 10. Formatting only: nothing here adds, subtracts or
   scales a money value. Each function returns null for a missing value and the
   caller shows <Dash/>. */
export const MINUS = "\u2212";
type V = number | string | null | undefined;

function num(v: V): number | null {
  if (v === null || v === undefined || v === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}
const minus = (s: string) => s.replace(/-/g, MINUS);

function money(v: V, locale: string, symbol: string, dp: number, signed: boolean): string | null {
  const n = num(v);
  if (n === null) return null;
  const body = new Intl.NumberFormat(locale, {
    minimumFractionDigits: dp,
    maximumFractionDigits: dp,
  }).format(Math.abs(n));
  const sign = n < 0 ? MINUS : signed && n > 0 ? "+" : "";
  return `${sign}${symbol}${body}`;
}

export const inr = (v: V, dp = 0, signed = false) => money(v, "en-IN", "\u20b9", dp, signed);
export const usd = (v: V, dp = 2, signed = false) => money(v, "en-US", "$", dp, signed);
export const cash = (v: V, currency: string | null | undefined, dp?: number, signed = false) =>
  currency === "USD" ? usd(v, dp ?? 2, signed) : inr(v, dp ?? 0, signed);
/** A share price: always two decimals. */
export const price = (v: V, currency?: string | null) => cash(v, currency, 2);

export function number(v: V, maxDp = 2): string | null {
  const n = num(v);
  return n === null ? null : minus(new Intl.NumberFormat("en-IN", { maximumFractionDigits: maxDp }).format(n));
}

export function pct(v: V, signed = true, dp = 1): string | null {
  const n = num(v);
  if (n === null) return null;
  const sign = n < 0 ? MINUS : signed && n > 0 ? "+" : "";
  return `${sign}${Math.abs(n).toFixed(dp)}%`;
}

const IST = "Asia/Kolkata";
function parse(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  // a bare date is a calendar day, not midnight in the browser's zone
  const d = new Date(/^\d{4}-\d{2}-\d{2}$/.test(iso) ? `${iso}T12:00:00+05:30` : iso);
  return Number.isNaN(d.getTime()) ? null : d;
}
function parts(d: Date, zone: string): Record<string, string> {
  const f = new Intl.DateTimeFormat("en-GB", {
    timeZone: zone, weekday: "short", day: "numeric", month: "short", year: "numeric",
    hour: "2-digit", minute: "2-digit", hour12: false,
  });
  return Object.fromEntries(f.formatToParts(d).map((p) => [p.type, p.value]));
}
/** "Wed 23 Dec 2026" */
export function day(iso: string | null | undefined): string | null {
  const d = parse(iso);
  if (!d) return null;
  const p = parts(d, IST);
  return `${p.weekday} ${p.day} ${p.month.slice(0, 3)} ${p.year}`;
}
/** "Wed 23 Dec 2026, 07:21 IST" */
export function dateTime(iso: string | null | undefined): string | null {
  const d = parse(iso);
  if (!d) return null;
  const p = parts(d, IST);
  return `${day(iso)}, ${p.hour}:${p.minute} IST`;
}
export function etTime(iso: string | null | undefined): string | null {
  const d = parse(iso);
  if (!d) return null;
  const p = parts(d, "America/New_York");
  return `${p.hour}:${p.minute} ET`;
}
/** Sign of a delta, for colour and arrow. */
export const tone = (v: V): "gain" | "loss" | "flat" => {
  const n = num(v);
  return n === null || n === 0 ? "flat" : n > 0 ? "gain" : "loss";
};
export const minutes = (seconds: V) => {
  const n = num(seconds);
  return n === null ? null : `${Math.round(n / 60)} min`;
};
