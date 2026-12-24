import { X } from "@phosphor-icons/react";
import { motion } from "framer-motion";
import { useEscape } from "../lib/layers";
import { motionFor, useReduced } from "../lib/motion";
import { CallPanel } from "../screens/inspectors/CallPanel";
import { EntryPanel } from "../screens/inspectors/EntryPanel";
import { HoldingPanel } from "../screens/inspectors/HoldingPanel";
import { IdeaPanel } from "../screens/inspectors/IdeaPanel";
import { IpoPanel } from "../screens/inspectors/IpoPanel";
import { EmptyState } from "../ui/EmptyState";
import { useSelection, type Kind } from "./context";

const PANELS: Record<Kind, (id: string) => React.ReactNode> = {
  idea: (id) => <IdeaPanel key={id} ticker={id} />,
  call: (id) => <CallPanel key={id} id={id} />,
  holding: (id) => <HoldingPanel key={id} ticker={id} />,
  entry: (id) => <EntryPanel key={id} id={id} />,
  ipo: (id) => <IpoPanel key={id} name={id} />,
};

export function Inspector({ onClose }: { onClose: () => void }) {
  const { kind, id, select } = useSelection();
  const reduced = useReduced();
  const close = () => {
    onClose();
    if (kind) select(null);
  };
  useEscape(true, close);
  return (
    <motion.aside
      aria-label="Inspector"
      className="inspector"
      data-motion={reduced ? "static" : "spring"}
      initial={{ opacity: 0, x: reduced ? 0 : 24 }}
      animate={{ opacity: 1, x: 0 }}
      transition={motionFor(reduced)}
    >
      <div className="flex flex-col gap-3 p-4">
        <div className="flex items-center justify-between">
          <h2 className="text-title1 font-mono">{kind === "call" ? `Call ${id}` : (id ?? "Inspector")}</h2>
          <button type="button" aria-label="Close inspector" onClick={close} className="rounded-control hover:bg-fill p-1">
            <X size={16} aria-hidden />
          </button>
        </div>
        {kind && id && PANELS[kind] ? PANELS[kind](id) : <EmptyState title="Select a row to see its details." />}
      </div>
    </motion.aside>
  );
}
