import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { api, call } from "../../api/client";
import { useStateCodes } from "../../api/useStateCodes";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { fyIst, previousFy, quarterStartIst } from "../../format/dates";
import { checkGstin, gstinMessage } from "../../format/gstin";
import { BusinessTypeField, type BusinessType } from "../../kit/BusinessTypeField";
import { Banner } from "../../kit/Banner";
import { StepRail } from "../../kit/AuthPage";
import { StepProgress } from "../../kit/StepProgress";
import { Button } from "../../kit/Button";
import { CheckboxGroup } from "../../kit/CheckboxGroup";
import { Field } from "../../kit/Field";
import { RadioGroup } from "../../kit/RadioGroup";
import { TaxpayerTypeField, type TaxpayerType } from "../../kit/TaxpayerTypeField";
import { SelectField } from "../../kit/SelectField";
import { TopBar } from "../../kit/TopBar";
import { warningText } from "./warnings";
import { startFrom } from "../../auth/startIntent";
import { TEXT_MAX } from "../../kit/limits";

type NewBusiness = components["schemas"]["NewBusinessProfile"];
type Created = components["schemas"]["NewBusinessOut"];
type Lookup = components["schemas"]["GstinLookupOut"];
type Filled = Partial<Record<"legal_name" | "trade_name" | "line1" | "line2" | "city" | "pin", string>>;
type Band = NewBusiness["turnover_band"];
type Einvoice = NewBusiness["einvoice_history"];
type Frequency = components["schemas"]["FrequencyIn"]["frequency"];
type Errors = Record<string, string | undefined>;
export type Channels = components["schemas"]["ChannelsIn"];

export const PLATFORM_OPTIONS: { value: keyof Channels; label: string; sub?: string }[] = [
  { value: "amazon", label: "Amazon" },
  { value: "flipkart", label: "Flipkart" },
  { value: "meesho", label: "Meesho" },
  { value: "own_invoices", label: "Invoices made elsewhere", sub: "PDF or Excel" },
];
export const NO_PLATFORMS: Channels = { amazon: false, flipkart: false, meesho: false, own_invoices: false };
/** What the business came for (#816). It is never stored: it only sets the invoicing switch and whether places are asked. */
type Need = "gst" | "invoices" | "both";
const NEED_OPTIONS: { value: Need; label: string; sub: string }[] = [
  { value: "gst", label: "Only GST returns", sub: "I make my invoices somewhere else, or sell only on marketplaces" },
  { value: "invoices", label: "Only invoices", sub: "Includes the GST file for those invoices" },
  { value: "both", label: "Both", sub: "Invoices here, plus sales from other places" },
];
const TITLES = { 3: "Your business and GST", 4: "How you will use Kartaa", 5: "Turnover and e-invoicing" };
/** The fields that belong to step 3; a refusal naming one sends the user back there. The rest is on two more steps, so that
 * each fits one laptop screen: what you need and how you file (4), turnover and e-invoicing (5). */
const STEP3_FIELDS = /^(registration|legal_name|trade_name|business_types?|address)(\.|$)/;

export const BAND_OPTIONS: { value: Band; label: string }[] = [
  { value: "up_to_threshold", label: "Up to the limit for quarterly filing (QRMP)" },
  { value: "above_threshold", label: "Above that limit" },
];

// The server's words are terse ("enter the enrolment number"); these are the screen's.
const BY_CODE: Record<string, string> = {
  state_code_unknown: "Choose a state from the list.",
  state_code_mismatch: "The state comes from the first two digits of your GSTIN.",
  registration_mixed: "Enter either a GSTIN or an enrolment number, not both.",
  enrolment_number_required: "Enter the enrolment number.",
  state_code_required: "Choose the state you're enrolled in.",
};
const INVALID: Record<string, string> = { "address.pin": "Enter a 6-digit PIN code." };

/**
 * Where a POST /b refusal shows: under the field the server names, in the screen's words.
 * `registration` alone (no GSTIN or enrolment sent) belongs to the GSTIN field.
 */
export function fieldError(error: ApiError, gstin: string): { field: string; text: string } | null {
  if (!error.field) return null;
  const field = error.field === "registration" ? "registration.gstin" : error.field;
  const text = error.code.startsWith("gstin_")
    ? gstinMessage(error.code, gstin)
    : (BY_CODE[error.code] ?? (error.code === "invalid" ? (INVALID[field] ?? "Check this entry.") : errorText(error)));
  return { field, text };
}

