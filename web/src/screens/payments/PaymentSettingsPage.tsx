import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";

import { errorText, type ApiError } from "../../api/errors";
import { canEditSettings } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { ConfirmChange } from "../../kit/ConfirmChange";
import { Field } from "../../kit/Field";
import { Loading } from "../../kit/Loading";
import { NotFound } from "../../kit/NotFound";
import { useSingleFlight } from "../../kit/singleFlight";
import { TopBar } from "../../kit/TopBar";
import { SettingsEyebrow } from "../settings/SettingsEyebrow";
import { upiQrText } from "../settings/changeTexts";
import { BankDetailsPanel } from "./BankDetailsPanel";
import { usePaymentSettings, useSavePaymentSettings, type PaymentSettings } from "./usePayments";

const fieldError = (e: ApiError | null, field: string) => (e && e.field === field ? e.message : undefined);

/** Settings / Payments (#599 U-1, #990): the UPI QR and the bank details printed on invoices issued from now on. */
export function PaymentSettingsPage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const allowed = Boolean(business && canEditSettings(business.role));
  const settings = usePaymentSettings(businessId, allowed);
  if (businesses.isPending || (allowed && settings.isPending)) return <main className="page" aria-busy="true"><Loading /></main>;
  if (!allowed || !settings.data?.enabled) return <NotFound />;
  return (
    <>
      <TopBar title={business!.display_name} gstin={business!.gstin} />
      <main className="page">
        <SettingsEyebrow businessId={businessId} here="Payments" />
        <h1>Payments</h1>
        <p className="lead">Buyers see what you fill in here on your invoices: the UPI QR code, your bank details, or both. Invoices already issued don't change.</p>
        <UpiPanel businessId={businessId} settings={settings.data} businessName={business!.display_name ?? ""} />
        <BankDetailsPanel businessId={businessId} saved={settings.data.bank_accounts?.[0]} />
      </main>
    </>
  );
}

function UpiPanel({ businessId, settings: s, businessName }: { businessId: string; settings: PaymentSettings; businessName: string }) {
  const [upiId, setUpiId] = useState("");
  const [upiName, setUpiName] = useState("");
  const [saved, setSaved] = useState(false);
  const [asking, setAsking] = useState(false);
  const once = useSingleFlight();
  // Each saved value, not the whole answer: saving the bank details must not undo what is being typed here.
  useEffect(() => {
    setUpiId(s.upi_id ?? "");
    setUpiName(s.upi_name ?? businessName);
  }, [s.upi_id, s.upi_name, s.version, businessName]);
  const save = useSavePaymentSettings(businessId, () => setSaved(true));
  const go = () =>
    once((done) => {
      setSaved(false);
      save
        .mutateAsync({ upi_id: upiId.trim(), upi_name: upiId.trim() ? upiName.trim() : "", version: s.version ?? 0 })
        .catch(() => undefined)
        .finally(() => {
          setAsking(false);
          done();
        });
    });
  // A saved UPI ID is what puts the QR code on invoices, so filling it in or emptying it is the on/off change that asks first.
  const turnsOn = Boolean(upiId.trim());
  const press = () => (turnsOn === Boolean(s.upi_id) ? go() : setAsking(true));
  return (
    <section className="panel" aria-labelledby="upi-h">
      <div className="panel-h">
        <h2 id="upi-h">UPI QR code</h2>
      </div>
      <div className="pad">
        <div className="grid2">
          <Field label="Your UPI ID" className="num" autoComplete="off" maxLength={256} value={upiId} onChange={(e) => setUpiId(e.target.value)} hint="Like name@bank. Leave empty for no QR code." error={fieldError(save.error, "upi_id")} />
          <Field label="Name the buyer sees when paying" maxLength={100} value={upiName} onChange={(e) => setUpiName(e.target.value)} error={fieldError(save.error, "upi_name")} />
        </div>
        {save.error && !save.error.field && <Banner tone="error">{save.error.fix ? `${save.error.message}. ${save.error.fix}.` : errorText(save.error)}</Banner>}
        {saved && !save.isPending && <p className="hint" role="status">Saved.</p>}
        <div className="row">
          <Button type="button" busy={save.isPending} onClick={press}>
            Save UPI details
          </Button>
        </div>
      </div>
      {asking && (
        <ConfirmChange text={upiQrText(turnsOn, upiId.trim(), upiName.trim())} busy={save.isPending} onConfirm={go} onBack={() => setAsking(false)} />
      )}
    </section>
  );
}
