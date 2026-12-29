import { Fragment } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import { canUpload, canViewUploads } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { NotFound } from "../../kit/NotFound";
import { MembersOnly } from "../../kit/SupportView";
import { TopBar } from "../../kit/TopBar";
import { LedgerHead } from "../filing/ledger";
import { sectionsFor, type Section } from "./sections";
import { NextSteps, UploadSteps } from "./NextSteps";
import { useReadAgain } from "./useReadAgain";
import { useUploads } from "./useUpload";
import { BundleCard } from "./BundleCard";
import { OwnInvoicesCard } from "./OwnInvoicesCard";
import { OwnAiCard } from "../ownai/OwnAiCard";
import { UploadCard } from "./UploadCard";
import { useChannels } from "./useChannels";
import { useCrosscheck } from "./useCrosscheck";
import { NoAccess } from "../../kit/NoAccess";
import { Loading } from "../../kit/Loading";

const joined = (names: string[]) => (names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0]);

/**
 * Upload your reports (R1-M3, BRD GF-13). Every section is optional. Uploads belong to the
 * business, not to a period: the file's own months decide where its rows go. Which upload each
 * card is following lives in the URL (`?amazon=<id>`), so a reload picks up where it was.
 */
export function UploadsPage() {
  const { businessId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const channels = useChannels(businessId, Boolean(business && canViewUploads(business)));

  const hasOwn = (channels.data?.own_invoices ?? false) && Boolean(business && canViewUploads(business));
  const cross = useCrosscheck(businessId, hasOwn);

  const shown = channels.data ? sectionsFor(channels.data) : [];
  const has = (id: Section) => shown.some((s) => s.id === id);
  const lists = [
    useUploads(businessId, "amazon", has("amazon")),
    useUploads(businessId, "flipkart", has("flipkart")),
    useUploads(businessId, "meesho", has("meesho")),
    useUploads(businessId, "own_invoices_excel", has("own_invoices_excel")),
    useUploads(businessId, "own_invoices_pdf", has("own_invoices_excel")),
  ];
  const uploads = lists.flatMap((l) => l.data ?? []);
  const readAgain = useReadAgain(businessId, uploads, Boolean(business && canUpload(business.role)));

  if (businesses.isPending) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (businesses.error) {
    return (
      <main className="page page-wide">
        <Banner tone="error">{errorText(businesses.error)}</Banner>
      </main>
    );
  }
  // The server answers anyone without uploads.view (billing, support-less others) with a 404.
  if (!business) return <NotFound />;
  if (!canViewUploads(business)) return <NoAccess businessId={businessId} />;

  const follow = (section: string, uploadId: string | null) =>
    setParams((prev) => {
      const out = new URLSearchParams(prev);
      if (uploadId) out.set(section, uploadId);
      else out.delete(section);
      return out;
    });

  const names = shown.filter((s) => s.id !== "own_invoices_excel").map((s) => s.label);
  const differ = cross.data ? cross.data.mismatches.length + cross.data.only_in_excel.length + cross.data.only_in_pdf.length : 0;
  // The cross-check lives with your own invoices (mocks v16): the validate note, or the result with a link to it.
  const ownNote = hasOwn && cross.data && (
    <>
      {cross.data.show_validate_note && (
        <Banner>
          <b>Upload your invoices as PDFs and we can validate.</b> With your PDF invoices we check every row of your Excel sheet against the invoice itself.
        </Banner>
      )}
      {cross.data.compared && (
        <div className={`issue ${differ > 0 ? "bad" : "ok"}`} role="status">
          <span className="ic" aria-hidden="true">
            {differ > 0 ? "!" : "✓"}
          </span>
          <div className="tx">
            <b>{differ > 0 ? `${differ} invoices differ between your PDFs and your Excel sheet.` : "Your PDFs and your Excel sheet match."}</b>
          </div>
          <Link to={`/b/${businessId}/uploads/crosscheck`}>{differ > 0 ? "Review the differences" : "See the cross-check"}</Link>
        </div>
      )}
    </>
  );

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide ledger">
        <LedgerHead
          trail={
            <>
              <Link to={`/b/${businessId}/filing`}>GST filing</Link> / Upload your reports
            </>
          }
          title="Upload your reports"
          lead={`Bring in the sales Kartaa doesn't know about yet: ${names.length ? `your ${joined(names)} orders, and ` : ""}invoices you made outside Kartaa. They go into your GSTR-1 and GSTR-3B. Invoices you make in Kartaa are already there.`}
        />
        {shown.length > 0 && uploads.length === 0 && <UploadSteps />}
        {readAgain > 0 && (
          <Banner>
            <b>Kartaa has been updated since you added {readAgain === 1 ? "one of these files" : `${readAgain} of these files`}.</b> It is reading {readAgain === 1 ? "it" : "them"} again, so you don't need to upload {readAgain === 1 ? "it" : "them"} again.
          </Banner>
        )}
        <NextSteps businessId={businessId} uploads={uploads} canUpload={canUpload(business.role)} />
        {channels.isPending && <Loading query={channels} />}
        {channels.error && (
          <Banner tone="error">
            We couldn't load where you sell. {errorText(channels.error)}{" "}
            <Button type="button" variant="link" onClick={() => channels.refetch()}>
              Try again
            </Button>
          </Banner>
        )}
        {channels.data && shown.length === 0 && (
          <Banner>
            <MembersOnly instead="The business hasn't said where it sells yet.">
            You haven't said where you sell yet. <Link to={`/b/${businessId}/settings`}>Choose it in Business details</Link>, then come back to add your files.
            </MembersOnly>
          </Banner>
        )}
        <div className="cardgrid flow2">
          {shown.map((s) =>
            s.id === "own_invoices_excel" ? (
              <Fragment key={s.id}>
                <OwnInvoicesCard businessId={businessId} label={s.label} hint={s.hint} canUpload={canUpload(business.role)} note={ownNote} />
                <OwnAiCard businessId={businessId} canUpload={canUpload(business.role)} />
              </Fragment>
            ) : (
              <UploadCard
                key={s.id}
                businessId={businessId}
                section={s.id}
                label={s.label}
                hint={s.hint}
                canUpload={canUpload(business.role)}
                uploadId={params.get(s.id)}
                onUpload={(id) => follow(s.id, id)}
              />
            ),
          )}
        </div>
        {shown.length > 0 && canUpload(business.role) && <BundleCard businessId={businessId} bundleId={params.get("bundle")} onBundle={(id) => follow("bundle", id)} />}
      </main>
    </>
  );
}
