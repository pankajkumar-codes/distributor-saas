import { useEffect, useState } from "react";

import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { TEXT_MAX } from "../../kit/limits";
import { Banner } from "../../kit/Banner";
import { Dialog } from "../payments/Dialog";
import { whatsappLink, whatsappNumber } from "../payments/reminder";
import { canSharePdf, emailAddress, mailLink, shareSubject, shareText, type ShareDoc } from "./share";

/**
 * Send to customer (#614, #793). Kartaa sends nothing and saves nothing.
 * - On a phone whose browser can share files, Share PDF opens the phone's own share menu with the PDF and the message. The
 *   PDF is read as soon as the pop-up opens, because a browser only allows the menu straight after a press.
 * - Everywhere else a button downloads the PDF, then the pop-up says to attach it before it offers the link that opens
 *   WhatsApp or the seller's mail app with the message typed in: those links can't carry a file.
 * The number and the address are optional and never stored, like the payment reminder (D-137).
 */
export function ShareDialog({ doc, upiId, onDownload, getFile, onClose }: {
  doc: ShareDoc;
  upiId?: string | null;
  /** Downloads the PDF to this device; false when it could not be made. */
  onDownload: () => Promise<boolean>;
  /** The PDF as a file, for the share menu. */
  getFile: () => Promise<File>;
  onClose: () => void;
}) {
  const [text, setText] = useState(() => shareText(doc, upiId));
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [menu, setMenu] = useState(canSharePdf); // the share menu, or the download and attach steps
  const [menuFailed, setMenuFailed] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [via, setVia] = useState<"whatsapp" | "email" | null>(null); // set once the seller has chosen: the attach note shows
  const [pdf, setPdf] = useState<"getting" | "downloaded" | "failed">("getting");
  const number = phone.trim() ? whatsappNumber(phone) : null;
  const address = email.trim() ? emailAddress(email) : null;
  const badNumber = phone.trim() !== "" && number === null;
  const badEmail = email.trim() !== "" && address === null;

  const leaveMenu = (failed: boolean) => {
    setMenuFailed(failed);
    setMenu(false);
  };
  useEffect(() => {
    if (!menu) return;
    let open = true;
    getFile().then(
      (f) => open && setFile(f),
      () => open && leaveMenu(true),
    );
    return () => {
      open = false;
    };
  }, []); // once, when the pop-up opens

  const share = () => {
    if (!file) return;
    navigator.share({ files: [file], text, title: shareSubject(doc) }).then(onClose, (e: unknown) => {
      if ((e as Error)?.name !== "AbortError") leaveMenu(true); // AbortError: the seller closed the menu, so stay here
    });
  };
  const download = (to: "whatsapp" | "email") => {
    setVia(to);
    setPdf("getting");
    onDownload().then((ok) => setPdf(ok ? "downloaded" : "failed"));
  };

  if (via) {
    const app = via === "whatsapp" ? "WhatsApp" : "your email";
    const label = via === "whatsapp" ? "Open WhatsApp" : "Open email";
    return (
      <Dialog
        key="attach" // a new pop-up, so the keyboard lands inside it
        title="Attach the PDF"
        onClose={onClose}
        footer={
          <>
            <Button type="button" variant="secondary" onClick={() => setVia(null)}>
              Back
            </Button>
            {pdf === "failed" ? (
              <Button type="button" variant="primary" onClick={() => download(via)}>
                Try again
              </Button>
            ) : pdf === "getting" ? (
              <Button type="button" variant="primary" disabled>
                {label}
              </Button>
            ) : (
              <a
                className="btn btn-primary"
                href={via === "whatsapp" ? whatsappLink(text, number) : mailLink(shareSubject(doc), text, address)}
                {...(via === "whatsapp" ? { target: "_blank", rel: "noopener noreferrer" } : {})}
                onClick={() => setTimeout(onClose, 0)}
              >
                {label}
              </a>
            )}
          </>
        }
      >
        {pdf === "getting" && (
          <p className="hint" role="status">
            Getting your PDF ready. This can take a few seconds.
          </p>
        )}
        {pdf === "failed" && <Banner tone="error">We couldn't get the PDF. Nothing was sent. Try again.</Banner>}
        {pdf === "downloaded" && (
          <Banner tone="warn">
            <strong>Your PDF is downloaded. Attach it in {via === "whatsapp" ? "the chat" : "the email"}.</strong> Kartaa can't attach it for you.
          </Banner>
        )}
        <ol className="steps">
          <li>Open {app}. Your message is already typed in.</li>
          <li>{via === "whatsapp" ? "Attach the PDF: press + or the paperclip, choose Document, and pick the newest file in your Downloads." : "Attach the PDF: press the paperclip and pick the newest file in your Downloads."}</li>
          <li>Check that the PDF is there, then press Send.</li>
        </ol>
      </Dialog>
    );
  }

  const message = (
    <div className="field">
      <label htmlFor="share-text">Message</label>
      <textarea id="share-text" className="reminder-text" rows={6} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} aria-describedby="share-hint" />
      <p id="share-hint" className="hint">
        You can change the words before sending.
      </p>
    </div>
  );

  if (menu) {
    return (
      <Dialog
        title="Send to customer"
        sub="Your phone's share menu opens with the PDF attached. Choose WhatsApp or your email, pick the customer, then press Send. Kartaa doesn't send anything."
        onClose={onClose}
        footer={
          <>
            <Button type="button" variant="secondary" onClick={() => leaveMenu(false)}>
              Type a number or email
            </Button>
            <Button type="button" variant="primary" busy={!file} onClick={share}>
              Share PDF
            </Button>
          </>
        }
      >
        {message}
      </Dialog>
    );
  }

  return (
    <Dialog
      title="Send to customer"
      sub="Kartaa doesn't send anything. The PDF downloads to this device first, then WhatsApp or your email opens with this message for you to attach it."
      onClose={onClose}
      footer={
        <>
          <Button type="button" variant="secondary" disabled={badEmail} onClick={() => download("email")}>
            Send by email
          </Button>
          <Button type="button" variant="primary" disabled={badNumber} onClick={() => download("whatsapp")}>
            Send on WhatsApp
          </Button>
        </>
      }
    >
      {menuFailed && <Banner tone="warn">The share menu didn't work this time. Send it from here instead.</Banner>}
      {message}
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
