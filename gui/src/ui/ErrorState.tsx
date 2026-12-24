import { WarningCircle } from "@phosphor-icons/react";
import { Button } from "./Button";

export function ErrorState({ what, error, onRetry, fix }: { what: string; error: unknown; onRetry: () => void; fix?: string }) {
  const message = (error instanceof Error ? error.message : String(error)).split("\n")[0].slice(0, 200);
  return (
    <div role="alert" className="flex flex-col items-center gap-2 px-4 py-8 text-center">
      <WarningCircle size={24} className="text-loss" aria-hidden />
      <p className="text-headline">{what} did not load</p>
      <p className="text-callout text-label-2 prose-width break-words">{message}</p>
      {fix && <code className="bg-fill text-footnote rounded-control px-2 py-1 font-mono">{fix}</code>}
      <Button onClick={onRetry}>Retry</Button>
    </div>
  );
}
