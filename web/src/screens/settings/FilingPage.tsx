import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { useParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { formatDate, quarterStartIst, todayIst } from "../../format/dates";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { NotFound } from "../../kit/NotFound";
import { RadioGroup } from "../../kit/RadioGroup";
import { SetupFrame, SetupTitle } from "./SetupFrame";
import { warningText } from "../onboarding/warnings";
import { Loading } from "../../kit/Loading";

type Profile = components["schemas"]["FilingProfileOut"];
type Changed = components["schemas"]["FrequencyOut"];
type Frequency = components["schemas"]["FrequencyIn"]["frequency"];

export const FREQUENCY_LABEL: Record<Frequency, string> = { quarterly: "Every quarter (QRMP)", monthly: "Every month" };
// The server refuses these roles with a 404 anyway (settings.edit, docs/PERMISSIONS.md);
// hiding the form only spares them a form they can't use.
const EDITORS = new Set(["owner", "admin"]);

/**
 * Filing settings (LLD-1 §8.2). Every date and rule is the server's: the change window comes
 * from `window`, and the quarters offered are only the one it names and the one India is in
 * now. Whether a start date is allowed, and what rule 61A says about it, the server decides
 * and explains.
 */
export function FilingPage({ embedded = false }: { embedded?: boolean } = {}) {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const queryClient = useQueryClient();
  const profile = useQuery<Profile, ApiError>({
    queryKey: ["b", businessId, "filing-profile"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/filing-profile", { params: { path: { business_id: businessId } } })),
    enabled: Boolean(business),
  });
  const [frequency, setFrequency] = useState<Frequency | "">("");
  const [startsOn, setStartsOn] = useState("");
  const key = useRef(crypto.randomUUID()); // one per choice; a retry of the same choice reuses it
  const [done, setDone] = useState<Changed | null>(null);
  const [past, setPast] = useState<{ frequency: Frequency | ""; start: string }>({ frequency: "", start: "" }); // #923
  const [pastOpen, setPastOpen] = useState(false);

  const change = useMutation<Changed, ApiError, { frequency: Frequency; effective_from: string }>({
    mutationFn: (body) =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/filing-profile/frequency", {
          params: { path: { business_id: businessId }, header: { "Idempotency-Key": key.current } },
          body,
        }),
      ),
    onSuccess: (out) => {
      setDone(out);
      key.current = crypto.randomUUID();
      setFrequency("");
      setStartsOn("");
      setPast({ frequency: "", start: "" });
      setPastOpen(false);
      queryClient.invalidateQueries({ queryKey: ["b", businessId, "filing-profile"] });
      queryClient.invalidateQueries({ queryKey: ["b", businessId, "home"] });
      // The change can replace this quarter's returns (#476): the deadlines list must be read again.
      queryClient.invalidateQueries({ queryKey: ["b", businessId, "returns"] });
    },
  });
  const choose = (next: () => void) => {
    next();
    key.current = crypto.randomUUID();
    change.reset();
    setDone(null);
  };

  if (businesses.isPending) {
    return (
      <SetupFrame embedded={embedded} busy>
        <Loading />
      </SetupFrame>
    );
  }
  if (businesses.error) {
    return (
      <SetupFrame embedded={embedded}>
        <Banner tone="error">{errorText(businesses.error)}</Banner>
      </SetupFrame>
    );
  }
  if (!business || profile.error?.status === 404) return <NotFound />;

  const data = profile.data;
  // TODO: drop the browser-clock quarter once GET /filing-profile lists the allowed starts
  // (a server follow-up; Staff 2's #84 review). Until then the server still decides and explains.
  const quarters = data ? [...new Set([data.window.for_quarter, quarterStartIst()])].sort() : [];
  const current = (data?.current?.frequency ?? "") as Frequency | "";
  // The current frequency is the starting choice; the start-quarter question only belongs to a different one.
  const shown = frequency || current;
  const changing = Boolean(frequency) && frequency !== current;
  const start = startsOn || data?.window.for_quarter || "";
  // The first record of a frequency is not a change on the portal, so "outside the change period" does not apply to it.
  const firstId = data?.history.length
    ? [...data.history].sort((a, b) => a.chosen_at.localeCompare(b.chosen_at) || a.effective_from.localeCompare(b.effective_from))[0].id
    : null;
  const err = (field: string) => (change.error?.field === field ? change.error.message || errorText(change.error) : undefined);
  const formError = change.error && !["frequency", "effective_from"].includes(change.error.field ?? "") ? change.error : null;
  const earlier = data?.earlier_starts ?? [];
  const adding = Boolean(past.frequency || past.start); // the server's refusal belongs to the form that was sent
  const submitPast = (e: FormEvent) => {
    e.preventDefault();
    if (past.frequency && past.start) change.mutate({ frequency: past.frequency, effective_from: past.start });
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (changing && frequency && start) change.mutate({ frequency, effective_from: start });
  };

  return (
    <SetupFrame embedded={embedded} business={business}>
        <SetupTitle embedded={embedded} businessId={businessId} title="Filing frequency" />
        {profile.error && (
          <Banner tone="error">
            {errorText(profile.error)}{" "}
            <Button type="button" variant="link" onClick={() => profile.refetch()}>
              Try again
            </Button>
          </Banner>
        )}
        {profile.isPending && <Loading query={profile} />}

        {data && !data.gstin && (
          <Banner>
            You can choose a filing frequency once your business has a GSTIN. Adding a GSTIN to a business registered with an
            enrolment number isn't available in the app yet.
          </Banner>
        )}

        {data?.gstin && (
          <>
            <p role="status">
              {data.current
                ? `${FREQUENCY_LABEL[data.current.frequency as Frequency] ?? data.current.frequency}, from ${formatDate(data.current.effective_from)}.`
                : "You haven't chosen a filing frequency yet."}
            </p>
            {data.window.opens && data.window.closes ? (
              <p>
                A change for the quarter starting {formatDate(data.window.for_quarter)} can be made on the GST portal from{" "}
                {formatDate(data.window.opens)} to {formatDate(data.window.closes)}.
              </p>
            ) : null}
            {data.warnings.length > 0 && (
              <Banner>
                <ul>
                  {data.warnings.map((w) => (
                    <li key={w}>{warningText(w)}</li>
                  ))}
                </ul>
              </Banner>
            )}

            {done && (
              <Banner>
                Saved: {FREQUENCY_LABEL[done.row.frequency]}, from {formatDate(done.row.effective_from)}.
                {done.superseded_instances.length > 0 &&
                  ` ${done.superseded_instances.length} empty return period${done.superseded_instances.length === 1 ? " was" : "s were"} replaced to match.`}
                {done.warnings.length > 0 && (
                  <ul>
                    {done.warnings.map((w) => (
                      <li key={w}>{warningText(w)}</li>
                    ))}
                  </ul>
                )}
              </Banner>
            )}

            {EDITORS.has(business.role) && (
              <form onSubmit={submit} noValidate>
                <h2>{data.current ? "Change frequency" : "Choose frequency"}</h2>
                <RadioGroup<Frequency>
                  legend="How often do you file GSTR-1?"
                  name="frequency"
                  options={[
                    { value: "quarterly", label: FREQUENCY_LABEL.quarterly },
                    { value: "monthly", label: FREQUENCY_LABEL.monthly },
                  ]}
                  value={shown}
                  onChange={(v) => choose(() => { setPast({ frequency: "", start: "" }); setFrequency(v); })}
                  error={adding ? undefined : err("frequency")}
                />
                {changing && (
                  <RadioGroup<string>
                    legend="Starting from the quarter that begins"
                    name="effective_from"
                    options={quarters.map((q) => ({ value: q, label: formatDate(q) }))}
                    value={start}
                    onChange={(v) => choose(() => setStartsOn(v))}
                    hint="The quarter your choice on the GST portal starts from. Rule 61A sets when it can change."
                    error={err("effective_from")}
                  />
                )}
                {formError && !adding && <Banner tone="error">{formError.message || errorText(formError)}</Banner>}
                {changing && (
                  <div className="actions">
                    <Button type="submit" busy={change.isPending}>
                      Save frequency
                    </Button>
                  </div>
                )}
              </form>
            )}

            {EDITORS.has(business.role) && earlier.length > 0 && (
              <>
                <Button
                  type="button"
                  variant="link"
                  aria-expanded={pastOpen}
                  onClick={() => choose(() => { setPast({ frequency: "", start: "" }); setPastOpen(!pastOpen); })}
                >
                  Start from an earlier quarter
                </Button>
                {pastOpen && (
                  <form onSubmit={submitPast} noValidate aria-label="Start from an earlier quarter">
                    <p>
                      For reports dated before you joined Kartaa. Their returns are added to your list, and you can mark any you
                      have already filed as completed. Returns you have now don't change. A quarter
                      can't be removed once added.
                    </p>
                    <RadioGroup<string>
                      legend="First quarter to add"
                      name="earlier_start"
                      options={earlier.map((q) => ({ value: q, label: formatDate(q) }))}
                      value={past.start}
                      onChange={(v) => choose(() => { setFrequency(""); setPast({ ...past, start: v }); })}
                      error={adding ? err("effective_from") : undefined}
                    />
                    {past.start && (
                      <RadioGroup<Frequency>
                        legend="How did you file GSTR-1 then?"
                        name="earlier_frequency"
                        options={[
                          { value: "quarterly", label: FREQUENCY_LABEL.quarterly },
                          { value: "monthly", label: FREQUENCY_LABEL.monthly },
                        ]}
                        value={past.frequency}
                        onChange={(v) => choose(() => { setFrequency(""); setPast({ ...past, frequency: v }); })}
                        error={adding ? err("frequency") : undefined}
                      />
                    )}
                    {formError && adding && <Banner tone="error">{formError.message || errorText(formError)}</Banner>}
                    {past.start && (
                      <div className="actions">
                        <Button type="submit" variant="secondary" busy={change.isPending && adding} disabled={!past.frequency}>
                          Add earlier quarters
                        </Button>
                      </div>
                    )}
                  </form>
                )}
              </>
            )}

            {data.history.length > 0 && (
              <>
                <h2>History</h2>
                <table className="products">
                  <thead>
                    <tr>
                      <th scope="col">Frequency</th>
                      <th scope="col">From</th>
                      <th scope="col">Chosen on</th>
                      <th scope="col">Notes</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.history.map((h) => (
                      <tr key={h.id}>
                        <td data-label="Frequency">{FREQUENCY_LABEL[h.frequency]}</td>
                        <td data-label="From">{formatDate(h.effective_from)}</td>
                        <td data-label="Chosen on">{formatDate(todayIst(new Date(h.chosen_at)))}</td>
                        <td data-label="Notes">{h.warnings.filter((w) => !(h.id === firstId && w === "outside_window")).map(warningText).join(" ") || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}
          </>
        )}
    </SetupFrame>
  );
}
