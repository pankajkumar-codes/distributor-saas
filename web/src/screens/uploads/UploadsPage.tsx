import { Link, useSearchParams } from "react-router-dom";

import { formatDateTimeIst } from "../../format/dates";
import { Panel } from "../filing/ledger";
import { BundleCard } from "./BundleCard";
import { NextSteps, UploadSteps } from "./NextSteps";
import { groupOf, listsOf, sectionChip, uploadsPath } from "./sections";
import { BillsFound } from "./ToPurchases";
import { UploadsFrame, type FrameData } from "./UploadsFrame";
import { shownName, useBundles } from "./useBundle";

const joined = (names: string[]) => (names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0]);

/**
 * Upload your reports (R1-M3, BRD GF-13): what to do next over every file, a card that leads to each place's own page
 * (#949), and the zip of mixed reports. Uploads belong to the business, not to a period: a file's own months decide where
 * its rows go. Which zip the page follows lives in the URL (`?bundle=<id>`).
 */
export function UploadsPage() {
  const [params, setParams] = useSearchParams();
  const onBundle = (id: string | null) =>
    setParams((prev) => {
      const out = new URLSearchParams(prev);
      if (id) out.set("bundle", id);
      else out.delete("bundle");
      return out;
    });
  return (
    <UploadsFrame
      title="Upload your reports"
      lead={(shown) => {
        const names = shown.filter((s) => s.id !== "own_invoices_excel").map((s) => s.label);
        return `Bring in the sales Kartaa doesn't know about yet: ${names.length ? `your ${joined(names)} orders, and ` : ""}invoices you made outside Kartaa. They go into your GSTR-1 and GSTR-3B. Invoices you make in Kartaa are already there.`;
      }}
    >
      {(data) => (
        <>
          {data.shown.length > 0 && data.uploads.length === 0 && <UploadSteps />}
          <NextSteps businessId={data.businessId} uploads={data.uploads} canUpload={data.canUpload} />
          <BillsFound businessId={data.businessId} uploads={data.uploads} canUpload={data.canUpload} />
          <div className="cardgrid places">
            {data.shown.map((s) => (
              <Place key={s.id} data={data} section={s} />
            ))}
          </div>
          {data.shown.length > 0 && data.canUpload && <BundleCard businessId={data.businessId} bundleId={params.get("bundle")} onBundle={onBundle} />}
          {data.shown.length > 0 && <PastZips businessId={data.businessId} open={params.get("bundle")} />}
        </>
      )}
    </UploadsFrame>
  );
}

function Place({ data, section }: { data: FrameData; section: FrameData["shown"][number] }) {
  const { loaded, failed } = data.list(section.id);
  const mine = data.uploads.filter((u) => listsOf(section.id).includes(u.section)).sort((a, b) => b.created_at.localeCompare(a.created_at));
  const chip = sectionChip(mine);
  const count = (g: ReturnType<typeof groupOf>) => mine.filter((u) => groupOf(u, mine) === g).length;
  const word = mine.length > 0 || !data.canUpload ? "Open" : "Add files";
  const parts = [
    [count("todo"), count("todo") === 1 ? "needs you" : "need you"],
    [count("returns"), "in your returns"],
    [count("out"), "left out"],
  ].filter(([n]) => n);
  return (
    <Panel
      title={section.label}
      aside={chip ? <span className={`chip ${chip.tone}`}>{chip.label}</span> : failed ? <span className="chip">We couldn't load this</span> : loaded ? <span className="chip">Nothing uploaded yet</span> : null}
    >
      <div className="place">
        <p className="hint">{mine.length > 0 ? `${mine.length} ${mine.length === 1 ? "file" : "files"}${parts.length ? `: ${parts.map((p) => p.join(" ")).join(", ")}` : ""}` : section.what}</p>
        <Link className="btn btn-secondary btn-sm" to={uploadsPath(data.businessId, section.id)} aria-label={`${word} ${section.label}`}>
          {word}
        </Link>
      </div>
    </Panel>
  );
}

const ZIP_STATE: Record<string, string> = { classified: "Waiting for you to check the list", rejected: "Not used", expired: "Expired", received: "Being sorted", staging: "Being sent to be read" };

/** The zips sent before, so what each file of one became can be looked up again (#949). */
function PastZips({ businessId, open }: { businessId: string; open: string | null }) {
  const found = useBundles(businessId, true);
  const zips = found.data?.filter((z) => z.id !== open) ?? [];
  if (zips.length === 0) return null;
  return (
    <details className="panel past-zips">
      <summary>Zips you sent before ({zips.length})</summary>
      <ul>
        {zips.map((z) => (
          <li key={z.id} className="kv-row">
            <span>
              <Link to={`${uploadsPath(businessId)}?bundle=${z.id}`}>{shownName(z.file_name)}</Link> · {formatDateTimeIst(z.created_at)}
            </span>
            <span>{ZIP_STATE[z.status] ?? `${z.files} ${z.files === 1 ? "file" : "files"}, ${z.read} read`}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}
