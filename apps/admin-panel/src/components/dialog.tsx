"use client";

import { type ReactNode, useEffect, useId, useRef } from "react";

type DialogProps = {
  title: string;
  children: ReactNode;
  /** The buttons. The one that acts names the action, never "Aceptar". */
  actions?: ReactNode;
  /** Escape. Without it, the dialog can only be left with its buttons. */
  onClose?: () => void;
};

/** Shown while it is mounted. The browser keeps the focus inside and the rest of the page inert. */
export function Dialog({ title, children, actions, onClose }: DialogProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const element = dialog.current;
    const opener = document.activeElement;
    element?.showModal();
    return () => {
      element?.close();
      // React removes the dialog before the browser can return the focus.
      if (!(opener instanceof HTMLElement)) return;
      if (opener.isConnected) opener.focus();
      else document.querySelector("main")?.focus();
    };
  }, []);

  return (
    <dialog
      ref={dialog}
      className="dialog"
      aria-labelledby={titleId}
      onCancel={(event) => {
        // The parent decides, so that the page and the dialog agree on whether it is open.
        event.preventDefault();
        onClose?.();
      }}
      onKeyDown={(event) => {
        // A browser closes the dialog at the second Escape, whatever `cancel` says.
        if (event.key !== "Escape") return;
        event.preventDefault();
        onClose?.();
      }}
    >
      <h2 id={titleId}>{title}</h2>
      {children}
      {actions && <div className="dialog__actions">{actions}</div>}
    </dialog>
  );
}
