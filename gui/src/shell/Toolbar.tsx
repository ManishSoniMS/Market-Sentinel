import { ArrowClockwise, Command, SidebarSimple } from "@phosphor-icons/react";
import { useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import type { Envelope } from "../types/api";
import { Button } from "../ui/Button";
import { SegmentedControl } from "../ui/SegmentedControl";
import { useApp, useParam } from "./context";
import { StaleStamp } from "./StaleStamp";

export function useMarket(): ["india" | "us", (v: "india" | "us") => void] {
  const [m, set] = useParam("m", "india");
  return [m === "us" ? "us" : "india", set];
}

export function Toolbar({ title, envelope, market, children }: { title: string; envelope?: Envelope<unknown>; market?: boolean; children?: ReactNode }) {
  const app = useApp();
  const client = useQueryClient();
  const [m, setM] = useMarket();
  return (
    <header className="material border-separator sticky top-0 z-10 flex flex-wrap items-center gap-3 border-b px-6 py-2">
      <h1 className="text-largeTitle mr-2">{title}</h1>
      <StaleStamp envelope={envelope} />
      <span className="flex-1" />
      {children}
      {market && (
        <SegmentedControl label="Market" value={m} onChange={setM} options={[{ value: "india", label: "India" }, { value: "us", label: "US" }]} />
      )}
      {/* re-reads the files; it never runs the pipeline */}
      <Button variant="plain" aria-label="Refresh" onClick={() => void client.invalidateQueries({ queryKey: ["api"] })}>
        <ArrowClockwise size={16} aria-hidden />
      </Button>
      <Button variant="plain" aria-label="Command palette (Command K)" onClick={app.openPalette}>
        <Command size={16} aria-hidden />
      </Button>
      <Button variant="plain" aria-label="Toggle inspector (Command I)" onClick={app.toggleInspector}>
        <SidebarSimple size={16} mirrored aria-hidden />
      </Button>
    </header>
  );
}
