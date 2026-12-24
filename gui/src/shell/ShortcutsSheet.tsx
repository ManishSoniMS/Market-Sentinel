import { Kbd } from "../ui/Kbd";
import { Sheet } from "../ui/Sheet";

const ROWS: [string[], string][] = [
  [["⌘", "K"], "Command palette (Ctrl K elsewhere)"],
  [["⌘", "I"], "Show or hide the inspector"],
  [["Esc"], "Close the sheet, menu or inspector"],
  [["g", "t"], "Today"],
  [["g", "r"], "Reports"],
  [["g", "p"], "Portfolio"],
  [["g", "l"], "Ledger"],
  [["g", "c"], "Calls"],
  [["/"], "Search the table"],
  [["↑", "↓"], "Move the row selection"],
  [["Enter"], "Open the selected row"],
  [["?"], "This list"],
];

export function ShortcutsSheet({ onClose }: { onClose: () => void }) {
  return (
    <Sheet title="Keyboard shortcuts" onClose={onClose}>
      <dl className="m-0 grid grid-cols-[auto_1fr] items-center gap-x-4 gap-y-2">
        {ROWS.map(([keys, what]) => (
          <div key={what} className="contents">
            <dt className="flex gap-1">{keys.map((k) => <Kbd key={k}>{k}</Kbd>)}</dt>
            <dd className="text-callout m-0">{what}</dd>
          </div>
        ))}
      </dl>
    </Sheet>
  );
}