/**
 * What the GSTIN lookup said, under the GSTIN field. Words only: nothing here stops the form, and "found" is never
 * "verified" (we check the format and check digit; the lookup is a convenience). A lookup that is switched off says nothing.
 */
function LookupNote({ lookup, gstin }: { lookup: { isPending: boolean; isError: boolean; data?: Lookup; error: ApiError | null; variables?: string }; gstin: string }) {
  if (!gstin || lookup.variables !== gstin) return null;
  if (lookup.isPending) return <p className="hint" aria-busy="true">Looking up this GSTIN…</p>;
  if (lookup.isError) {
    const code = lookup.error?.code;
    if (code === "lookup_off") return null;
    return (
      <Banner tone="info">
        {code === "rate_limited"
          ? "You've looked up a lot of GSTINs just now, so we paused the lookup. Type your details below."
          : "We couldn't fetch your details right now. Type them below and carry on."}
      </Banner>
    );
  }
  if (!lookup.data) return null;
  if (!lookup.data.found) {
    return <Banner tone="info">We found no details for this GSTIN. Check the number, or type your details below.</Banner>;
  }
  return (
    <Banner tone="info">
      We filled in the details we found for this GSTIN{lookup.data.source === "demo" ? " (made-up demo details)" : ""}.
      Check them against your GST certificate and change anything that is wrong.
      {lookup.data.status && lookup.data.status.toLowerCase() !== "active"
        ? ` The lookup shows this registration as "${lookup.data.status}". Check its status on the GST portal (Search Taxpayer) before you issue invoices or file.`
        : ""}
    </Banner>
  );
}

/**
 * /onboarding/business (steps 3 to 5 of sign-up). The GSTIN check here is a hint only, from the same
 * cases the server tests; POST /b decides. One Idempotency-Key per form for the business
 * and one for the frequency, so a retry or a double tap creates one of each (LLD-0 §3.8).
 */
