import { useQuery } from "@tanstack/react-query";
import { Link, Navigate, useLocation, useParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { canEditSettings, canViewDocuments, canViewSettings } from "../../auth/roles";
import { useFeatures } from "../../auth/useFeatures";
import { SUPPORT_ROLE, useMyBusinesses } from "../../auth/useMyBusinesses";
import { usePaymentsOn } from "../payments/usePayments";
import { FEATURES } from "../../features";
import { formatDate } from "../../format/dates";
import { addressOf } from "../../kit/AddressFields";
import { Banner } from "../../kit/Banner";
import { useInvoicingOff } from "../../kit/Invoicing";
import { Loading } from "../../kit/Loading";
import { NoAccess } from "../../kit/NoAccess";
import { NotFound } from "../../kit/NotFound";
import { TopBar } from "../../kit/TopBar";
import { BAND_OPTIONS, PLATFORM_OPTIONS } from "../onboarding/BusinessPage";
import { TEAM_MANAGERS } from "../team/TeamPage";
import { AUDIT_VIEWERS } from "./AuditPage";
import { DATA_EXPORTERS } from "./DataPage";
import { CompanyPage, EDITORS } from "./CompanyPage";
import { FilingPage, FREQUENCY_LABEL } from "./FilingPage";
import { SettingsEyebrow } from "./SettingsEyebrow";
import { useLogo } from "./LogoPage";
import { REMINDER_ROLES } from "./RemindersPage";
import { useSignature } from "./SignaturePage";
import { SUPPORT_VIEWERS } from "./SupportPage";

type Profile = components["schemas"]["ProfileOut"];
type FilingProfile = components["schemas"]["FilingProfileOut"];
type ChannelsOut = components["schemas"]["ChannelsOut"];

function Panel({ title, action, children, id }: { title: string; action?: React.ReactNode; children: React.ReactNode; id: string }) {
  return (
    <section className="panel" aria-labelledby={id}>
      <div className="panel-h">
        <h2 id={id}>{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

function Kv({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="kv-row">
      <span>{label}</span>
      <span>{children}</span>
    </div>
  );
}

/** The address on one line, with the state's name rather than its code. */
function placeLine(p: Profile, stateName?: string | null): string {
  if (!p.address) return "—";
  const a = addressOf(p.address);
  const line = [a.line1, a.line2, a.city].map((x) => x.trim()).filter(Boolean).join(", ");
  const tail = [stateName, a.pin.trim()].filter(Boolean).join(" ");
  return [line, tail].filter(Boolean).join(", ") || "—";
}

/** Business details as they are saved; Change opens the form (mocks v16). */
function CompanySummary({ businessId, canEdit }: { businessId: string; canEdit: boolean }) {
  const profile = useQuery<Profile, ApiError>({
    queryKey: ["b", businessId, "profile"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/profile", { params: { path: { business_id: businessId } } })),
  });
  const p = profile.data;
  const reg = p?.registration;
  const band = p?.previous_turnover_band?.band;
  return (
    <Panel
      id="set-company"
      title="Business details"
      action={canEdit && <Link className="btn btn-secondary btn-sm" to="#company" aria-label="Change business details">Change</Link>}
    >
      {profile.isPending && <Loading rows={3} />}
      {profile.isError && <p className="pad">{errorText(profile.error)}</p>}
      {p && (
        <>
          <Kv label="Legal name">{p.legal_name || "—"}</Kv>
          {p.trade_name && <Kv label="Trade name">{p.trade_name}</Kv>}
          <Kv label={reg?.kind === "gstin" ? "GSTIN" : "Enrolment number"}>
            <span className="num">{(reg?.kind === "gstin" ? reg.gstin : reg?.enrolment_number) ?? "—"}</span>
          </Kv>
          <Kv label="Address">{placeLine(p, reg?.state_name)}</Kv>
          <Kv label="Turnover last year">{BAND_OPTIONS.find((o) => o.value === band)?.label ?? "Not set yet"}</Kv>
        </>
      )}
    </Panel>
  );
}

/** The filing frequency as it is saved; Change opens the chooser. */
function FilingSummary({ businessId, canEdit }: { businessId: string; canEdit: boolean }) {
  const profile = useQuery<FilingProfile, ApiError>({
    queryKey: ["b", businessId, "filing-profile"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/filing-profile", { params: { path: { business_id: businessId } } })),
  });
  const cur = profile.data?.current;
  return (
    <Panel
      id="set-filing"
      title="Filing frequency"
      action={canEdit && profile.data?.gstin && <Link className="btn btn-secondary btn-sm" to="#filing" aria-label="Change filing frequency">Change</Link>}
    >
      {profile.isPending && <Loading rows={3} />}
      {profile.isError && <p className="pad">{errorText(profile.error)}</p>}
      {profile.data && (
        <Kv label="How often you file">
          {cur
            ? `${FREQUENCY_LABEL[cur.frequency as keyof typeof FREQUENCY_LABEL] ?? cur.frequency}, from ${formatDate(cur.effective_from)}.`
            : "Not chosen yet."}
        </Kv>
      )}
    </Panel>
  );
}

/**
 * Where the business sells, as saved (#743). Change opens the Marketplaces page, which also holds the
 * marketplaces' GSTINs and the unit for marketplace sales; the ticks used to be a form on this page.
 */
function PlatformsSummary({ businessId, canEdit }: { businessId: string; canEdit: boolean }) {
  const channels = useQuery<ChannelsOut, ApiError>({
    queryKey: ["b", businessId, "channels"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/channels", { params: { path: { business_id: businessId } } })),
  });
  const ticked = channels.data ? PLATFORM_OPTIONS.filter((o) => channels.data[o.value]).map((o) => o.label) : [];
  return (
    <Panel
      id="set-platforms"
      title="Marketplaces you sell on"
      action={<Link className="btn btn-secondary btn-sm" to={`/b/${businessId}/onboarding/marketplaces`} aria-label={`${canEdit ? "Change" : "See"} marketplaces you sell on`}>{canEdit ? "Change" : "See details"}</Link>}
    >
      {channels.isPending && <Loading rows={3} />}
      {channels.isError && <p className="pad">{errorText(channels.error)}</p>}
      {channels.data && <Kv label="Where you sell">{ticked.length ? ticked.join(", ") : "Not chosen yet"}</Kv>}
    </Panel>
  );
}

/**
 * Business setup at /b/:id/settings (mocks v16): what is saved, in panels, each with Change (business
 * details, filing frequency, where you sell); then the Settings sub-menu in three tiles (#743: invoices and
 * payments; team and access; sign-in, reminders and data), so the sidebar keeps one Settings item. Change opens that part's own form on this page (#company,
 * #filing); each part keeps its own server calls and Save, so one part failing never loses another's
 * edits. The old /settings/company and /settings/filing addresses open those forms.
 */
export function SettingsPage() {
  const { businessId = "" } = useParams();
  const { hash, state } = useLocation();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const member = Boolean(business && business.role !== SUPPORT_ROLE);
  const paymentsSwitch = usePaymentsOn(businessId, Boolean(FEATURES.invoicing && business && canViewDocuments(business)));
  // #601: the Invoice signature link shows only while the feature is switched on (the server says so).
  const sees = Boolean(business && canViewSettings(business)); // a member, or support the owner shared the settings with (D-195)
  const signature = useSignature(businessId, sees && FEATURES.invoicing);
  // #613: likewise the Invoice logo link.
  const logo = useLogo(businessId, sees && FEATURES.invoicing);
  const off = useInvoicingOff(sees && FEATURES.invoicing ? businessId : undefined); // #814: its settings wait until it is on again
  const features = useFeatures(); // #622: Email reminders shows only while the reminders switch is on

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
  if (!business) return <NotFound />;
  if (!sees) return <NoAccess businessId={businessId} />;

  const base = `/b/${businessId}/settings`;
  const canEdit = EDITORS.has(business.role);
  // An invoice that needs last year's band sends people straight to the business details form.
  const fromInvoice = Boolean((state as { backTo?: unknown } | null)?.backTo) || hash === "#last-year-band";
  const part = !member ? null : hash === "#company" || fromInvoice ? "company" : hash === "#filing" ? "filing" : null;

  const paymentsOn = paymentsSwitch; // #599: only while the server's payments switch is on
  // #743: the old "Team, security and plan" tile held eleven links in one wrapped line. They now sit in three
  // tiles of their own, one link per row, each tile left out when the role can open none of its links.
  const groups: { id: string; title: string; links: [boolean, string, string][] }[] = [
    {
      id: "set-invoices",
      title: "Invoices and payments",
      links: [
        [sees && FEATURES.invoicing, "invoicing", "Invoicing on or off"],
        [member && FEATURES.invoicing && !off, "plan", "Invoicing plan"],
        [sees && FEATURES.invoicing && !off, "numbering", "Invoice numbering"],
        [sees && FEATURES.invoicing && !off, "round-off", "Round off"],
        [sees && FEATURES.invoicing, "stock", "Stock"],
        [sees && FEATURES.invoicing && !off && Boolean(logo.data?.available), "logo", "Invoice logo"],
        [sees && FEATURES.invoicing && !off && Boolean(signature.data?.available), "signature", "Invoice signature"],
        [member && FEATURES.invoicing && !off && paymentsOn && canEditSettings(business.role), "payments", "UPI QR and bank details"],
      ],
    },
    {
      id: "set-team",
      title: "Team and access",
      links: [
        [TEAM_MANAGERS.has(business.role), "team", "Your team"],
        [SUPPORT_VIEWERS.has(business.role), "support", "Support access"],
        [AUDIT_VIEWERS.has(business.role), "audit", "Audit log"],
      ],
    },
    {
      id: "set-account",
      title: "Sign-in, reminders and data",
      links: [
        [member, "security", "Two-step sign-in"],
        [member && Boolean(features.due_reminders) && REMINDER_ROLES.has(business.role), "reminders", "Email reminders"],
        [member, "tips", "Tips and offers"],
        [member && Boolean(features.data_export) && DATA_EXPORTERS.has(business.role), "data", "Your data"],
      ],
    },
  ];
  const more = groups.map((g) => {
    const shown = g.links.filter(([on]) => on);
    if (shown.length === 0) return null;
    return (
      <Panel key={g.id} id={g.id} title={g.title}>
        <ul className="set-links">
          {shown.map(([, path, label]) => (
            <li key={path}>
              <Link to={`${base}/${path}`}>
                <span>{label}</span>
                <span className="chev" aria-hidden="true">›</span>
              </Link>
            </li>
          ))}
        </ul>
      </Panel>
    );
  });

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide">
        <SettingsEyebrow businessId={businessId} />
        <h1>Business setup</h1>
        {/* While a part's form is open, the lead gives way so the form fits one laptop screen (#404). */}
        {!part && member && <p className="lead">Change how you file or where you sell at any time. Deadlines update straight away.</p>}

        {part ? (
          <>
            <p className="back">
              <Link to={base}>Back to Business setup</Link>
            </p>
            <div className="panel pad setup-edit">{part === "company" ? <CompanyPage embedded /> : <FilingPage embedded />}</div>
          </>
        ) : (
          <>
            {sees && (
              <div className="grid2 setup-grid">
                <CompanySummary businessId={businessId} canEdit={canEdit} />
                <div>
                  <FilingSummary businessId={businessId} canEdit={canEdit} />
                  <PlatformsSummary businessId={businessId} canEdit={canEdit} />
                </div>
              </div>
            )}
            <div className="setup-more">{more}</div>
          </>
        )}
      </main>
    </>
  );
}

/** The old per-part addresses (still in links, bookmarks and the server's Home hrefs) open that part's form here. */
export function ToBusinessSetup({ part }: { part?: "company" | "filing" }) {
  const { businessId = "" } = useParams();
  return <Navigate to={`/b/${businessId}/settings${part ? `#${part}` : ""}`} replace />;
}
