import { useState } from "react";

import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { Dialog } from "../../kit/Dialog";
import { reminderText, whatsappLink, whatsappNumber, type ReminderInvoice } from "./reminder";
import { TEXT_MAX } from "../../kit/limits";

/**
 * Send a reminder on WhatsApp (mocks v1 D, #599 W-1 to W-3). Kartaa sends nothing and stores nothing: Open WhatsApp
 * opens wa.me in a new tab with the message typed in, and the seller presses Send there. The number is optional.
 */
export function ReminderDialog({ customer, business, invoices, owed, upiId, onClose }: {
  customer: string | null;
  business: string;
  invoices: ReminderInvoice[];
  owed: string;
  upiId?: string | null;
  onClose: () => void;
}) {
  const [text, setText] = useState(() => reminderText({ customer, business, invoices, owed, upiId }));
  const [phone, setPhone] = useState("");
  const [copied, setCopied] = useState(false);
  const number = phone.trim() ? whatsappNumber(phone) : null;
  const badNumber = phone.trim() !== "" && number === null;
  const copy = () => {
    void navigator.clipboard?.writeText(text).then(() => setCopied(true), () => setCopied(false));
  };
  return (
    <Dialog
      title="Send a reminder on WhatsApp"
      sub="Kartaa doesn't send anything. WhatsApp opens with this message; you press Send."
      onClose={onClose}
      footer={
        <>
          <Button type="button" variant="secondary" onClick={copy}>
            {copied ? "Copied" : "Copy message"}
          </Button>
          {badNumber ? (
            <Button type="button" disabled>
              Open WhatsApp
            </Button>
          ) : (
            <a className="btn btn-primary" href={whatsappLink(text, number)} target="_blank" rel="noopener noreferrer" onClick={() => setTimeout(onClose, 0)}>
              Open WhatsApp
            </a>
          )}
        </>
      }
    >
      <div className="field">
        <label htmlFor="reminder-text">Message</label>
        <textarea id="reminder-text" className="reminder-text" rows={8} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} aria-describedby="reminder-hint" />
        <p id="reminder-hint" className="hint">
          You can change the words before sending.
        </p>
      </div>
      <Field maxLength={TEXT_MAX.phone}
        label="WhatsApp number (optional)"
        inputMode="tel"
        className="num"
        placeholder="10-digit mobile number"
        value={phone}
        onChange={(e) => setPhone(e.target.value)}
        hint="Not saved. Leave it empty to choose the contact in WhatsApp."
        error={badNumber ? "Enter a 10-digit Indian mobile number, or leave it empty." : undefined}
      />
    </Dialog>
  );
}
