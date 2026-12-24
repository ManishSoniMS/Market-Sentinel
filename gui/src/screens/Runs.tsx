import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { post } from "../lib/api";
import { dateTime, day, number } from "../lib/format";
import { useJobs, useLog, useLogs, useStatus, useUsage } from "../lib/queries";
import { useApp, useParam } from "../shell/context";
import { Load, Page, Sources, Tile } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import type { Jobs, JobRecord, UsageRun } from "../types/screens";
import { Alert } from "../ui/Alert";
import { BarList } from "../ui/BarList";
import { Button } from "../ui/Button";
import { or } from "../ui/Dash";
import { EmptyState } from "../ui/EmptyState";
import { LogViewer } from "../ui/LogViewer";
import { Sheet } from "../ui/Sheet";
import { StatusPill, type Status } from "../ui/StatusPill";
import { Table } from "../ui/Table";
import { JobLog } from "./JobLog";

export const JOB_LABEL: Record<string, string> = {
  run_india: "Run India", run_us: "Run US", run_weekly: "Run weekly", resend: "Resend report",
  tests: "Tests", tests_critical: "Critical tests", doctor: "Doctor", docs_check: "Docs check",
  self_update_dry: "Self-update dry run", market_calendar: "Market calendar", state_status: "State status",
  official_status: "Official status", nse_mcp_status: "NSE MCP status", prices_status: "Prices status",
  usage_show: "Usage", lessons_check: "Lessons check", ipo_docs: "Fetch IPO documents",
};
const SPENDING = ["run_india", "run_us", "run_weekly", "resend"];
const CHECKS = ["tests", "tests_critical", "doctor", "docs_check", "self_update_dry", "market_calendar", "state_status", "official_status", "nse_mcp_status", "prices_status", "usage_show", "lessons_check", "ipo_docs"];

export const jobPill = (status: string): Status =>
  status === "running" ? "running" : status === "ok" ? "ok" : status === "unknown" ? "missing" : "failed";

export function costLine(job: string, minutes: number | null): string {
  if (job === "resend") return "Sends the last report to Telegram again. It uses no Claude usage.";
  const what = job === "run_weekly" ? "weekly" : job === "run_us" ? "full US" : "full India";
  const time = minutes == null ? "takes a few minutes (no past run to estimate from)" : `takes about ${minutes} minutes`;
  return `Runs the ${what} pipeline now: uses Claude Pro usage (about one run's worth), sends the Telegram report, and ${time}.`;
}

export function blockReason(job: string, data: Jobs, locked: boolean, reader: string): string | null {
  const spec = data.available.find((a) => a.job === job);
  if (!spec) return "The server does not offer this job.";
  if (!spec.allowed) return reader;
  if (job.startsWith("run_") && locked) return "A pipeline run holds the lock.";
  if (data.jobs.some((j) => j.job === job && j.status === "running")) return "This job is already running.";
  return null;
}

export function RunControls({ data, onStarted }: { data: Jobs; onStarted: (id: string) => void }) {
  const app = useApp();
  const client = useQueryClient();
  const locked = !!useStatus().data?.data?.run_lock?.alive;
  const [confirming, setConfirming] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const start = async (job: string) => {
    setBusy(true);
    try {
      const spec = data.available.find((a) => a.job === job)!;
      // the phrase is sent for the owner; the Alert is their consent
      const r = await post<{ job: JobRecord }>("/api/jobs", { job, ...(spec.confirm ? { confirm: spec.confirm } : {}) });
      onStarted(r.job.id);
      app.notify(`${JOB_LABEL[job]} started.`);
      void client.invalidateQueries({ queryKey: ["api"] });
    } catch (e) {
      app.notify((e as Error).message);
    }
    setBusy(false);
    setConfirming(null);
  };
  const group = (title: string, jobs: string[]) => (
    <Tile title={title}>
      <div role="group" aria-label={title} className="flex flex-wrap gap-2">
        {jobs.map((job) => {
          const spec = data.available.find((a) => a.job === job);
          return (
            <Button key={job} disabledReason={blockReason(job, data, locked, app.writeBlock ?? "Writer device only.")}
              onClick={() => (spec?.confirm ? setConfirming(job) : void start(job))}>
              {JOB_LABEL[job]}
            </Button>
          );
        })}
      </div>
    </Tile>
  );
  return (
    <>
      {group("Spends Claude Pro usage", SPENDING)}
      {group("Checks, no usage", CHECKS)}
      {confirming && (
        <Alert title={`${JOB_LABEL[confirming]}?`} action={`${JOB_LABEL[confirming]} now`} busy={busy}
          onCancel={() => setConfirming(null)} onConfirm={() => void start(confirming)}>
          <p className="text-callout">{costLine(confirming, data.available.find((a) => a.job === confirming)?.estimate_min ?? null)}</p>
        </Alert>
      )}
    </>
  );
}

