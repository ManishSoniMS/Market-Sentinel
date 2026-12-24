import { useState } from "react";
import { useLedger } from "../../lib/queries";
import { useApp } from "../../shell/context";
import { Load, Sources } from "../../shell/Screen";
import { Button } from "../../ui/Button";
import { EmptyState } from "../../ui/EmptyState";
import { GroupedList } from "../../ui/GroupedList";
import { useWrite, VoidAlert } from "../forms/EntryActions";

export function EntryPanel({ id }: { id: string }) {
  const app = useApp();
  const live = useLedger("all", false);
  const voided = useLedger("all", true);
  const write = useWrite();
  const [voiding, setVoiding] = useState(false);
  return (
    <Load query={live} what="The entry">
      {(d, envelope) => {
        const entry = [...d.entries, ...(voided.data?.data?.entries ?? [])].find((e) => e.id === id);
        if (!entry) return <EmptyState title={`${id} is not among the newest entries.`} />;
        return (
          <>
            <GroupedList title={entry.id}>
              <p className="text-footnote font-mono whitespace-pre-wrap">{entry.text}</p>
            </GroupedList>
            {entry.voided ? (
              <Button disabledReason={app.writeBlock} busy={write.busy} onClick={() => void write.run(`Restore ${entry.id}`, "/api/ledger/restore", { id: entry.id })}>Restore</Button>
            ) : (
              <Button variant="destructive" disabledReason={app.writeBlock} onClick={() => setVoiding(true)}>Void</Button>
            )}
            {voiding && (
              <VoidAlert id={entry.id} busy={write.busy} onClose={() => setVoiding(false)}
                onConfirm={() => void write.run(`Void ${entry.id}`, "/api/ledger/void", { id: entry.id, confirm: true }).then(() => setVoiding(false))} />
            )}
            {write.sheet}
            <Sources envelopes={[envelope]} />
          </>
        );
      }}
    </Load>
  );
}
