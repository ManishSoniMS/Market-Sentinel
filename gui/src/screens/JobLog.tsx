import { useEffect, useState } from "react";
import { followJob, type Done } from "../lib/stream";
import { LogViewer } from "../ui/LogViewer";

export function JobLog({ id }: { id: string }) {
  const [lines, setLines] = useState<string[]>([]);
  const [done, setDone] = useState<Done | null | undefined>(undefined);
  useEffect(() => {
    const stop = new AbortController();
    setLines([]);
    setDone(undefined);
    // lines arrive one by one; paint them in batches
    let pending: string[] = [];
    let timer = 0;
    const flush = () => {
      timer = 0;
      const batch = pending;
      pending = [];
      setLines((old) => old.concat(batch));
    };
    void followJob(id, (line) => {
      pending.push(line);
      timer ||= window.setTimeout(flush, 50);
    }, stop.signal).then((result) => {
      if (stop.signal.aborted) return;
      flush();
      setDone(result);
    });
    return () => {
      stop.abort();
      window.clearTimeout(timer);
    };
  }, [id]);
  return (
    <div className="flex flex-col gap-2">
      <p aria-live="polite" className="text-footnote text-label-2">
        {done === undefined ? "Streaming the log." : done === null ? "The stream stopped. Reopen the job to try again." : `Finished: ${done.status}, exit code ${done.exit_code ?? "not recorded"}.`}
      </p>
      <LogViewer lines={lines} path={`out/gui_jobs/job_${id}.log`} />
    </div>
  );
}
