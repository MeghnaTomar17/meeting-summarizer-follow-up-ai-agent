import { useId, useLayoutEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./Icon";

export function Dialog({ title, onDismiss, children, variant = "confirm" }: {
  title: string;
  onDismiss: () => void;
  children: ReactNode;
  variant?: "drawer" | "overview-drawer" | "palette" | "confirm";
}) {
  const id = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const node = dialog.current!;
    const previous = document.activeElement;
    if (node.showModal) node.showModal();
    else node.open = true;
    (node.querySelector<HTMLElement>("[data-cancel], input") ?? node.querySelector("button"))?.focus();
    return () => {
      node.close?.();
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus({ preventScroll: true });
    };
  }, []);
  return createPortal(<dialog ref={dialog} className={variant} aria-labelledby={id}
    onCancel={event => { event.preventDefault(); onDismiss(); }}
    onKeyDown={event => {
      if (event.key === "Escape" && !event.defaultPrevented) { event.preventDefault(); onDismiss(); }
    }}
    onClick={event => { if (event.target === event.currentTarget) onDismiss(); }}>
    <div className="dialog-content">
      <header><h2 id={id}>{title}</h2>
        <button className="symbol" type="button" aria-label="Close" onClick={onDismiss}><Icon name="close" /></button>
      </header>
      {children}
    </div>
  </dialog>, document.body);
}
