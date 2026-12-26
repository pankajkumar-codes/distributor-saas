import { useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";

import type { Membership } from "../auth/landing";
import { canEditSettings } from "../auth/roles";
import { Banner } from "./Banner";
import { Button } from "./Button";
import { Dialog } from "./Dialog";
import { useSupportView } from "./SupportView";
import { useNumbering } from "./useNumbering";

/**
 * Whether the business has turned its own invoicing off (#814, D-186). False while that is loading or can't be read: the
 * server refuses what may not be made either way, so a button shown too early ends in its message and nothing else.
 */
export function useInvoicingOff(businessId: string | undefined): boolean {
  return useNumbering(businessId).data?.invoicing === false;
}

/** The way to turn it on: a link for those who may, else who to ask. The role is the one the page already loaded. */
function useMayTurnOn(businessId: string): boolean {
  const mine = useQueryClient().getQueryData<Membership[]>(["me", "businesses"])?.find((b) => b.business_id === businessId);
  return Boolean(mine && canEditSettings(mine.role));
}

const settingPath = (businessId: string) => `/b/${businessId}/settings/invoicing`;
const ASK = "Ask an owner or admin of this business to turn it on.";

/** The same message on a page: Issued invoices, an invoice, and the pages that can't be used while it is off. */
export function InvoicingOffNotice({ businessId, doing = "create invoices" }: { businessId: string; doing?: string }) {
  const mayTurnOn = useMayTurnOn(businessId);
  if (useSupportView()) return <Banner>This business has turned invoicing off.</Banner>;
  return (
    <Banner>
      Invoicing is off. {mayTurnOn ? <><Link to={settingPath(businessId)}>Turn it on in Settings</Link> to {doing}.</> : ASK}
    </Banner>
  );
}

/**
 * A link to somewhere invoices are made or adjusted. While invoicing is off it stays on the screen, greyed out, and pressing
 * it says why and how to turn invoicing on, which a phone, with no hover, needs too.
 */
export function InvoicingLink({ businessId, to, className, current, doing = "create invoices", children }: { businessId: string; to: string; className?: string; current?: boolean; doing?: string; children: ReactNode }) {
  const off = useInvoicingOff(businessId);
  const mayTurnOn = useMayTurnOn(businessId);
  const [open, setOpen] = useState(false);
  if (!off) {
    return (
      <Link className={className} to={to} aria-current={current ? "page" : undefined}>
        {children}
      </Link>
    );
  }
  return (
    <>
      <button type="button" className={`${className ?? ""} is-off`.trim()} aria-disabled="true" onClick={() => setOpen(true)}>
        {children}
      </button>
      {open &&
        // On the body: the top bar and the phone menu are layers of their own, and the pop-up must cover them.
        createPortal(
          <Dialog
            title="Invoicing is off"
            onClose={() => setOpen(false)}
            footer={
              <>
                <Button type="button" variant="secondary" onClick={() => setOpen(false)}>
                  Go back
                </Button>
                {mayTurnOn && (
                  <Link className="btn btn-primary" to={settingPath(businessId)}>
                    Turn it on
                  </Link>
                )}
              </>
            }
          >
            <p>{mayTurnOn ? `Turn it on in Settings to ${doing}.` : ASK}</p>
          </Dialog>,
          document.body,
        )}
    </>
  );
}
