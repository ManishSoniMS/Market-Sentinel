import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { useEscape } from "../lib/layers";

export interface MenuItem { label: string; run: () => void; disabledReason?: string | null; destructive?: boolean }

export function Menu({ x, y, items, onClose }: { x: number; y: number; items: MenuItem[]; onClose: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  useEscape(true, onClose);
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    box.current?.querySelector<HTMLElement>("[role=menuitem]")?.focus();
    const outside = (e: MouseEvent) => !box.current?.contains(e.target as Node) && onClose();
    window.addEventListener("mousedown", outside);
    return () => {
      window.removeEventListener("mousedown", outside);
      before?.focus?.();
    };
  }, []);
  return createPortal(
    <div
      ref={box}
      role="menu"
      style={{ left: Math.min(x, window.innerWidth - 200), top: Math.min(y, window.innerHeight - 40 * items.length - 16) }}
      className="bg-elevated border-separator shadow-float rounded-sheet fixed z-30 flex min-w-44 flex-col border p-1"
      onKeyDown={(e) => {
        if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
        e.preventDefault();
        const all = Array.from(box.current!.querySelectorAll<HTMLElement>("[role=menuitem]"));
        const i = all.indexOf(document.activeElement as HTMLElement);
        all[(i + (e.key === "ArrowDown" ? 1 : all.length - 1)) % all.length]?.focus();
      }}
    >
      {items.map((item) => (
        <button
          key={item.label}
          type="button"
          role="menuitem"
          aria-disabled={!!item.disabledReason}
          title={item.disabledReason ?? undefined}
          onClick={() => {
            if (item.disabledReason) return;
            onClose();
            item.run();
          }}
          className={`text-callout rounded-control hover:bg-fill px-2 py-1 text-left aria-disabled:opacity-40 ${item.destructive ? "text-loss-text" : ""}`}
        >
          {item.label}
        </button>
      ))}
    </div>,
    document.body,
  );
}
