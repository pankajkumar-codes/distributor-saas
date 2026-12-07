import { Link, useParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import { canCreateDocuments, canMarkPaid, canViewDocuments } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { Banner } from "../../kit/Banner";
import { NotFound } from "../../kit/NotFound";
import { TopBar } from "../../kit/TopBar";
import { usePaymentsOn } from "../payments/usePayments";
import { FinalizedPanel } from "./FinalizedPanel";
import { useDocument } from "./useFinalize";
import { NoAccess } from "../../kit/NoAccess";
import { Loading } from "../../kit/Loading";

/** One issued invoice, read from the server, so the PDF is there after a reload or on another day. */
export function DocumentPage() {
  const { businessId = "", documentId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const doc = useDocument(businessId, documentId);
  const paymentsOn = usePaymentsOn(businessId, Boolean(business && canViewDocuments(business.role)));
  if (businesses.isPending) return <main className="page" aria-busy="true"><p>Loading…</p></main>;
  if (!business) return <NotFound />;
  if (!canViewDocuments(business.role)) return <NoAccess businessId={businessId} />; // documents.view (#522)
  if (doc.error?.status === 404) return <NotFound />;
  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide">
        {!doc.data && (
          <>
            <p className="eyebrow">
              <Link to={`/b/${businessId}/documents`}>Sell / Issued invoices</Link>
            </p>
            <h1>Invoice issued</h1>
          </>
        )}
        {doc.error && <Banner tone="error">{errorText(doc.error)}</Banner>}
        {doc.isPending && <Loading query={doc} />}
        {doc.data && (
          <FinalizedPanel
            businessId={businessId}
            businessName={business.display_name}
            doc={doc.data}
            mayAdjust={canCreateDocuments(business.role)}
            payments={paymentsOn ? { business: business.display_name, mayRecord: canMarkPaid(business.role) } : undefined}
          />
        )}
      </main>
    </>
  );
}
