import clsx from "clsx";
import { useState } from "react";
import { control } from "./Field";
import { Sheet } from "./Sheet";

export interface Command { id: string; label: string; hint: string; run: () => void }

/** Every query letter in order; a lower score is a tighter match. */
export function fuzzy(query: string, label: string): number | null {
  const q = query.toLowerCase().replace(/\s+/g, "");
  const s = label.toLowerCase();
  let at = -1, score = 0;
  for (const ch of q) {
    const next = s.indexOf(ch, at + 1);
    if (next < 0) return null;
    score += next - at - 1;
    at = next;
  }
  return score * 100 + s.length;
}

export function CommandPalette({ items, typed, onClose, onQuery }: {
  items: Command[];
  /** Commands built from the whole query, always listed first. */
  typed: (query: string) => Command[];
  onClose: () => void;
  onQuery?: (query: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const matches = items
    .map((c) => ({ c, score: fuzzy(query, c.label) }))
    .filter((m) => m.score !== null)
    .sort((a, b) => a.score! - b.score!)
    .map((m) => m.c);
  const list = [...typed(query), ...matches].slice(0, 40);
  const current = Math.min(index, Math.max(0, list.length - 1));
  const run = (c?: Command) => {
    if (!c) return;
    onClose();
    c.run();
  };
  return (
    <Sheet title="Go to or run" onClose={onClose}>
      <input
        data-autofocus
        role="combobox"
        aria-expanded="true"
        aria-controls="palette-list"
        aria-activedescendant={list[current] && `cmd-${list[current].id}`}
        aria-label="Screen, ticker, Terminal code or ledger command"
        placeholder="Screen, ticker, des TCS, buy RELIANCE 12 1418"
        value={query}
        autoComplete="off"
        spellCheck={false}
        onChange={(e) => {
          setQuery(e.target.value);
          setIndex(0);
          onQuery?.(e.target.value);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") setIndex(Math.min(list.length - 1, current + 1));
          else if (e.key === "ArrowUp") setIndex(Math.max(0, current - 1));
          else if (e.key === "Enter") run(list[current]);
          else return;
          e.preventDefault();
        }}
        className={control}
      />
      <ul id="palette-list" role="listbox" aria-label="Matches" className="m-0 max-h-80 list-none overflow-y-auto p-0">
        {list.map((c, i) => (
          <li
            key={c.id}
            id={`cmd-${c.id}`}
            role="option"
            aria-selected={i === current}
            onMouseEnter={() => setIndex(i)}
            onClick={() => run(c)}
            ref={i === current ? (el) => el?.scrollIntoView?.({ block: "nearest" }) : undefined}
            className={clsx("rounded-control flex justify-between gap-3 px-2 py-1.5", i === current && "bg-fill")}
          >
            <span className="text-callout">{c.label}</span>
            <span className="text-footnote text-label-2">{c.hint}</span>
          </li>
        ))}
        {!list.length && <li className="text-callout text-label-2 px-2 py-4">Nothing matches.</li>}
      </ul>
    </Sheet>
  );
}
