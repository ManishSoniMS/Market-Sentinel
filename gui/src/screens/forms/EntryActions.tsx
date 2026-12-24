/* Void, restore and undo: the same functions /delete, /restore and /undo call. */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { post } from "../../lib/api";
import { useApp } from "../../shell/context";
import { Alert } from "../../ui/Alert";
import { Sheet } from "../../ui/Sheet";
import { SkeletonBlock } from "../../ui/Skeleton";
import { TelegramText } from "../../ui/TelegramText";

interface Reply { html: string }

export function useWrite() {
  const app = useApp();
  const client = useQueryClient();
  const [reply, setReply] = useState<{ title: string; html: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (title: string, path: string, body: unknown) => {
    setBusy(true);
    try {
      const r = await post<Reply>(path, body);
      setReply({ title, html: r.html });
      app.notify(`${title}: sent`);
      void client.invalidateQueries({ queryKey: ["api"] });
    } catch (e) {
      setReply({ title, html: "" });
      app.notify((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const sheet = reply?.html ? (
    <Sheet title={reply.title} onClose={() => setReply(null)}>
      <div aria-live="polite"><TelegramText html={reply.html} className="text-callout" /></div>
    </Sheet>
  ) : null;
  return { run, busy, sheet };
}

export function VoidAlert({ id, onClose, onConfirm, busy }: { id: string; onClose: () => void; onConfirm: () => void; busy?: boolean }) {
  const preview = useQuery({
    queryKey: ["void-preview", id],
    queryFn: () => post<Reply>("/api/ledger/void", { id, confirm: false }),
    retry: false,
    gcTime: 0,
  });
  return (
    <Alert title={`Void ${id}?`} action="Void entry" onCancel={onClose} busy={busy} onConfirm={() => preview.data && onConfirm()}>
      {preview.isPending && <SkeletonBlock rows={2} />}
      {preview.isError && <p role="alert" className="text-callout text-loss-text">{preview.error.message}</p>}
      {preview.data && <TelegramText html={preview.data.html} className="bg-fill rounded-control text-footnote p-3 font-mono" />}
    </Alert>
  );
}

export function UndoAlert({ onClose, onConfirm, busy }: { onClose: () => void; onConfirm: () => void; busy?: boolean }) {
  return (
    <Alert title="Undo the last entry?" action="Void last entry" onCancel={onClose} onConfirm={onConfirm} busy={busy}>
      <p className="text-callout">Voids the newest trade and its cash, as /undo does. Restore brings it back.</p>
    </Alert>
  );
}
