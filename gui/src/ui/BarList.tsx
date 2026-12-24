/** Horizontal bars. `value` sets the bar length, `text` is what Python sent. */
export function BarList({ label, rows }: { label: string; rows: { label: string; value: number; text: string }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ul aria-label={label} className="m-0 flex list-none flex-col gap-1.5 p-0">
      {rows.map((r) => (
        <li key={r.label} className="grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)_3.5rem] items-center gap-2">
          <span className="text-footnote truncate font-mono">{r.label}</span>
          <svg className="h-2 w-full" preserveAspectRatio="none" viewBox="0 0 100 8" aria-hidden>
            <rect width="100" height="8" fill="var(--fill)" />
            <rect width={(r.value / max) * 100} height="8" fill="var(--accent)" />
          </svg>
          <span className="text-footnote tnum text-right">{r.text}</span>
        </li>
      ))}
    </ul>
  );
}
