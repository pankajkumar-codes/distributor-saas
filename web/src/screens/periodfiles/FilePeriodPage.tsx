import { useState, type ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import { canViewReturns, isSupport } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { formatDate, formatDateTimeIst } from "../../format/dates";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Loading } from "../../kit/Loading";
import { NotFound } from "../../kit/NotFound";
import { SelectField } from "../../kit/SelectField";
import { MembersOnly, useSupportView } from "../../kit/SupportView";
import { TopBar } from "../../kit/TopBar";
import { ExportPanel, type ExportJob } from "../filing/ExportPanel";
import { FiledPanel } from "../filing/FiledPanel";
import { useReturnDetail } from "../filing/returns";
import { finishedPeriods, type PeriodKind } from "./periods";
import { GATE_REASON_TEXT, useConfirm, useGate, useNoSales, useOpenFile, type Gate, type GateItem } from "./useGate";
import { useFilingProfile } from "./usePeriodFiles";
import { NoAccess } from "../../kit/NoAccess";
import { LedgerHead, Panel } from "../filing/ledger";

const ITEM_TEXT: Record<GateItem, string> = {
  purchases_uploaded: "I have uploaded all my purchase invoices for this period",
  invoices_in_portal: "Every invoice for this period is in the portal",
};

/** Why the button is closed, in words, for each code the server gives. */

const PLATFORM_NAME = { amazon: "Amazon", flipkart: "Flipkart", meesho: "Meesho" } as const;

const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** "2026-10" as "Oct 2026". */
const monthText = (ym: string) => `${MONTH_NAMES[Number(ym.slice(5, 7)) - 1] ?? ym.slice(5, 7)} ${ym.slice(0, 4)}`;

const today = () => new Date().toISOString().slice(0, 10);

function Checks({ gate, businessId, kind, start }: { gate: Gate; businessId: string; kind: PeriodKind; start: string }) {
  const confirm = useConfirm(businessId, kind, start);
  const support = useSupportView() !== undefined;
  return (
    <fieldset disabled={support || confirm.isPending || !gate.ended} className="checks pad">
      <legend className="visually-hidden">Before you file</legend>
      {gate.confirmations.map((c) => (
        <div key={c.item}>
          <label className="check">
            <input type="checkbox" checked={c.confirmed && !c.stale} onChange={(e) => confirm.mutate({ item: c.item, confirmed: e.target.checked })} /> {ITEM_TEXT[c.item]}
          </label>
          {c.confirmed && !c.stale && c.at && <p className="hint">Confirmed on {formatDateTimeIst(c.at)}. This is kept in your audit log.</p>}
          {c.stale && <p className="hint">You confirmed this, but your records changed since. Tick it again once it is true.</p>}
        </div>
      ))}
      {confirm.error && <Banner tone="error">{errorText(confirm.error)}</Banner>}
    </fieldset>
  );
}

/**
 * The return the button opened, with its file and its lock right here: take the GSTR-1 file, file it on the GST portal, then say
 * when you filed it and the ARN, and the return is locked as it is. The same panels as the return screen, so the rules are the same.
 */
function ReturnControls({ businessId, instanceId, role, action }: { businessId: string; instanceId: string; role: string; action?: ReactNode }) {
  const detail = useReturnDetail(businessId, instanceId);
  const [job, setJob] = useState<ExportJob>(null);
  if (detail.isPending) return <p aria-busy="true">Loading the return…</p>;
  if (detail.isError) return <Banner tone="error">{errorText(detail.error)}</Banner>;
  const d = detail.data;
  return (
    <section aria-labelledby={`ret-${instanceId}`} className="ret">
      <div className={action ? "head2 bar" : "head2"}>
        {action}
        <h2 id={`ret-${instanceId}`}>
          {d.instance.form === "GSTR1" ? "GSTR-1" : d.instance.form} return, {d.instance.period_label}
        </h2>
        <Link to={`/b/${businessId}/filing/${instanceId}`}>Open the full return</Link>
      </div>
      <div className="grid2">
        {d.export && d.instance.status !== "filed_locked" && <ExportPanel businessId={businessId} instanceId={instanceId} gate={d.export} fingerprint={d.fingerprint} job={job && job.madeFor === d.fingerprint ? job : null} onJob={setJob} guideHref={`/b/${businessId}/filing/${instanceId}/portal-guide`} />}
        <FiledPanel businessId={businessId} instance={d.instance} role={role} />
      </div>
    </section>
  );
}

/**
 * The marketplace-files step (R3-M4): only the platforms the business sells on, and only the months still missing. Each
 * month is met by uploading the file or by saying there were no sales there. Nothing shows when nothing is missing.
 */