export function BusinessPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const states = useStateCodes();
  const keys = useRef({ business: crypto.randomUUID(), frequency: crypto.randomUUID() });

  const [kind, setKind] = useState<"gstin" | "enrolment">("gstin");
  const [gstin, setGstin] = useState("");
  const [gstinBlurred, setGstinBlurred] = useState(false);
  const [enrolment, setEnrolment] = useState("");
  const [enrolState, setEnrolState] = useState("");
  const [legalName, setLegalName] = useState("");
  const [tradeName, setTradeName] = useState("");
  const [band, setBand] = useState<Band | "">("");
  const [lastBand, setLastBand] = useState<Band | "not_sure" | "">("");
  const [einvoice, setEinvoice] = useState<Einvoice | "">("");
  const [taxpayerType, setTaxpayerType] = useState<TaxpayerType | "">(""); // #869
  const [businessType, setBusinessType] = useState<BusinessType[]>([]);
  const [frequency, setFrequency] = useState<Frequency | "">("");
  const [line1, setLine1] = useState("");
  const [line2, setLine2] = useState("");
  const [city, setCity] = useState("");
  const [pin, setPin] = useState("");
  const [addressState, setAddressState] = useState("");
  const [missing, setMissing] = useState<Errors>({});
  const [tries, setTries] = useState(0);
  const [step, setStep] = useState<3 | 4 | 5>(3);
  const [platforms, setPlatforms] = useState<Channels>(NO_PLATFORMS);
  const start = startFrom(location.search);
  const [need, setNeed] = useState<Need | "">(start && start !== "marketplace" ? start : "");
  const asksPlaces = need !== "invoices"; // someone who only makes invoices here has no other place to tick

  // GSTIN lookup (#249): a well-formed GSTIN is looked up once, and what comes back fills only fields that are empty or
  // still hold what an earlier lookup put there. It never blocks anything: any failure leaves the form as it was.
  const asked = useRef("");
  const autoFilled = useRef<Filled>({});
  const lookup = useMutation<Lookup, ApiError, string>({
    mutationFn: (g) => call(() => api.POST("/api/v1/gstin-lookup", { body: { gstin: g } })),
    onSuccess: (out, g) => {
      if (g !== asked.current || !out.found) return; // the person has moved on to another GSTIN
      const next: Filled = {
        legal_name: out.legal_name ?? undefined,
        trade_name: out.trade_name ?? undefined,
        line1: out.address?.line1 ?? undefined,
        line2: out.address?.line2 ?? undefined,
        city: out.address?.city ?? undefined,
        pin: out.address?.pin ?? undefined,
      };
      const before = autoFilled.current;
      const put = (key: keyof Filled, set: (f: (cur: string) => string) => void) => {
        const value = next[key];
        if (value) set((cur) => (cur.trim() === "" || cur === before[key] ? value : cur));
      };
      put("legal_name", setLegalName);
      put("trade_name", setTradeName);
      put("line1", setLine1);
      put("line2", setLine2);
      put("city", setCity);
      put("pin", setPin);
      autoFilled.current = next;
    },
  });

  const check = checkGstin(gstin);
  const stateName = (code: string | null) => states.data?.find((s) => s.code === code)?.name;
  const gstinStateUnknown = check.ok && states.isSuccess && !stateName(check.stateCode);
  const regState = kind === "gstin" ? (check.ok && !gstinStateUnknown ? check.stateCode : null) : enrolState || null;
  const addressStateShown = addressState || regState || "";
  const startsOn = quarterStartIst();
  const lastFy = previousFy(fyIst());

  useEffect(() => {
    if (kind !== "gstin" || !check.ok || gstinStateUnknown || check.normalised === asked.current) return;
    asked.current = check.normalised;
    lookup.mutate(check.normalised);
  }, [kind, check.ok, check.normalised, gstinStateUnknown]);

  // #624: a seller who came for the free marketplace summary goes straight to the upload. Setup warnings need Home.
  const finish = (id: string, warnings: string[]) =>
    start === "marketplace" && asksPlaces && warnings.length === 0
      ? navigate(`/b/${id}/uploads`, { replace: true })
      : navigate(`/b/${id}/home`, { replace: true, state: { warnings } });

  const choose = useMutation<components["schemas"]["FrequencyOut"], ApiError, { id: string; frequency: Frequency; warnings: string[] }>({
    mutationFn: ({ id, frequency }) =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/filing-profile/frequency", {
          params: { path: { business_id: id }, header: { "Idempotency-Key": keys.current.frequency } },
          body: { frequency, effective_from: startsOn },
        }),
      ),
    onSuccess: (out, { id, warnings }) => finish(id, [...warnings, ...out.warnings]),
  });

  const create = useMutation<Created, ApiError, { body: NewBusiness; frequency: Frequency | null }>({
    mutationFn: ({ body }) =>
      call(() => api.POST("/api/v1/b", { body, params: { header: { "Idempotency-Key": keys.current.business } } })),
    onSuccess: async (out, { frequency }) => {
      await queryClient.invalidateQueries({ queryKey: ["me", "businesses"] });
      let warnings = out.warnings;
      // Last year's band is optional and has its own route; the business exists already, so a
      // failure here only asks the user to add it in Settings rather than stopping sign-up.
      if (lastBand && lastBand !== "not_sure") {
        try {
          await call(() =>
            api.PUT("/api/v1/b/{business_id}/turnover-bands/{fy}", {
              params: { path: { business_id: out.business_id, fy: lastFy } },
              body: { band: lastBand, declared_turnover: null },
            }),
          );
        } catch (e) {
          // A replayed create (same Idempotency-Key, after the frequency step failed) finds the
          // band already there. The server answers a PUT with no If-Match on an existing band
          // with 422 if_match_required (409 stale_record if it was set meanwhile): either way
          // it was saved, not lost.
          const code = (e as ApiError).code;
          if (code !== "if_match_required" && code !== "stale_record") warnings = [...warnings, "previous_band_not_saved"];
        }
      }
      // Platforms are saved after the create, like last year's band: a failure only asks the user to
      // set them in Settings. The same answer twice is harmless, so a replay needs no special case.
      try {
        await call(() => api.PUT("/api/v1/b/{business_id}/channels", { params: { path: { business_id: out.business_id } }, body: asksPlaces ? platforms : NO_PLATFORMS }));
      } catch {
        warnings = [...warnings, "platforms_not_saved"];
      }
      if (frequency) choose.mutate({ id: out.business_id, frequency, warnings });
      else finish(out.business_id, warnings);
    },
  });

  // After a refused submit, take the keyboard and screen reader to the first problem.
  useEffect(() => {
    if (tries) document.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  }, [tries, create.error, step]);

  const blank = (v: string) => v.trim() || null;
  const step3Errors = (): Errors => {
    const found: Errors =
      kind === "gstin"
        ? {
            "registration.gstin": !gstin.trim()
              ? "Enter your GSTIN."
              : !check.ok
                ? gstinMessage(check.errors[0], gstin)
                : gstinStateUnknown
                  ? gstinMessage("gstin_state")
                  : undefined,
          }
        : {
            "registration.enrolment_number": enrolment.trim() ? undefined : "Enter the enrolment number.",
            "registration.state_code": enrolState ? undefined : "Choose the state you're enrolled in.",
          };
    found["address.pin"] = !pin.trim() || /^[0-9]{6}$/.test(pin.trim()) ? undefined : INVALID["address.pin"];
    return found;
  };
  const step4Errors = (): Errors => ({
    need: need ? undefined : "Choose one.",
    platforms: !asksPlaces || Object.values(platforms).some(Boolean) ? undefined : "Pick at least one to continue.",
    frequency: kind === "gstin" && !frequency ? "Choose how often you file GST." : undefined,
  });
  const step5Errors = (): Errors => ({
    turnover_band: band ? undefined : "Choose one.",
    einvoice_history: einvoice ? undefined : "Choose one.",
    taxpayer_type: taxpayerType ? undefined : "Choose your GST registration type.",
  });

  // Steps 3 and 4 only check what they ask; nothing is sent until the last step.
  const next = (e: FormEvent) => {
    e.preventDefault();
    const found = step === 3 ? step3Errors() : step4Errors();
    setMissing(found);
    setTries((n) => n + 1);
    if (!Object.values(found).some(Boolean)) setStep(step === 3 ? 4 : 5);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (create.isPending || create.isSuccess) return;
    const found = step5Errors();
    setMissing(found);
    setTries((n) => n + 1);
    if (Object.values(found).some(Boolean) || !band || !einvoice || !taxpayerType) return;
    create.mutate({
      body: {
        registration:
          kind === "gstin"
            ? { kind, gstin: check.normalised }
            : { kind, enrolment_number: enrolment.trim(), state_code: enrolState },
        legal_name: blank(legalName),
        trade_name: blank(tradeName),
        turnover_band: band,
        einvoice_history: einvoice,
        taxpayer_type: taxpayerType,
        invoicing_enabled: need !== "gst",
        ...(businessType.length ? { business_types: businessType } : {}),
        address: {
          line1: blank(line1),
          line2: blank(line2),
          city: blank(city),
          pin: blank(pin),
          state_code: addressStateShown || null,
        },
      },
      frequency: kind === "gstin" && frequency ? frequency : null,
    });
  };

  const server = create.error ? fieldError(create.error, gstin) : null;
  useEffect(() => {
    if (create.error && STEP3_FIELDS.test(fieldError(create.error, gstin)?.field ?? "")) setStep(3);
  }, [create.error]);
  const err = (field: string) => missing[field] ?? (server?.field === field ? server.text : undefined);
  const shown = new Set([
    ...(kind === "gstin" ? ["registration.gstin", "frequency"] : ["registration.enrolment_number", "registration.state_code"]),
    "platforms",
    ...["legal_name", "trade_name", "business_types", "turnover_band", "einvoice_history", "taxpayer_type"],
    ...["address.line1", "address.line2", "address.city", "address.pin", "address.state_code"],
  ]);
  const bannerError = create.error && !(server && shown.has(server.field)) ? create.error : null;

  const stateOptions = (states.data ?? []).map((s) => ({ value: s.code, label: `${s.name} (${s.code})` }));
  const gstinLive = gstinBlurred || check.normalised.length >= 15 ? check : null;
  const gstinHint = [
    check.ok && !gstinStateUnknown
      ? `Format and check digit look right. State code ${check.stateCode}${stateName(check.stateCode) ? ` (${stateName(check.stateCode)})` : ""}.`
      : null,
    "We check the format and check digit only, not with the GST portal.",
    ...(check.ok ? check.warnings.map(warningText) : []),
  ]
    .filter(Boolean)
    .join(" ");
  const gstinError =
    err("registration.gstin") ??
    (gstinLive && !gstinLive.ok ? gstinMessage(gstinLive.errors[0], gstin) : gstinStateUnknown ? gstinMessage("gstin_state") : undefined);

  if (create.isSuccess) {
    // The business exists; only the frequency is left. Retrying reuses its key.
    const id = create.data.business_id;
    return (
      <>
        <StepRail step={3} />
        <TopBar />
        <main className="page onboard">
          <p className="step">Step 3 of 5</p>
          <h1>Your business and GST</h1>
          {choose.isError ? (
            <>
              <Banner tone="error">
                Your business is saved, but we couldn't save how often you file. {errorText(choose.error)}
              </Banner>
              <div className="actions">
                <Button type="button" onClick={() => choose.variables && choose.mutate(choose.variables)}>
                  Try again
                </Button>
                <Button type="button" variant="link" onClick={() => finish(id, create.data.warnings)}>
                  Skip for now
                </Button>
              </div>
            </>
          ) : (
            <p aria-busy="true">Saving how often you file…</p>
          )}
        </main>
      </>
    );
  }

  return (
    <>
      <StepRail step={step} />
      <TopBar />
      <main className="page page-auth-wide onboard">
        <StepProgress step={step} title={TITLES[step]} />
        <form onSubmit={step === 5 ? submit : next} noValidate>
          {bannerError &&
            (bannerError.code === "idempotency_mismatch" ? (
              <Banner tone="error">
                This business may already have been saved. <Link to="/businesses">Check your businesses</Link> before
                you try again.
              </Banner>
            ) : (
              <Banner tone="error">{errorText(bannerError)}</Banner>
            ))}
          {states.isError && <Banner tone="error">We couldn't load the list of states. {errorText(states.error)}</Banner>}

          {step === 3 && (
            <>
          <section className="ob-part" aria-labelledby="ob-reg">
          <h2 id="ob-reg">Registration</h2>
          {kind === "gstin" ? (
            <>
              <Field
                label="GSTIN"
                autoComplete="off"
                autoCapitalize="characters"
                spellCheck={false}
                maxLength={20}
                value={gstin}
                onChange={(e) => setGstin(e.target.value)}
                onBlur={() => setGstinBlurred(true)}
                hint={gstinHint}
                error={gstinError}
              />
              <LookupNote lookup={lookup} gstin={check.ok && !gstinStateUnknown ? check.normalised : ""} />
              <Button type="button" variant="link" onClick={() => setKind("enrolment")}>
                Use enrolment number
              </Button>
            </>
          ) : (
            <>
              <Field maxLength={TEXT_MAX.gstinTyped}
                label="Enrolment number"
                autoComplete="off"
                spellCheck={false}
                value={enrolment}
                onChange={(e) => setEnrolment(e.target.value)}
                hint="If you don't have a GSTIN yet. You add the GSTIN later, before filing."
                error={err("registration.enrolment_number")}
              />
              <SelectField
                label="State you're enrolled in"
                options={stateOptions}
                value={enrolState}
                onChange={(e) => setEnrolState(e.target.value)}
                error={err("registration.state_code")}
              />
              <Button type="button" variant="link" onClick={() => setKind("gstin")}>
                Use GSTIN
              </Button>
            </>
          )}

          <BusinessTypeField value={businessType} onChange={setBusinessType} error={err("business_types")} />
          <div className="grid2">
            <Field maxLength={TEXT_MAX.name}
              label="Legal name (as on GST certificate)"
              autoComplete="organization"
              value={legalName}
              onChange={(e) => setLegalName(e.target.value)}
              error={err("legal_name")}
            />
            <Field maxLength={TEXT_MAX.name}
              label="Trade name (optional)"
              value={tradeName}
              onChange={(e) => setTradeName(e.target.value)}
              error={err("trade_name")}
            />
          </div>
          </section>

          <section className="ob-part" aria-labelledby="ob-address">
          <h2 id="ob-address">Principal place of business</h2>
          <div className="grid2">
          <Field maxLength={TEXT_MAX.addressLine}
            label="Address line 1"
            autoComplete="address-line1"
            value={line1}
            onChange={(e) => setLine1(e.target.value)}
            error={err("address.line1")}
          />
          <Field maxLength={TEXT_MAX.addressLine}
            label="Address line 2 (optional)"
            autoComplete="address-line2"
            value={line2}
            onChange={(e) => setLine2(e.target.value)}
            error={err("address.line2")}
          />
          </div>
          <div className="grid3">
            <Field maxLength={TEXT_MAX.city}
              label="City or town"
              autoComplete="address-level2"
              value={city}
              onChange={(e) => setCity(e.target.value)}
              error={err("address.city")}
            />
            <Field
              label="PIN code"
              autoComplete="postal-code"
              inputMode="numeric"
              maxLength={6}
              value={pin}
              onChange={(e) => setPin(e.target.value)}
              error={err("address.pin")}
            />
          <SelectField
            label="State"
            options={stateOptions}
            value={addressStateShown}
            onChange={(e) => setAddressState(e.target.value)}
            hint={regState && addressStateShown && addressStateShown !== regState ? warningText("address_state_mismatch") : undefined}
            error={err("address.state_code")}
          />
          </div>
          </section>
              <Button type="submit">Continue</Button>
            </>
          )}
          {step === 4 && (
            <>
          <div className="need">
            <RadioGroup<Need>
              legend="What do you need?"
              name="need"
              options={NEED_OPTIONS}
              value={need}
              onChange={setNeed}
              error={err("need")}
            />
          </div>
          {asksPlaces && (
            <CheckboxGroup<keyof Channels>
              legend={need === "both" ? "Where do your other sales come from?" : "Where do your sales come from?"}
              options={PLATFORM_OPTIONS}
              value={platforms}
              onChange={setPlatforms}
              hint="Tick every one that applies. You can change this later."
              error={err("platforms")}
            />
          )}
          {kind === "gstin" && (
            <RadioGroup<Frequency>
              legend="How often do you file GST?"
              name="frequency"
              options={[
                { value: "monthly", label: "Monthly", sub: "GSTR-1 and GSTR-3B every month" },
                { value: "quarterly", label: "Quarterly (QRMP)", sub: "GSTR-1 and GSTR-3B every quarter" },
              ]}
              value={frequency}
              onChange={setFrequency}
              hint="This sets the deadlines we show. It doesn't change anything on the GST portal."
              error={err("frequency")}
            />
          )}

          <div className="actions">
            <Button type="button" variant="link" onClick={() => setStep(3)}>
              Back
            </Button>
            <Button type="submit">Continue</Button>
          </div>
            </>
          )}
          {step === 5 && (
            <>
          <section className="ob-part">
          <RadioGroup<Band>
            legend="Turnover this financial year (declared)"
            name="turnover_band"
            options={BAND_OPTIONS}
            value={band}
            onChange={setBand}
            hint="All GSTINs on your PAN, before GST (CGST Act s.2(6)). Rule 61A and Notification 84/2020-CT set the limit."
            error={err("turnover_band")}
          />
          <RadioGroup<Band | "not_sure">
            legend={`What was your turnover last financial year (FY ${lastFy})? (optional)`}
            name="previous_turnover_band"
            options={[...BAND_OPTIONS, { value: "not_sure", label: "Not sure" }]}
            value={lastBand}
            onChange={setLastBand}
            hint="This decides whether 4-digit HSN codes are enough on your invoices. You can change it later in Business setup."
          />
          <TaxpayerTypeField value={taxpayerType} onChange={setTaxpayerType} error={err("taxpayer_type")} required />
          <RadioGroup<Einvoice>
            legend="Has your business's total turnover (all GSTINs on your PAN) been above the e-invoicing limit in any financial year since 2017-18?"
            name="einvoice_history"
            options={[
              { value: "yes", label: "Yes" },
              { value: "no", label: "No" },
              { value: "not_sure", label: "Not sure" },
            ]}
            value={einvoice}
            onChange={setEinvoice}
            error={err("einvoice_history")}
          />

          </section>
          <div className="actions">
            <Button type="button" variant="link" onClick={() => setStep(4)}>
              Back
            </Button>
            <Button type="submit" busy={create.isPending || choose.isPending}>
              Finish and go to Home
            </Button>
          </div>
            </>
          )}
        </form>
      </main>
    </>
  );
}
