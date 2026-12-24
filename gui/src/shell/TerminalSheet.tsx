import { useQuery } from "@tanstack/react-query";
import { post } from "../lib/api";
import { ErrorState } from "../ui/ErrorState";
import { Sheet } from "../ui/Sheet";
import { SkeletonBlock } from "../ui/Skeleton";
import { TelegramText } from "../ui/TelegramText";

export interface Reply { ok: true; html: string; photo: string | null; ticker?: string }

export function TerminalSheet({ command, onClose }: { command: string; onClose: () => void }) {
  const reply = useQuery({
    queryKey: ["command", command],
    queryFn: () => post<Reply>("/api/command", { text: command }),
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  return (
    <Sheet title={command} onClose={onClose}>
      <div aria-live="polite">
        {reply.isPending && <SkeletonBlock />}
        {reply.isError && <ErrorState what="The command" error={reply.error} onRetry={() => void reply.refetch()} />}
        {reply.data && <TelegramText html={reply.data.html} className="text-callout" />}
        {reply.data?.photo && <ChartImage name={reply.data.photo} />}
      </div>
    </Sheet>
  );
}

/** Images need the token header, so they are fetched and shown from a blob. */
export function ChartImage({ name }: { name: string }) {
  const image = useQuery({
    queryKey: ["file", name],
    queryFn: async () => {
      const t = document.querySelector<HTMLMetaElement>('meta[name="sentinel-token"]')?.content ?? "";
      const r = await fetch(`/api/file/${encodeURIComponent(name)}`, { headers: t.startsWith("__") ? {} : { "X-Sentinel-Token": t } });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return URL.createObjectURL(await r.blob());
    },
    retry: false,
  });
  if (image.isError) return <p className="text-footnote text-label-2">The chart image did not load.</p>;
  return image.data ? <img src={image.data} alt={`Chart ${name}`} className="rounded-panel mt-2 w-full" /> : null;
}
