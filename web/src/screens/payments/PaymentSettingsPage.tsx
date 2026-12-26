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
import { usePaymentSettings, useSavePaymentSettings } from "./usePayments";

const fieldError = (e: ApiError | null, field: string) => (e && e.field === field ? e.message : undefined);

/** Settings / Payments (mocks v1 E, #599 U-1): the UPI ID and name printed as a QR on invoices issued from now on. */
export function PaymentSettingsPage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const allowed = Boolean(business && canEditSettings(business.role));
  const settings = usePaymentSettings(businessId, allowed);
  const [upiId, setUpiId] = useState("");
  const [upiName, setUpiName] = useState("");
  const [saved, setSaved] = useState(false);
  const [asking, setAsking] = useState(false);
  const once = useSingleFlight();
  const s = settings.data;
  useEffect(() => {
    if (s?.enabled) {
      setUpiId(s.upi_id ?? "");
      setUpiName(s.upi_name ?? business?.display_name ?? "");
    }
  }, [s, business?.display_name]);
  const save = useSavePaymentSettings(businessId, () => setSaved(true));
  if (businesses.isPending || (allowed && settings.isPending)) return <main className="page" aria-busy="true"><Loading /></main>;
  if (!allowed || !s?.enabled) return <NotFound />;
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
    <>
      <TopBar title={business!.display_name} gstin={business!.gstin} />
      <main className="page">
        <SettingsEyebrow businessId={businessId} here="Payments" />
        <h1>Payments</h1>
        <section className="panel" aria-labelledby="upi-h">
          <div className="panel-h">
            <h2 id="upi-h">UPI QR code on your invoices</h2>
          </div>
          <div className="pad">
            <Field label="Your UPI ID" className="num" autoComplete="off" maxLength={256} value={upiId} onChange={(e) => setUpiId(e.target.value)} hint="Like name@bank. Leave empty for no QR code." error={fieldError(save.error, "upi_id")} />
            <Field label="Name the buyer sees when paying" maxLength={100} value={upiName} onChange={(e) => setUpiName(e.target.value)} error={fieldError(save.error, "upi_name")} />
            <Banner tone="info">Invoices you issue from now on print a QR code for their total. Invoices already issued don't change.</Banner>
            {save.error && !save.error.field && <Banner tone="error">{save.error.fix ? `${save.error.message}. ${save.error.fix}.` : errorText(save.error)}</Banner>}
            {saved && !save.isPending && <p className="hint" role="status">Saved.</p>}
            <div className="row">
              <Button type="button" busy={save.isPending} onClick={press}>
                Save
              </Button>
            </div>
          </div>
        </section>
        {asking && (
          <ConfirmChange text={upiQrText(turnsOn, upiId.trim(), upiName.trim())} busy={save.isPending} onConfirm={go} onBack={() => setAsking(false)} />
        )}
      </main>
    </>
  );
}
