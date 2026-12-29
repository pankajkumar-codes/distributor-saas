import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { errorText } from "../../api/errors";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Loading } from "../../kit/Loading";
import { Panel } from "../filing/ledger";
import { OwnAiCard } from "../ownai/OwnAiCard";
import { FileList } from "./FileList";
import { FilesForm } from "./FilesForm";
import { NextSteps } from "./NextSteps";
import { AiNote } from "./ReadWithAi";
import { listsOf, SECTIONS, type Section, type Upload } from "./sections";
import { BillsFound } from "./ToPurchases";
import { UploadsFrame, type FrameData } from "./UploadsFrame";
import { useCrosscheck } from "./useCrosscheck";
import { LIST_LIMIT, useOlderUploads } from "./useUpload";

/**
 * One place's own upload page (#949): Amazon, Flipkart, Meesho, or your own invoices. Its upload, what to do next with its
 * files, and every file, whether it was sent here or came in a zip, used or left out.
 */
export function UploadSectionPage({ section }: { section: Section }) {
  const info = SECTIONS.find((s) => s.id === section)!;
  return (
    <UploadsFrame section={section} title={info.label} lead={() => info.hint}>
      {(data) => <SectionBody key={section} data={data} section={section} label={info.label} />}
    </UploadsFrame>
  );
}

function SectionBody({ data, section, label }: { data: FrameData; section: Section; label: string }) {
  const { businessId, canUpload } = data;
  const own = section === "own_invoices_excel";
  const [pages, setPages] = useState(0); // how many older pages were asked for
  const [older, setOlder] = useState<Record<string, Upload[]>>({});
  const recent = data.uploads.filter((u) => listsOf(section).includes(u.section));
  const all = [...new Map([...Object.values(older).flat(), ...recent].map((u) => [u.id, u])).values()].sort((a, b) => b.created_at.localeCompare(a.created_at));
  const { loaded, failed, retry } = data.list(section);
  const more = listsOf(section).some((s) => (pages ? older[`${s}-${pages}`]?.length : recent.filter((u) => u.section === s).length) === LIST_LIMIT);
  return (
    <>
      <Panel title={own ? "Add your invoices" : `Add your ${label} files`}>
        <FilesForm businessId={businessId} section={section} canUpload={canUpload} hasFiles={all.length > 0} />
        {own && <AiNote businessId={businessId} />}
        {own && <CrosscheckNote businessId={businessId} />}
      </Panel>
      {own && <OwnAiCard businessId={businessId} canUpload={canUpload} />}
      <NextSteps businessId={businessId} uploads={recent} canUpload={canUpload} onItsPage />
      <BillsFound businessId={businessId} uploads={recent} canUpload={canUpload} />
      {failed && (
        <Banner tone="error">
          We couldn't load your files.{" "}
          <Button type="button" variant="link" onClick={retry}>
            Try again
          </Button>
        </Banner>
      )}
      {!loaded && !failed && <Loading rows={3} />}
      {loaded && <FileList businessId={businessId} uploads={all} canUpload={canUpload} compact={own} />}
      {pages > 0 && listsOf(section).map((s) => <Older key={`${s}-${pages}`} businessId={businessId} section={s} page={pages} onLoaded={(found) => setOlder((o) => (o[`${s}-${pages}`] ? o : { ...o, [`${s}-${pages}`]: found }))} />)}
      {loaded && more && (
        <Button type="button" variant="secondary" onClick={() => setPages(pages + 1)}>
          Load older files
        </Button>
      )}
    </>
  );
}

function Older({ businessId, section, page, onLoaded }: { businessId: string; section: Section; page: number; onLoaded: (found: Upload[]) => void }) {
  const found = useOlderUploads(businessId, section, page);
  const { data } = found;
  useEffect(() => {
    if (data) onLoaded(data);
  }, [data]); // once per page of files
  if (found.error) return <Banner tone="error">{errorText(found.error)}</Banner>;
  return found.isPending ? <Loading rows={2} /> : null;
}

/** The Excel sheet against the invoice PDFs (mocks v16): the validate note, or the result with a link to it. */
function CrosscheckNote({ businessId }: { businessId: string }) {
  const cross = useCrosscheck(businessId, true);
  if (!cross.data) return null;
  const differ = cross.data.mismatches.length + cross.data.only_in_excel.length + cross.data.only_in_pdf.length;
  return (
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
}
