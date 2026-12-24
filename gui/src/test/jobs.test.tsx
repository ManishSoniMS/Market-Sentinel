import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { followJob } from "../lib/stream";
import { blockReason, costLine } from "../screens/Runs";
import { renderApp } from "./app";
import { JOBS, ROUTES } from "./fixtures";

test("a spending job starts only from the Alert, which states the cost", async () => {
  const { sent } = renderApp("/runs", { routes: ROUTES });
  fireEvent.click(await screen.findByRole("button", { name: "Run India" }));
  const alert = await screen.findByRole("alertdialog");
  expect(alert).toHaveTextContent("uses Claude Pro usage");
  expect(alert).toHaveTextContent("about 15 minutes");
  expect(sent).toHaveLength(0);
  fireEvent.click(within(alert).getByRole("button", { name: "Cancel" }));
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  expect(sent).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Run India" }));
  fireEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Run India now" }));
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toEqual({ path: "/api/jobs", body: { job: "run_india", confirm: "spend-pro-usage" } });
});

test("a job is off while it runs, while the lock is held, and on a reader", () => {
  const running = { ...JOBS, jobs: [{ ...JOBS.jobs[0], status: "running" }] };
  expect(blockReason("tests", running, false, "reader")).toMatch(/already running/);
  expect(blockReason("run_india", JOBS, true, "reader")).toMatch(/lock/);
  expect(blockReason("tests", JOBS, true, "reader")).toBeNull();
  const reader = { ...JOBS, available: JOBS.available.map((a) => ({ ...a, allowed: false })) };
  expect(blockReason("run_india", reader, false, "reader device")).toBe("reader device");
  expect(costLine("run_us", null)).toContain("no past run");
});

test("on a reader the spending buttons are disabled", async () => {
  const reader = { ...JOBS, available: JOBS.available.map((a) => ({ ...a, allowed: !a.job.startsWith("run_") })) };
  renderApp("/runs", { role: "reader", routes: { ...ROUTES, "/api/jobs": reader } });
  expect(await screen.findByRole("button", { name: "Run India" })).toBeDisabled();
});

test("a dropped stream reconnects and resumes after the last line", async () => {
  const bodies = ["data: one\n\ndata: two\n\n", 'data: one\n\ndata: two\n\n: heartbeat\n\ndata: three\n\nevent: done\ndata: {"status":"ok","exit_code":0}\n\n'];
  let calls = 0;
  vi.stubGlobal("fetch", async () => new Response(bodies[calls++]));
  const lines: string[] = [];
  const done = await followJob("j1", (l) => lines.push(l), new AbortController().signal, 1);
  expect(lines).toEqual(["one", "two", "three"]);
  expect(done).toEqual({ status: "ok", exit_code: 0 });
  expect(calls).toBe(2);
});
