import type { ComponentProps } from "react";
import { ToneIcon } from "./icon";

type ButtonProps = ComponentProps<"button"> & {
  variant?: "primary" | "secondary" | "danger";
  /** Waiting for the answer. It keeps the focus, which `disabled` would lose. */
  busy?: boolean;
};

export function Button({
  variant = "primary",
  busy = false,
  type = "button",
  onClick,
  children,
  ...props
}: ButtonProps) {
  return (
    <button
      {...props}
      type={type}
      className={variant === "primary" ? "button" : `button button--${variant}`}
      aria-disabled={busy || props["aria-disabled"]}
      onClick={(event) => {
        // Also stops the form that it would send.
        if (busy) event.preventDefault();
        else onClick?.(event);
      }}
    >
      {busy && <ToneIcon tone="progress" />}
      {children}
    </button>
  );
}
