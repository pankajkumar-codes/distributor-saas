import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";

import { signOut } from "../auth/session";
import type { Membership } from "../auth/landing";
import { canCreateDocuments, canViewCustomers, canViewDocuments, canViewDrafts, canViewProducts, canViewPurchases, canViewReturns, canViewSettings, canViewUploads, isSupport } from "../auth/roles";
import { useFeatures } from "../auth/useFeatures";
import { FEATURES } from "../features";
import { formatDateTimeIst } from "../format/dates";
import { pageTitle, showClientView } from "../screens/clients/clients";
import { TEAM_SITE } from "../site";
import { Button } from "./Button";
import { GlobalSearch } from "./GlobalSearch";
import { InvoicingLink, useInvoicingOff } from "./Invoicing";
import { KartaaMark } from "./KartaaMark";
import { KartaaWordmark } from "./KartaaWordmark";
import { NAV_GROUPS, NAV_HELP_ICON, PHONE_TABS, currentNav, type NavItem, type NavKey } from "./nav";
import { NavIcon } from "./NavIcon";
import { PhoneMenu, usePhoneMenu } from "./PhoneMenu";
import { noPlaces, useChannels } from "../screens/uploads/useChannels";
import { usePaymentsOn } from "../screens/payments/usePayments";
import { useEmptyLists } from "./useEmptyLists";
import { usePracticeMode } from "./useNumbering";
import { useReturnLinks } from "./useReturnLinks";

/** Whether support was shared the part of the business a menu item opens (D-195). Home lists what was shared, so it is always there. */
function canOpen(support: Membership, key: NavKey): boolean {
  switch (key) {
    case "home":
      return true;
    case "invoice":
      return false;
    case "drafts":
    case "issued":
    case "receivables":
      return canViewDocuments(support);
    case "customers":
      return canViewCustomers(support);
    case "products":
      return canViewProducts(support);
    case "purchases":
      return canViewPurchases(support);
    case "uploads":
      return canViewUploads(support);
    case "filing":
    case "gstr1":
    case "w3b":
    case "fileperiod":
    case "periodfiles":
      return canViewReturns(support);
    case "setup":
      return canViewSettings(support);
  }
}

/** Two letters for the brand tile, from the business name ("Vaashi Essentials" gives "VE"). */
function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  const letters = words.length > 1 ? words[0][0] + words[1][0] : (words[0] ?? "").slice(0, 2);
  return letters.toUpperCase();
}

/**
 * The app shell from mocks v16 (Ledger): a left sidebar with the business and every screen,
 * grouped Home / Sell / GST filing / Settings, and a top bar with search and Sign out.
 * On a phone the sidebar gives way to a bottom tab bar, whose More opens a menu of every screen (#802). A page renders <TopBar/> first and
 * its <main className="page"> next to it; CSS places the main beside the sidebar.
 */
