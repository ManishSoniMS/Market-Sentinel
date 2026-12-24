import { Tray, type Icon } from "@phosphor-icons/react";
import type { ReactNode } from "react";

export function EmptyState({ icon: Glyph = Tray, title, command, children }: { icon?: Icon; title: string; command?: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 px-4 py-8 text-center">
      <Glyph size={24} className="text-label-2" aria-hidden />
      <p className="text-callout prose-width">{title}</p>
      {command && <code className="bg-fill text-footnote rounded-control px-2 py-1 font-mono break-all">{command}</code>}
      {children}
    </div>
  );
}
