import { useState } from "react";

import { Field } from "../../kit/Field";
import { Dialog } from "../payments/Dialog";
import { whatsappLink, whatsappNumber } from "../payments/reminder";
import { emailAddress, mailLink, shareSubject, shareText, type ShareDoc } from "./share";
import { TEXT_MAX } from "../../kit/limits";

/**
 * Send to customer (#614). Kartaa sends nothing and saves nothing: each button downloads the PDF to this device and opens
 * WhatsApp or the seller's own mail app with the message typed in. The seller attaches the PDF there and presses Send.
 * The number and the address are optional and never stored, like the payment reminder (D-137).
 */
export function ShareDialog({ doc, upiId, onDownload, onClose }: {
  doc: ShareDoc;
  upiId?: string | null;
  onDownload: () => void;
  onClose: () => void;
}) {
  const [text, setText] = useState(() => shareText(doc, upiId));
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const number = phone.trim() ? whatsappNumber(phone) : null;
  const address = email.trim() ? emailAddress(email) : null;
  const badNumber = phone.trim() !== "" && number === null;
  const badEmail = email.trim() !== "" && address === null;
  // The link opens in the same click (a pop-up blocker allows that); the download starts beside it and saves on its own.
  const send = () => {
    onDownload();
    setTimeout(onClose, 0);
  };
  return (
    <Dialog
      title="Send to customer"
      sub="Kartaa doesn't send anything. The PDF downloads to this device and WhatsApp or your email opens with this message. Attach the PDF there, then press Send."
      onClose={onClose}
      footer={
        <>
          {badEmail ? (
            <button type="button" className="btn btn-secondary" disabled>
              Send by email
            </button>
          ) : (
            <a className="btn btn-secondary" href={mailLink(shareSubject(doc), text, address)} onClick={send}>
              Send by email
            </a>
          )}
          {badNumber ? (
            <button type="button" className="btn btn-primary" disabled>
              Send on WhatsApp
            </button>
          ) : (
            <a className="btn btn-primary" href={whatsappLink(text, number)} target="_blank" rel="noopener noreferrer" onClick={send}>
              Send on WhatsApp
            </a>
          )}
        </>
      }
    >
      <div className="field">
        <label htmlFor="share-text">Message</label>
        <textarea id="share-text" className="reminder-text" rows={6} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} aria-describedby="share-hint" />
        <p id="share-hint" className="hint">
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
      <Field
        label="Email address (optional)"
        type="email"
        inputMode="email"
        autoComplete="off"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        hint="Not saved. Leave it empty to choose the address in your mail app."
        error={badEmail ? "Enter an email address like name@example.com, or leave it empty." : undefined}
      />
    </Dialog>
  );
}
