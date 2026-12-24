import clsx from "clsx";
import { CircleNotch } from "@phosphor-icons/react";
import type { ButtonHTMLAttributes, Ref } from "react";
import { Tooltip } from "./Tooltip";

interface Props extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "secondary" | "plain" | "destructive";
  small?: boolean;
  busy?: boolean;
  /** Set to disable the button and say why. */
  disabledReason?: string | null;
  ref?: Ref<HTMLButtonElement>;
}

const LOOK = {
  primary: "bg-accent-fill text-on-accent border border-transparent hover:brightness-105",
  secondary: "bg-content text-label border border-separator hover:bg-fill",
  plain: "bg-transparent text-accent-text border border-transparent hover:bg-fill",
  destructive: "bg-loss-fill text-on-loss border border-transparent hover:brightness-105",
};

export function Button({ variant = "secondary", small, busy, disabledReason, disabled, className, children, ...rest }: Props) {
  const off = disabled || busy || !!disabledReason;
  const button = (describedBy?: string) => (
    <button
      type="button"
      {...rest}
      disabled={off}
      aria-describedby={describedBy}
      className={clsx(
        "rounded-control inline-flex items-center justify-center gap-1.5 px-3 font-medium whitespace-nowrap",
        "active:scale-[0.98] disabled:opacity-40 disabled:active:scale-100",
        small ? "text-footnote h-[22px] px-2" : "text-callout h-7",
        LOOK[variant],
        className,
      )}
    >
      {busy && <CircleNotch size={12} className="animate-spin motion-reduce:animate-none" aria-hidden />}
      {children}
    </button>
  );
  // wrapped whenever a reason is possible, so the button is never remounted
  // (and never loses focus) as the reason comes and goes
  return disabledReason !== undefined ? <Tooltip tip={disabledReason}>{(id) => button(disabledReason ? id : undefined)}</Tooltip> : button();
}
