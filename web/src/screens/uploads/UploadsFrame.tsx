import type { ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import { canUpload, canViewUploads } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Loading } from "../../kit/Loading";
import { NoAccess } from "../../kit/NoAccess";
import { NotFound } from "../../kit/NotFound";
import { MembersOnly } from "../../kit/SupportView";
import { TopBar } from "../../kit/TopBar";
import { LedgerHead } from "../filing/ledger";
import { SECTIONS, sectionsFor, uploadsPath, type Section, type Upload } from "./sections";
import { UploadNav } from "./UploadNav";
import { useChannels } from "./useChannels";
import { useReadAgain } from "./useReadAgain";
import { useUploads } from "./useUpload";

export type FrameData = {
  businessId: string;
  shown: typeof SECTIONS;
  uploads: Upload[];
  canUpload: boolean;
  /** The list of a section has loaded, failed, or neither yet; a page makes no claim about files before that. */
  list: (section: Section) => { loaded: boolean; failed: boolean; retry: () => void };
};

type Props = { section?: Section; title: string; lead: (shown: typeof SECTIONS) => ReactNode; children: (data: FrameData) => ReactNode };

/**
 * What the pages of Upload your reports share (#949): who may look, where the business sells, every section's files (one
 * request each, shared by the pages), the links between the pages, and the note that files are being read again.
 */
export function UploadsFrame({ section, title, lead, children }: Props) {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const channels = useChannels(businessId, Boolean(business && canViewUploads(business)));
  const shown = channels.data ? sectionsFor(channels.data) : [];
  const has = (id: Section) => shown.some((s) => s.id === id);
  const lists = {
    amazon: useUploads(businessId, "amazon", has("amazon")),
    flipkart: useUploads(businessId, "flipkart", has("flipkart")),
    meesho: useUploads(businessId, "meesho", has("meesho")),
    own_invoices_excel: useUploads(businessId, "own_invoices_excel", has("own_invoices_excel")),
    own_invoices_pdf: useUploads(businessId, "own_invoices_pdf", has("own_invoices_excel")),
  };
  const uploads = Object.values(lists).flatMap((l) => l.data ?? []);
  const mayUpload = Boolean(business && canUpload(business.role));
  const readAgain = useReadAgain(businessId, uploads, mayUpload);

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
  if (section && channels.data && !has(section)) return <NotFound />;

  const them = readAgain === 1 ? "it" : "them";
  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide ledger">
        <LedgerHead
          trail={
            <>
              <Link to={`/b/${businessId}/filing`}>GST filing</Link> / {section ? <Link to={uploadsPath(businessId)}>Upload your reports</Link> : "Upload your reports"}
              {section && ` / ${title}`}
            </>
          }
          title={title}
          lead={lead(shown)}
        />
        {shown.length > 0 && <UploadNav businessId={businessId} shown={shown} uploads={uploads} />}
        {readAgain > 0 && (
          <Banner>
            <b>Kartaa has been updated since you added {readAgain === 1 ? "one of these files" : `${readAgain} of these files`}.</b> It is reading {them} again, so you don't need to upload {them} again.
          </Banner>
        )}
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
        {channels.data &&
          children({
            businessId,
            shown,
            uploads,
            canUpload: mayUpload,
            list: (id) => {
              const mine = id === "own_invoices_excel" ? [lists.own_invoices_excel, lists.own_invoices_pdf] : [lists[id]];
              return { loaded: mine.every((l) => l.isSuccess), failed: mine.some((l) => l.isError), retry: () => mine.forEach((l) => void l.refetch()) };
            },
          })}
      </main>
    </>
  );
}
