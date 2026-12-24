import type { Transition } from "framer-motion";

export const spring: Transition = { type: "spring", stiffness: 100, damping: 20 };
export const fade: Transition = { duration: 0.15 };
/** Reduced motion replaces every spring with a short fade. */
export const motionFor = (reduced: boolean | null): Transition => (reduced ? { duration: 0.1 } : spring);
