import type { ReactNode } from "react";

export function Panel({ id, eyebrow, title, action, className = "", children }: {
  id: string;
  eyebrow?: string;
  title: string;
  action?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <section className={`dashboard-panel ${className}`.trim()} aria-labelledby={id}>
      <div className="panel-heading">
        <div>{eyebrow && <p className="eyebrow">{eyebrow}</p>}<h2 id={id}>{title}</h2></div>
        {action && <div className="panel-action">{action}</div>}
      </div>
      {children}
    </section>
  );
}
