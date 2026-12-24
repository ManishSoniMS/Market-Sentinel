import { useReducedMotion } from "framer-motion";
import { useSyncExternalStore } from "react";
import type { Transition } from "framer-motion";
import { onMotion } from "./prefs";

export const spring: Transition = { type: "spring", stiffness: 100, damping: 20 };
export const fade: Transition = { duration: 0.15 };
/** Reduced motion replaces every spring with a short fade. */
export const motionFor = (reduced: boolean | null): Transition => (reduced ? { duration: 0.1 } : spring);

/** The system setting, or the override in Settings. */
export function useReduced(): boolean {
  const system = useReducedMotion();
  const forced = useSyncExternalStore(onMotion, () => document.documentElement.dataset.motion === "reduce");
  return forced || !!system;
}
