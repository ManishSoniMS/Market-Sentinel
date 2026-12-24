/* Server-sent events read with fetch: EventSource cannot send the token.
   The server replays a job's log from the top, so after a dropped stream the
   lines already held are skipped and reading resumes at the next one. */
import { token } from "./api";

export interface Done { status: string | null; exit_code: number | null }

export async function followJob(
  id: string,
  onLine: (line: string) => void,
  signal: AbortSignal,
  retryMs = 1000,
): Promise<Done | null> {
  let held = 0;
  let failures = 0;
  while (!signal.aborted) {
    let seen = 0;
    try {
      const t = token();
      const response = await fetch(`/api/jobs/${encodeURIComponent(id)}/stream`, { headers: t ? { "X-Sentinel-Token": t } : {}, signal });
      if (!response.ok || !response.body) throw new Error(`HTTP ${response.status}`);
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let event = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop()!;
        for (const line of lines) {
          if (line.startsWith("event: ")) event = line.slice(7);
          else if (line.startsWith("data:")) {
            const data = line.slice(line.startsWith("data: ") ? 6 : 5);
            if (event === "done") return JSON.parse(data) as Done;
            if (++seen > held) {
              held = seen;
              failures = 0;
              onLine(data);
            }
          } else if (line === "") event = "";
        }
      }
    } catch {
      if (signal.aborted) break;
    }
    if (++failures > 10) return null;
    await new Promise((resolve) => setTimeout(resolve, retryMs));
  }
  return null;
}
