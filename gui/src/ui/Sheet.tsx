import { motion, useReducedMotion } from "framer-motion";
import { useEffect, useId, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useEscape } from "../lib/layers";
import { motionFor } from "../lib/motion";

const FOCUSABLE = 'a[href],button:not(:disabled),input:not(:disabled),select:not(:disabled),[tabindex]:not([tabindex="-1"])';

/** Centred modal with trapped focus. `role` is "alertdialog" for Alert. */
export function Sheet({ title, onClose, children, role = "dialog", width = 560 }: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  role?: "dialog" | "alertdialog";
  width?: number;
}) {
  const id = useId();
  const panel = useRef<HTMLDivElement>(null);
  const reduced = useReducedMotion();
  useEscape(true, onClose);
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    const box = panel.current!;
    const first = box.querySelector<HTMLElement>("[data-autofocus]") ?? box.querySelector<HTMLElement>("input,select,button") ?? box;
    first.focus();
    return () => before?.focus?.();
  }, []);
  return createPortal(
    <div className="fixed inset-0 z-40 grid place-items-center overflow-y-auto bg-[rgb(20_20_30/0.4)] p-4" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <motion.div
        ref={panel}
        role={role}
        aria-modal="true"
        aria-labelledby={id}
        tabIndex={-1}
        data-motion={reduced ? "static" : "spring"}
        initial={{ opacity: 0, scale: reduced ? 1 : 0.97 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={motionFor(reduced)}
        style={{ maxWidth: width }}
        className="bg-elevated rounded-sheet shadow-float flex max-h-[90dvh] w-full flex-col gap-4 overflow-y-auto p-5"
        onKeyDown={(e) => {
          if (e.key !== "Tab") return;
          const items = Array.from(panel.current!.querySelectorAll<HTMLElement>(FOCUSABLE));
          const last = items[items.length - 1];
          if (e.shiftKey && document.activeElement === items[0]) last?.focus();
          else if (!e.shiftKey && document.activeElement === last) items[0]?.focus();
          else return;
          e.preventDefault();
        }}
      >
        <h2 id={id} className="text-title1">{title}</h2>
        {children}
      </motion.div>
    </div>,
    document.body,
  );
}
