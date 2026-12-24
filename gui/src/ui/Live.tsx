/* The perpetual animations. Each is a memoised leaf so it can never
   re-render its parent; the third one, the skeleton shimmer, is CSS. */
import { motion } from "framer-motion";
import { memo } from "react";
import { useReduced } from "../lib/motion";

export const Pulse = memo(function Pulse({ className = "bg-accent" }: { className?: string }) {
  const reduced = useReduced();
  if (reduced) return <span data-motion="static" className={`inline-block size-2 rounded-full ${className}`} />;
  return (
    <motion.span
      data-motion="spring"
      className={`inline-block size-2 rounded-full ${className}`}
      animate={{ opacity: [1, 0.35, 1], scale: [1, 0.8, 1] }}
      transition={{ duration: 1.2, repeat: Infinity }}
    />
  );
});

export const Breathing = memo(function Breathing({ alive }: { alive: boolean }) {
  const reduced = useReduced();
  const label = alive ? "listener running" : "listener not running";
  if (!alive || reduced)
    return <span role="img" aria-label={label} data-motion="static" className={`inline-block size-2 rounded-full ${alive ? "bg-gain" : "bg-label-3"}`} />;
  return (
    <motion.span
      role="img"
      aria-label={label}
      data-motion="spring"
      className="bg-gain inline-block size-2 rounded-full"
      animate={{ opacity: [1, 0.45, 1] }}
      transition={{ duration: 3, repeat: Infinity, ease: "easeInOut" }}
    />
  );
});
