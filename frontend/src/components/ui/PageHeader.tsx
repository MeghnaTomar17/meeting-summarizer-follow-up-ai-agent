import type { ReactNode } from "react";

export function PageHeader({ eyebrow, title, description, action, titleId }: {
  eyebrow: string;
  title: string;
  description?: string;
  action?: ReactNode;
  titleId?: string;
}) {
  return (
    <div className="page-header">
      <div className="page-heading-copy">
        <p className="eyebrow">{eyebrow}</p>
        <h1 id={titleId}>{title}</h1>
        {description && <p className="page-description">{description}</p>}
      </div>
      {action && <div className="page-header-action">{action}</div>}
    </div>
  );
}
