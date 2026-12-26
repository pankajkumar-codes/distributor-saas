import { Link } from "react-router-dom";

import type { Membership } from "../../auth/landing";
import { SUPPORT_SECTIONS } from "../../auth/supportSections";
import { formatDateTimeIst } from "../../format/dates";
import { EmptyState } from "../../kit/EmptyState";
import { TopBar } from "../../kit/TopBar";

/**
 * The first page of a business opened by our support team (D-195): what the owner shared, why, and until when. It reads
 * nothing of the business itself, so opening it is not a look at the customer's data.
 */
export function SupportHome({ business }: { business: Membership }) {
  const base = `/b/${business.business_id}`;
  const shared = SUPPORT_SECTIONS.filter((s) => business.support_sections?.includes(s.value));
  return (
    <>
      <TopBar title={business.display_name} />
      <main className="page">
        <h1>{business.display_name}</h1>
        <p className="lead">
          {business.support_reason ? `They need help with: ${business.support_reason}` : "They didn't write what they need help with."}
        </p>
        <section className="panel" aria-labelledby="shared-h">
          <div className="panel-h">
            <h2 id="shared-h">What the customer shared with you</h2>
          </div>
          {shared.length === 0 ? (
            <EmptyState title="Nothing yet">They gave access but haven't chosen what to share. Ask them to choose in Settings, Support access.</EmptyState>
          ) : (
            <ul className="set-links">
              {shared.map((s) => (
                <li key={s.value}>
                  <Link to={`${base}${s.path}`}>
                    <span>
                      <strong>{s.label}</strong>
                      <span className="sub2">{s.what}</span>
                    </span>
                    <span className="chev" aria-hidden="true">
                      ›
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>
        <p className="note shared-note">
          {business.support_given_by ? `Access given by ${business.support_given_by}. ` : ""}
          {business.support_ends_at ? `It ends ${formatDateTimeIst(business.support_ends_at)}. ` : ""}
          You can look but not change anything, and every page you open goes into the customer's audit log.
        </p>
      </main>
    </>
  );
}
