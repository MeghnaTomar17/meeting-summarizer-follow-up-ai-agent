import { Icon } from "./Icon";
import type { ReactNode } from "react";

export function StatePanel({ kind, title, description, action, className = "" }: {
  kind: "error" | "empty";
  title: string;
  description: string;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div className={`state-panel state-panel-${kind} ${className}`.trim()} role={kind === "error" ? "alert" : undefined}>
      <div><p className="eyebrow"><Icon name={kind === "error" ? "refresh" : "wave"} size={16} /> {kind === "error" ? "Could not load" : "Nothing here yet"}</p><h2>{title}</h2><p>{description}</p></div>
      {action}
    </div>
  );
}