export function TopBar({ title, gstin }: { title?: string; gstin?: string | null }) {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const { businessId } = useParams();
  // The page's own business list, read from the cache without subscribing: the page has
  // already loaded it, and TopBar must never fetch it or refetch it on its own.
  const businesses = useQueryClient().getQueryData<Membership[]>(["me", "businesses"]);
  const mine = businesses?.find((b) => b.business_id === businessId);
  const support = mine && isSupport(mine) ? mine : undefined;
  const base = businessId && mine ? `/b/${businessId}` : null;
  const returns = useReturnLinks(businessId ?? "", !!base);
  // #477: the practice label follows the business's own numbering, not a build flag.
  const numbering = usePracticeMode(base && !support && FEATURES.invoicing ? businessId : undefined);
  // The client view's way back (D-135): only while its switch is on, and not for a support session.
  const roles = (businesses ?? []).map((b) => b.role);
  const features = useFeatures();
  const clientsLink = base && !support && features.client_workspace && showClientView(roles) ? `All ${pageTitle(roles) === "Clients" ? "clients" : "businesses"}` : null;
  const back = clientsLink ? { to: "/clients", label: clientsLink } : null;

  // #599: Money owed appears only once the server says payments are switched on for this business.
  const paymentsOn = usePaymentsOn(base && FEATURES.invoicing ? businessId : undefined, !!mine && canViewDocuments(mine));

  const off = useInvoicingOff(base && !support && FEATURES.invoicing ? businessId : undefined);
  const empty = useEmptyLists(businessId, mine, off);

  // #816: nothing to upload for a business that said all its sales are invoices made here. It changes rarely: read once in a while.
  const places = useChannels(businessId ?? "", !!mine && !support && canViewUploads(mine), 5 * 60_000);
  const nothingToUpload = !off && noPlaces(places.data);

  const show = (item: NavItem) => {
    if (!mine) return false;
    if (item.invoicing && !FEATURES.invoicing) return false;
    if (item.payments && !paymentsOn) return false;
    if (support && !canOpen(support, item.key)) return false;
    if (empty.has(item.key)) return false;
    if (item.key === "uploads" && (nothingToUpload || !canViewUploads(mine))) return false;
    if (item.key === "invoice" && !canCreateDocuments(mine.role)) return false;
    if (item.key === "drafts" && !canViewDrafts(mine)) return false;
    if (item.key === "issued" && !canViewDocuments(mine)) return false; // documents.view: the CA reads them (#522)
    return true;
  };
  const href = (item: NavItem) => {
    if (item.key === "gstr1") return returns.gstr1 ?? `${base}/filing?open=gstr1`; // Your GST filing then opens the return (#863)
    if (item.key === "w3b") return returns.w3b ?? `${base}/filing?open=w3b`;
    return `${base}${item.path}`;
  };
  const current = base ? currentNav(pathname.slice(base.length), returns) : null;

  const menuId = useId();
  const menu = usePhoneMenu();
  const moreButton = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(menu.open);
  useEffect(() => {
    if (wasOpen.current && !menu.open) moreButton.current?.focus();
    wasOpen.current = menu.open;
  }, [menu.open]);
  const helpPath = base ? `${base}/help` : "/help";
  const onHelp = pathname.endsWith("/help");
  // Home is left out: it has its own tab. Help joins Settings, so the menu has everything the sidebar and top bar have.
  const menuGroups = NAV_GROUPS.filter((g) => g.label !== "Home").map((g) => ({
    label: g.label,
    items: [
      ...g.items.filter(show).map((item) => ({ key: item.key as string, label: item.label, icon: item.icon, to: href(item), current: current === item.key, off: off && item.key === "invoice" })),
      ...(g.label === "Settings" && !support ? [{ key: "help", label: "Help", icon: NAV_HELP_ICON, to: helpPath, current: onHelp }] : []),
    ],
  })).filter((g) => g.items.length > 0);
  const search = () => <GlobalSearch businessId={businessId!} invoices={FEATURES.invoicing && !!mine && canViewDocuments(mine)} customers={!!mine && canViewCustomers(mine)} products={!!mine && canViewProducts(mine)} />;
  const practice = () =>
    FEATURES.invoicing && !support && !off && numbering.practice ? (
      numbering.liveAvailable ? (
        <Link className="practice" to={`${base}/settings/numbering`}>
          Practice mode · Turn on live numbering
        </Link>
      ) : (
        <span className="practice">Practice invoices until numbering is confirmed</span>
      )
    ) : null;

  const out = async () => {
    await signOut({ rememberPage: false });
    navigate("/signin", { replace: true });
  };

  return (
    <>
      {support && (
        // LLD-2 §6.2: fixed on every screen of a business opened under a grant.
        <div className="banner banner-info support-view" role="status">
          <span>
            Support view · read-only
            {support.support_ends_at ? ` · ends ${formatDateTimeIst(support.support_ends_at)}` : ""}
          </span>
          {TEAM_SITE && (
            <Link className="btn btn-secondary btn-sm" to="/support">
              Back to team site
            </Link>
          )}
        </div>
      )}
      {base && mine && (
        <aside className="side" aria-label="Business">
          {/* Look C (#737): the Kartaa mark beside the business, and the wordmark with the footer line at the bottom (#670). */}
          <div className="biz">
            <Link className="mark" to={`${base}/home`} aria-label="Kartaa home">
              <KartaaMark size={30} />
            </Link>
            <div>
              <strong>{title ?? mine.display_name}</strong>
              {(gstin ?? mine.gstin) && <span className="num">{gstin ?? mine.gstin}</span>}
              {back && (
                <Link className="clients-link" to={back.to}>
                  {back.label}
                </Link>
              )}
            </div>
          </div>
          <nav aria-label="Main">
            {NAV_GROUPS.map((g) => {
              const items = g.items.filter(show);
              if (!items.length) return null;
              return (
                <div key={g.label} className="side-grp">
                  {g.label !== "Home" && <div className="grp">{g.label}</div>}
                  {items.map((item) => item.key === "invoice" ? (
                    <InvoicingLink key={item.key} businessId={businessId!} to={href(item)} className="side-link" current={current === item.key}>
                      <NavIcon d={item.icon} />
                      {item.label}
                    </InvoicingLink>
                  ) : (
                    // A plain Link: the shell alone decides which item is current, so GSTR-1 and
                    // GSTR-3B (which fall back to /filing) never light up with Your GST filing.
                    <Link
                      key={item.key}
                      to={href(item)}
                      className="side-link"
                      aria-current={current === item.key ? "page" : undefined}
                    >
                      <NavIcon d={item.icon} />
                      {item.label}
                    </Link>
                  ))}
                </div>
              );
            })}
          </nav>
          <div className="side-foot">
            <KartaaWordmark height={18} />
            <p>
            © {new Date().getFullYear()} Kartaa · <Link to="/privacy">Privacy</Link> · <Link to="/terms">Terms</Link>
            </p>
          </div>
        </aside>
      )}
      <header className={base ? "top top-app" : "top"}>
        {base && mine ? (
          <>
            {/* Phone only: the sidebar, which carries the brand on a laptop, is hidden there (#802). */}
            <Link className="phone-brand" to={`${base}/home`}>
              <KartaaMark size={30} />
              <span>
                <KartaaWordmark height={16} />
                <strong className="bizname">{title ?? mine.display_name}</strong>
              </span>
            </Link>
            {back && (
              <Link className="clients-link phone-only" to={back.to}>
                {back.label}
              </Link>
            )}
            {search()}
            <span className="sp" />
            {practice()}
            {FEATURES.invoicing && canCreateDocuments(mine.role) && (
              <InvoicingLink businessId={businessId!} className="btn btn-secondary btn-sm top-new" to={`${base}/invoices/new`}>
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M12 5v14M5 12h14" />
                </svg>
                New invoice
              </InvoicingLink>
            )}
          </>
        ) : title ? (
          <div className="top-brand">
            <span className="mark" aria-hidden="true">
              {initials(title)}
            </span>
            <strong>{title}</strong>
          </div>
        ) : TEAM_SITE ? (
          <Link className="top-brand" to="/" aria-label="Home">
            <KartaaMark size={28} />
          </Link>
        ) : (
          <>
            {!base && (
              <Link className="phone-brand" to="/businesses">
                <KartaaMark size={30} />
                <KartaaWordmark height={16} />
              </Link>
            )}
            <span className="sp" />
          </>
        )}
        {!support && (
          <Link className="help-link" to={helpPath} aria-current={onHelp ? "page" : undefined}>
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <circle cx="12" cy="12" r="9" />
              <path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .8-1 1.5v.7M12 17h.01" />
            </svg>
            Help
          </Link>
        )}
        <Button type="button" variant="link" onClick={out}>
          {/* On the team site a customer's business is open, so say whose account this signs out of. */}
          {TEAM_SITE ? "Sign out of team account" : "Sign out"}
        </Button>
      </header>
      {base && mine && (
        <nav className="tabbar" aria-label="Phone">
          {PHONE_TABS.filter((item) => item.menu || show(item)).map((item) => {
            const here = !menu.open && !!current && item.covers.includes(current); // the open menu is what the person is looking at
            return item.menu ? (
              <button key={item.key} ref={moreButton} type="button" className={here || menu.open ? "on" : undefined} aria-expanded={menu.open} aria-controls={menuId} onClick={menu.toggle}>
                <NavIcon d={item.icon} />
                {item.short}
              </button>
            ) : item.key === "invoice" ? (
              <InvoicingLink key={item.key} businessId={businessId!} to={href(item)} current={here}>
                <NavIcon d={item.icon} />
                {item.short}
              </InvoicingLink>
            ) : (
              <Link key={item.key} to={href(item)} aria-current={here ? "page" : undefined}>
                <NavIcon d={item.icon} />
                {item.short}
              </Link>
            );
          })}
        </nav>
      )}
      {base && mine && menu.open && (
        <PhoneMenu id={menuId} businessId={businessId!} groups={menuGroups} onClose={menu.toggle}>
          {practice()}
          {search()}
        </PhoneMenu>
      )}
    </>
  );
}
