import { CheckCircle, Info, Warning, X } from "@phosphor-icons/react";
import clsx from "clsx";
import type { ReactNode } from "react";

const ICON = { info: Info, warn: Warning, ok: CheckCircle };

export function Banner({ kind = "info", children, onClose }: { kind?: keyof typeof ICON; children: ReactNode; onClose?: () => void }) {
  const Glyph = ICON[kind];
  return (
    <div role={kind === "ok" ? "status" : undefined} className="bg-content border-separator rounded-panel text-callout flex items-start gap-2 border px-3 py-2">
      <Glyph size={16} aria-hidden className={clsx("mt-px shrink-0", kind === "warn" ? "text-warn" : kind === "ok" ? "text-gain" : "text-accent")} />
      <div className="min-w-0 flex-1">{children}</div>
      {onClose && (
        <button type="button" aria-label="Dismiss" onClick={onClose} className="text-label-2">
          <X size={14} aria-hidden />
        </button>
      )}
    </div>
  );
}
