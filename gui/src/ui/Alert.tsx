import type { ReactNode } from "react";
import { Button } from "./Button";
import { Sheet } from "./Sheet";

/** Destructive confirm. Cancel is the default; the destructive button is on the right. */
export function Alert({ title, action, onConfirm, onCancel, busy, children }: {
  title: string;
  action: string;
  onConfirm: () => void;
  onCancel: () => void;
  busy?: boolean;
  children: ReactNode;
}) {
  return (
    <Sheet title={title} onClose={onCancel} role="alertdialog" width={480}>
      {children}
      <div className="flex justify-end gap-2">
        <Button data-autofocus onClick={onCancel}>Cancel</Button>
        <Button variant="destructive" busy={busy} onClick={onConfirm}>{action}</Button>
      </div>
    </Sheet>
  );
}
