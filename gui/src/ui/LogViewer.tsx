import { useEffect, useRef, useState } from "react";
import { Button } from "./Button";
import { TextField } from "./TextField";
import { Toggle } from "./Toggle";

const LINE = 16;
// eslint-disable-next-line no-control-regex
export const stripAnsi = (s: string) => s.replace(/\u001b\[[0-9;?]*[A-Za-z]/g, "");

export function LogViewer({ lines, path }: { lines: string[]; path: string }) {
  const [query, setQuery] = useState("");
  const [follow, setFollow] = useState(true);
  const [top, setTop] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const q = query.toLowerCase();
  const shown = lines.map(stripAnsi).filter((l) => !q || l.toLowerCase().includes(q));
  const from = Math.max(0, Math.floor(top / LINE) - 20);
  const to = Math.min(shown.length, from + 100);
  useEffect(() => {
    if (follow && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [follow, shown.length]);
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-end gap-3">
        <TextField label="Search the log" type="search" value={query} onChange={setQuery} />
        <Toggle label="Follow the end" checked={follow} onChange={setFollow} />
        <Button onClick={() => void navigator.clipboard?.writeText(path)}>Copy path</Button>
      </div>
      <div ref={box} role="log" tabIndex={0} onScroll={(e) => setTop(e.currentTarget.scrollTop)} className="bg-content rounded-panel h-96 overflow-auto p-2 font-mono text-[0.75rem] leading-4 whitespace-pre">
        <div style={{ height: from * LINE }} />
        {shown.slice(from, to).map((l, i) => <div key={from + i} style={{ height: LINE }}>{l}</div>)}
        <div style={{ height: (shown.length - to) * LINE }} />
      </div>
    </div>
  );
}
