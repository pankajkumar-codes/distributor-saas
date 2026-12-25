import type { ReactNode } from "react";
import { Link } from "react-router-dom";

/**
 * What an empty list shows (production-ready item 12, #758): a short title, one line on what will appear here, and
 * the next step as a button when there is one. One look on every list page instead of a plain line of text each.
 */
export function EmptyState({ title, children, action }: { title: string; children?: ReactNode; action?: { to: string; label: string } }) {
  return (
    <div className="empty-state">
      <p className="empty-state-title">{title}</p>
      {children && <p className="empty-state-hint">{children}</p>}
      {action && (
        <Link className="btn btn-primary" to={action.to}>
          {action.label}
        </Link>
      )}
    </div>
  );
}
