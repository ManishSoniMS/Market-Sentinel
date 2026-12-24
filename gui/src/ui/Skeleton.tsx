import clsx from "clsx";

export function Skeleton({ className }: { className?: string }) {
  return <div className={clsx("shimmer rounded-control", className)} />;
}

/** Blocks shaped like the layout that is loading. */
export function SkeletonBlock({ rows = 4 }: { rows?: number }) {
  return (
    <div role="status" aria-label="Loading" className="bg-content rounded-panel flex flex-col gap-3 p-4">
      <Skeleton className="h-5 w-40" />
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-4 w-full" />
      ))}
    </div>
  );
}
