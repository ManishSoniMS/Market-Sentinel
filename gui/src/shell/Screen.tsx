import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { dateTime } from "../lib/format";
import type { Envelope } from "../types/api";
import { EmptyState } from "../ui/EmptyState";
import { ErrorState } from "../ui/ErrorState";
import { SkeletonBlock } from "../ui/Skeleton";

export function Page({ children }: { children: ReactNode }) {
  return <div className="mx-auto flex w-full max-w-[1400px] flex-col gap-4 p-4 sm:p-6">{children}</div>;
}

/** Loading, error and empty for one request, then the data. */
export function Load<T>({ query, what, command, children }: {
  query: UseQueryResult<Envelope<T>>;
  what: string;
  command?: string;
  children: (data: T, envelope: Envelope<T>) => ReactNode;
}) {
  if (query.isPending) return <SkeletonBlock />;
  if (query.isError) return <ErrorState what={what} error={query.error} onRetry={() => void query.refetch()} fix={command} />;
  const envelope = query.data;
  if (envelope.data === null) {
    return <EmptyState title={envelope.reason ?? `${what}: nothing written yet.`} command={command} />;
  }
  return <>{children(envelope.data, envelope)}</>;
}

export function Sources({ envelopes, advice }: { envelopes: (Envelope<unknown> | undefined)[]; advice?: boolean }) {
  const rows = new Map(envelopes.flatMap((e) => e?.sources ?? []).map((s) => [s.path, s]));
  const missing = [...new Set(envelopes.flatMap((e) => e?.missing ?? []))];
  return (
    <footer className="text-footnote text-label-2 flex flex-col gap-1">
      {missing.map((m) => <p key={m}>{m}</p>)}
      {rows.size > 0 && (
        <p>Sources: {[...rows.values()].map((s) => `${s.path} (${dateTime(s.mtime)})`).join("; ")}</p>
      )}
      {advice && <p>Research automation, not SEBI-registered advice.</p>}
    </footer>
  );
}

export function Tile({ title, children, className = "" }: { title: string; children: ReactNode; className?: string }) {
  return (
    <section aria-label={title} className={`bg-content rounded-panel flex min-w-0 flex-col gap-3 p-4 ${className}`}>
      <h2 className="text-title2">{title}</h2>
      {children}
    </section>
  );
}
