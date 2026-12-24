export function Kbd({ children }: { children: string }) {
  return <kbd className="bg-fill text-caption text-label-2 rounded-[4px] px-1.5 py-0.5 font-mono">{children}</kbd>;
}