function RunLog({ name, onClose }: { name: string; onClose: () => void }) {
  const query = useLog(name);
  return (
    <Sheet title={name} onClose={onClose} width={900}>
      <Load query={query} what="The log">
        {(d) => <LogViewer lines={d.lines} path={`out/${d.name}`} />}
      </Load>
      <div className="flex justify-end"><Button data-autofocus onClick={onClose}>Close</Button></div>
    </Sheet>
  );
}

function PastRuns() {
  const usage = useUsage();
  const logs = useLogs().data?.data?.logs ?? [];
  const [open, setOpen] = useState<string | null>(null);
  const logFor = (r: UsageRun) => {
    const name = r.kind === "weekly" ? `run_weekly_${r.date}.log` : r.kind === "us" ? `run_us_${r.date}.log` : `run_${r.date}.log`;
    return logs.some((l) => l.name === name) ? name : null;
  };
  return (
    <Tile title="Past runs">
      <Load query={usage} what="Past runs" command="bash scripts/run_daily.sh --force">
        {(d) => (
          <Table<UsageRun>
            label="Past runs"
            rows={[...d.runs].reverse()}
            rowKey={(r) => `${r.date} ${r.kind} ${r.wall_s}`}
            expand={(r) => (
              <div className="flex flex-col gap-2">
                <BarList label={`Stage times, ${r.kind} ${r.date}`} rows={(r.stages ?? []).filter((s) => s.s > 0).map((s) => ({ label: s.name, value: s.s, text: `${number(s.s, 0)}s` }))} />
                {logFor(r) && <span><Button onClick={() => setOpen(logFor(r))}>Open {logFor(r)}</Button></span>}
              </div>
            )}
            columns={[
              { key: "date", header: "Date", sort: (r) => r.date, render: (r) => or(day(r.date)) },
              { key: "kind", header: "Market", sort: (r) => r.kind, render: (r) => r.kind },
              { key: "ok", header: "Result", render: (r) => <StatusPill status={r.ok === false ? "failed" : "ok"}>{r.ok === false ? "failed" : "ok"}</StatusPill> },
              { key: "wall", header: "Wall time", numeric: true, sort: (r) => r.wall_s, render: (r) => or(r.wall_s == null ? null : `${number(r.wall_s, 0)}s`) },
              { key: "turns", header: "Claude turns", numeric: true, sort: (r) => r.claude?.turns, render: (r) => or(number(r.claude?.turns, 0)) },
              { key: "tokens", header: "Tokens", numeric: true, sort: (r) => r.claude?.tokens, render: (r) => or(number(r.claude?.tokens, 0)) },
            ]}
          />
        )}
      </Load>
      {open && <RunLog name={open} onClose={() => setOpen(null)} />}
    </Tile>
  );
}

export function Runs() {
  const query = useJobs();
  const [job, setJob] = useParam("job", "");
  return (
    <>
      <Toolbar title="Runs & logs" envelope={query.data} />
      <Page>
        <Load query={query} what="Jobs">
          {(d, envelope) => (
            <>
              <RunControls data={d} onStarted={setJob} />
              <Tile title="Jobs">
                <Table<JobRecord>
                  label="Jobs started here"
                  rows={d.jobs}
                  rowKey={(j) => j.id}
                  selected={job}
                  onOpen={(j) => setJob(j.id)}
                  empty={<EmptyState title="No job has been started from this screen." />}
                  columns={[
                    { key: "job", header: "Job", render: (j) => JOB_LABEL[j.job] ?? j.job },
                    { key: "status", header: "Status", render: (j) => <StatusPill status={jobPill(j.status)}>{j.status}</StatusPill> },
                    { key: "started", header: "Started", sort: (j) => j.started, render: (j) => or(dateTime(j.started)) },
                    { key: "ended", header: "Ended", render: (j) => or(dateTime(j.ended), "not ended") },
                    { key: "code", header: "Exit code", numeric: true, render: (j) => or(j.exit_code, "not recorded") },
                  ]}
                />
              </Tile>
              {job && <Tile title={`Log of ${JOB_LABEL[d.jobs.find((j) => j.id === job)?.job ?? ""] ?? job}`}><JobLog key={job} id={job} /></Tile>}
              <PastRuns />
              <Sources envelopes={[envelope]} />
            </>
          )}
        </Load>
      </Page>
    </>
  );
}
