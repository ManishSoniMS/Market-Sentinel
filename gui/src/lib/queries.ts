import { useQuery } from "@tanstack/react-query";
import type {
  Calls, Dict, IdeaDetail, Bar, LedgerEntry, Portfolio, ReportData, Status, Today,
} from "../types/api";
import { get } from "./api";

const enc = encodeURIComponent;

function useApi<T>(path: string | null, poll?: number) {
  return useQuery({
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
export const useHelp = (on: boolean) =>
  useApi<{ terminal_codes: string[] }>(on ? "/api/help" : null);
export const usePipeline = (on: boolean) =>
  useApi<{ shortlist: any }>(on ? "/api/pipeline" : null);