function PlatformStep({ gate, businessId, kind, start }: { gate: Gate; businessId: string; kind: PeriodKind; start: string }) {
  const none = useNoSales(businessId, kind, start);
  if (gate.platform_files.length === 0) return null;
  return (
    <Panel title="Marketplace files" aside={<span className="hint">A file for every month, or say there were no sales</span>}>
      <div className="tablewrap">
        <table className="rowcards lt dense nowrap">
          <thead className="visually-hidden">
            <tr>
              <th scope="col">Marketplace</th>
              <th scope="col">Month</th>
              <th scope="col">File</th>
              <th scope="col" className="r">
                <span className="visually-hidden">What to do</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {gate.platform_files.flatMap((p) =>
              p.missing_months.map((m) => (
                <tr key={`${p.platform}-${m}`}>
                  <td data-label="Marketplace">{PLATFORM_NAME[p.platform]}</td>
                  <td data-label="Month" className="num">{monthText(m)}</td>
                  <td data-label="File">
                    <span className="chip">No file yet</span>
                  </td>
                  <td className="r">
                    <MembersOnly>
                      <Link to={`/b/${businessId}/uploads`}>Upload it</Link> or{" "}
                      <Button type="button" variant="link" disabled={none.isPending} onClick={() => none.mutate({ platform: p.platform, month: m })}>
                        We had no sales there
                        <span className="visually-hidden">{` on ${PLATFORM_NAME[p.platform]} in ${monthText(m)}`}</span>
                      </Button>
                    </MembersOnly>
                  </td>
                </tr>
              )),
            )}
          </tbody>
        </table>
      </div>
      {none.error && <Banner tone="error">{errorText(none.error)}</Banner>}
    </Panel>
  );
}

/**
 * File from your own invoices (R3-M1, R3-M2): pick a month (or quarter), confirm the two things, then press the button. The
 * server says whether the button is open and why not; this screen shows it. It opens only after the period has ended.
 */
export function FilePeriodPage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const allowed = Boolean(business && canViewReturns(business));
  const profile = useFilingProfile(businessId, allowed);
  const quarterly = profile.data?.current?.frequency === "quarterly";
  // A link from a return or Home names the period (#525): ?kind=month&start=2026-11-01.
  const [params] = useSearchParams();
  const [kind, setKind] = useState<PeriodKind>(params.get("kind") === "quarter" ? "quarter" : "month");
  // Without a period in the link, the page opens on the newest finished period, as the mock does (#737).
  const newest = (k: PeriodKind) => finishedPeriods(k, today(), 1)[0]?.start ?? "";
  const [start, setStart] = useState(/^\d{4}-\d{2}-01$/.test(params.get("start") ?? "") ? (params.get("start") as string) : newest(params.get("kind") === "quarter" ? "quarter" : "month"));
  const gate = useGate(businessId, kind, start, allowed);
  const open = useOpenFile(businessId, kind, start);

  if (businesses.isPending) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (businesses.error) {
    return (
      <main className="page">
        <Banner tone="error">{errorText(businesses.error)}</Banner>
      </main>
    );
  }
  if (!business) return <NotFound />;
  if (!allowed) return <NoAccess businessId={businessId} />;
  const g = gate.data;
  const reasons = (g?.reasons ?? []).map((r) => GATE_REASON_TEXT[r] ?? "Not ready yet.");
  const opened = g?.gstr1_returns ?? [];
  const getFile = g && !isSupport(business) && (
    <Button type="button" variant={opened.length > 0 ? "secondary" : "primary"} disabled={!g.can_file || open.isPending} onClick={() => open.mutate()}>
      {open.isPending ? "Getting your file…" : "Get my GSTR-1 file"}
    </Button>
  );

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide ledger">
        <LedgerHead
          trail={
            <>
              <Link to={`/b/${businessId}/filing`}>GST filing</Link> / File from your own invoices
            </>
          }
          title="File from your own invoices"
          lead="Choose the period, confirm the two checks, then get your GSTR-1 file. We don't file for you: you upload the file on the GST portal."
        />
        <div className="grid2">
          <div>
            <section className="panel pad period" aria-label="Period">
              <div className={quarterly ? "f2" : undefined}>
                {quarterly && (
                  <SelectField
                    label="For"
                    value={kind}
                    options={[
                      { value: "month", label: "A month" },
                      { value: "quarter", label: "A quarter" },
                    ]}
                    onChange={(e) => {
                      const k = (e.target.value || "month") as PeriodKind;
                      setKind(k);
                      setStart(newest(k));
                    }}
                  />
                )}
                <SelectField
                  label={kind === "month" ? "Month" : "Quarter"}
                  value={start}
                  options={finishedPeriods(kind, today(), 12, true).map((c) => ({ value: c.start, label: c.label }))}
                  onChange={(e) => setStart(e.target.value)}
                />
              </div>
              {g && (
                <p className="hint">
                  Due date: {g.due_date ? formatDate(g.due_date) : g.due_dates}.{!g.ended && <> Filing for this period opens on {formatDate(g.opens_on)}.</>}
                </p>
              )}
            </section>
            {g && <PlatformStep gate={g} businessId={businessId} kind={kind} start={start} />}
          </div>
          <Panel title="Before you file">
            {g ? <Checks gate={g} businessId={businessId} kind={kind} start={start} /> : <p className="pad hint">Choose a period first.</p>}
            {g && (opened.length === 0 || !g.can_file) && (
              <div className="bar pad">
                {getFile}
                {!g.can_file && reasons.length > 0 && (
                  <p className="hint reasons">
                    {reasons.map((r) => (
                      <span key={r}>{r} </span>
                    ))}
                  </p>
                )}
              </div>
            )}
          </Panel>
        </div>
        {gate.error && <Banner tone="error">{errorText(gate.error)}</Banner>}
        {open.error && <Banner tone="error">{errorText(open.error)}</Banner>}
        {g &&
          opened.map((r, i) => (
            <ReturnControls key={r.instance_id} businessId={businessId} instanceId={r.instance_id} role={business.role} action={i === 0 && g.can_file ? getFile : undefined} />
          ))}
      </main>
    </>
  );
}
