import { keepPreviousData, useQuery } from "@tanstack/react-query";
import type {
  Calls, Dict, IdeaDetail, Bar, LedgerEntry, Portfolio, ReportData, Status, Today, Intl,
} from "../types/api";
import type {
  Compliance, Config, Health, Help, IpoData, Jobs, Markets, Pipeline, Route, Scorecard, Shadow, TaxData, UsageRun, ValueData,
} from "../types/screens";
import { get } from "./api";

const enc = encodeURIComponent;

// react-query does not poll while the tab is hidden, so `poll` pauses with it
export function useApi<T>(path: string | null, poll?: number, keep?: boolean) {
  return useQuery({
    placeholderData: keep ? keepPreviousData : undefined,
    queryKey: ["api", path],
    queryFn: () => get<T>(path!),
    enabled: path !== null,
    staleTime: 30_000,
    refetchInterval: poll,
    retry: false,
  });
}

export const useStatus = () => useApi<Status>("/api/status", 30_000);
export const useToday = () => useApi<Today>("/api/today");
export const useReport = (kind: string, date?: string | null) =>
  useApi<ReportData>(`/api/report/${kind}${date ? `?date=${enc(date)}` : ""}`);
export const useIdea = (t: string | null) => useApi<IdeaDetail>(t ? `/api/idea/${enc(t)}` : null);
export const usePrices = (t: string | null, range: string, fetchNet = false) =>
  useApi<{ symbol: string; bars: Bar[]; sessions_stored: number }>(
    t ? `/api/prices/${enc(t)}?range=${range}${fetchNet ? "&fetch=1" : ""}` : null,
    undefined,
    true, // the chart stays mounted while another range loads
  );
export const usePortfolio = (live = false) => useApi<Portfolio>(`/api/portfolio${live ? "?live=1" : ""}`);
export const useAttribution = () =>
  useApi<{ diagnose: Dict<any> | null; summary: string[] | null }>("/api/attribution");
export const useCalls = (market: string, status: string, epoch: string) => {
  const q = new URLSearchParams({ limit: "2000" });
  if (market) q.set("market", market);
  if (status) q.set("status", status);
  if (epoch) q.set("epoch", epoch);
  return useApi<Calls>(`/api/calls?${q}`);
};
export const useCall = (id: string | null) =>
  useApi<{ call: Dict<any>; adjustments: Dict<any>[]; chart_shadow: Dict<any> | null }>(
    id ? `/api/calls/${enc(id)}` : null,
  );
export const useLedger = (kind: string, voided: boolean) =>
  useApi<{ entries: LedgerEntry[] }>(`/api/ledger?kind=${kind}&n=2000${voided ? "&voided=1" : ""}`);
export const useHelp = (on: boolean) => useApi<Help>(on ? "/api/help" : null);
export const usePipeline = (on: boolean, date?: string | null) =>
  useApi<Pipeline>(on ? `/api/pipeline${date ? `?date=${enc(date)}` : ""}` : null);
export const useValue = () => useApi<ValueData>("/api/value");
export const useIpo = () => useApi<IpoData>("/api/ipo");
export const useTax = (fy: string) => useApi<TaxData>(`/api/tax${fy ? `?fy=${enc(fy)}` : ""}`, undefined, true);
export const useIntl = () => useApi<Intl>("/api/intl");
export const useIntlRoutes = (amount: string | null) =>
  useApi<{ amount_inr: number; routes: Route[] }>(amount ? `/api/intl/routes?amount=${enc(amount)}` : null);
export const useCompliance = () => useApi<Compliance>("/api/compliance");
export const useScorecard = () => useApi<Scorecard>("/api/scorecard");
export const useShadow = () => useApi<Shadow>("/api/shadow");
export const useMarkets = () => useApi<Markets>("/api/markets");
export const useHealth = () => useApi<Health>("/api/health", 60_000);
export const useConfig = () => useApi<Config>("/api/config");
export const useJobs = () => useApi<Jobs>("/api/jobs", 3_000);
export const useUsage = () => useApi<{ runs: UsageRun[] }>("/api/usage");
export const useLogs = () => useApi<{ logs: { name: string; bytes: number; mtime: string }[] }>("/api/logs");
export const useLog = (name: string | null) =>
  useApi<{ name: string; lines: string[]; truncated: boolean }>(name ? `/api/logs/${enc(name)}` : null);
