import { useEffect, useRef, type ReactNode } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { InvoicingLink } from "./Invoicing";
import { NavIcon } from "./NavIcon";

export type MenuGroup = { label: string; items: { key: string; label: string; icon: string; to: string; current: boolean; off?: boolean }[] };

const MENU = "phoneMenu";

/**
 * Whether the phone menu is open. It is kept in the browser's history entry, not in the page: the phone's Back button then
 * closes the menu instead of leaving the page, and following any link closes it because the new entry does not carry it.
 */
export function usePhoneMenu() {
  const location = useLocation();
  const navigate = useNavigate();
  const state = location.state as Record<string, unknown> | null;
  const open = state?.[MENU] === true;
  const toggle = () => {
    if (open) navigate(-1);
    else navigate({ pathname: location.pathname, search: location.search, hash: location.hash }, { state: { ...state, [MENU]: true } });
  };
  return { open, toggle };
}

/** "Monthly/quarterly files" may break after its slash: the whole word is wider than a tile. */
function breakable(label: string): ReactNode {
  const [first, ...rest] = label.split("/");
  return rest.length ? <>{first}/<wbr />{rest.join("/")}</> : label;
}

/** Every screen of the sidebar, for a phone (#802): it fills the space above the tab bar while More is on. */
export function PhoneMenu({ id, businessId, groups, onClose, children }: { id: string; businessId: string; groups: MenuGroup[]; onClose: () => void; children?: ReactNode }) {
  const box = useRef<HTMLElement>(null);
  useEffect(() => {
    box.current?.focus();
    document.documentElement.classList.add("menu-open"); // the page behind must not scroll
    return () => document.documentElement.classList.remove("menu-open");
  }, []);
  return (
    <nav ref={box} id={id} className="phonemenu" aria-label="All screens" tabIndex={-1} onKeyDown={(e) => e.key === "Escape" && onClose()}>
      {children}
      {groups.map((g) => (
        <div key={g.label}>
          <div className="grp">{g.label}</div>
          <div className="phonemenu-grid">
            {g.items.map((item) => item.off ? (
              <InvoicingLink key={item.key} businessId={businessId} to={item.to}>
                <NavIcon d={item.icon} />
                <span>{breakable(item.label)}</span>
              </InvoicingLink>
            ) : (
              <Link key={item.key} to={item.to} aria-current={item.current ? "page" : undefined}>
                <NavIcon d={item.icon} />
                <span>{breakable(item.label)}</span>
              </Link>
            ))}
          </div>
        </div>
      ))}
    </nav>
  );
}
