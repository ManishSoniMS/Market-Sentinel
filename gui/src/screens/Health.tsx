import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { post } from "../lib/api";
import { dateTime, number } from "../lib/format";
import { useHealth, useJobs } from "../lib/queries";
import { useApp } from "../shell/context";
import { Load, Page, Sources, Tile } from "../shell/Screen";
import { Toolbar } from "../shell/Toolbar";
import { Button } from "../ui/Button";
import { or } from "../ui/Dash";
import { StatusPill } from "../ui/StatusPill";
import { Table } from "../ui/Table";
import { JobLog } from "./JobLog";
import { blockReason } from "./Runs";

export function Health() {
  const query = useHealth();
  const jobs = useJobs().data?.data;
  const app = useApp();
  const client = useQueryClient();
  const [doctor, setDoctor] = useState<string | null>(null);
  const run = async () => {
    try {
      const r = await post<{ job: { id: string } }>("/api/jobs", { job: "doctor" });
      setDoctor(r.job.id);
      void client.invalidateQueries({ queryKey: ["api"] });
    } catch (e) {
      app.notify((e as Error).message);
    }
  };
  return (
    <>
      <Toolbar title="Health" envelope={query.data} />
      <Page>
        <Load query={query} what="Health">
          {(d, envelope) => (
            <>
              <ul aria-label="Status" className="bg-content rounded-panel divide-separator m-0 list-none divide-y p-0">
                {d.items.map((i) => (
                  <li key={i.key} className="flex flex-wrap items-baseline gap-2 px-3 py-2">
                    <StatusPill status={i.status} />
                    <span className="text-headline">{i.label}</span>
                    <span className="text-callout text-label-2 min-w-0 break-words">{i.value}</span>
                    {i.fix && <code className="text-footnote bg-fill rounded-control px-2 py-0.5 font-mono break-all">{i.fix}</code>}
                  </li>
                ))}
              </ul>
              <Tile title="Doctor">
                <p className="text-footnote text-label-2">Checks the install. It also sends a Telegram test message.</p>
                <span>
                  <Button disabledReason={jobs ? blockReason("doctor", jobs, false, "Writer device only.") : "Loading."} onClick={() => void run()}>Run Doctor</Button>
                </span>
                {doctor && <JobLog id={doctor} />}
              </Tile>
              <Tile title="Data freshness">
                <Table
                  label="Data files"
                  rows={d.files}
                  rowKey={(f) => f.path}
                  columns={[
                    { key: "path", header: "File", sort: (f) => f.path, render: (f) => <span className="font-mono">{f.path}</span> },
                    { key: "status", header: "State", sort: (f) => f.status, render: (f) => <StatusPill status={f.status} /> },
                    { key: "when", header: "Written", render: (f) => or(dateTime(f.mtime), "never written") },
                    { key: "age", header: "Age in hours", numeric: true, sort: (f) => f.age_h, render: (f) => or(number(f.age_h, 1)) },
                    { key: "fix", header: "Command that writes it", render: (f) => <code className="text-footnote font-mono">{f.fix}</code> },
                  ]}
                />
              </Tile>
              <Sources envelopes={[envelope]} />
            </>
          )}
        </Load>
      </Page>
    </>
  );
}
