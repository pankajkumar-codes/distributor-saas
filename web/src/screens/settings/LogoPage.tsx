import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { canViewSettings } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { FEATURES } from "../../features";
import { formatDate } from "../../format/dates";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { ConfirmChange } from "../../kit/ConfirmChange";
import { Loading } from "../../kit/Loading";
import { NoAccess } from "../../kit/NoAccess";
import { NotFound } from "../../kit/NotFound";
import { MembersOnly } from "../../kit/SupportView";
import { TopBar } from "../../kit/TopBar";
import { EDITORS } from "./CompanyPage";
import { logoFileToImage } from "./logoImage";
import { PictureChoice } from "./PictureChoice";
import type { Ready } from "./signatureImage";
import { pictureProblem } from "../../kit/limits";
import { SettingsEyebrow } from "./SettingsEyebrow";
import { removePictureText } from "./changeTexts";
import { FilePicker } from "../../kit/FilePicker";

type LogoOut = components["schemas"]["LogoOut"];

export const logoKey = (businessId: string) => ["b", businessId, "logo"];

/** GET /logo: whether the feature is switched on, and the saved logo. Settings shows its link only when on. */
export function useLogo(businessId: string, enabled = true) {
  return useQuery<LogoOut, ApiError>({
    queryKey: logoKey(businessId),
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/logo", { params: { path: { business_id: businessId } } })),
    enabled,
  });
}

/**
 * Settings › Invoice logo (#613, D-142): an optional logo that prints at the top left of invoices, credit notes and
 * debit notes issued from now on. Owners and admins change it; every member sees it. Hidden (not found) while the
 * feature is switched off. Desktop and the Android app show the same page.
 */
export function LogoPage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const member = Boolean(business && canViewSettings(business));
  const logo = useLogo(businessId, member && FEATURES.invoicing);
  const queryClient = useQueryClient();
  const [replacing, setReplacing] = useState(false);
  const [picked, setPicked] = useState<Ready | null>(null);
  const [keepOriginal, setKeepOriginal] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const done = (out: LogoOut) => {
    queryClient.setQueryData(logoKey(businessId), out);
    setReplacing(false);
    setPicked(null);
  };
  const save = useMutation<LogoOut, ApiError, string>({
    mutationFn: (image) =>
      call(() => api.PUT("/api/v1/b/{business_id}/logo", { params: { path: { business_id: businessId } }, body: { image } })),
    onSuccess: done,
  });
  const [asking, setAsking] = useState(false); // Remove asks first
  const remove = useMutation<LogoOut, ApiError, void>({
    mutationFn: () => call(() => api.DELETE("/api/v1/b/{business_id}/logo", { params: { path: { business_id: businessId } } })),
    onSuccess: done,
    onSettled: () => setAsking(false),
  });

  if (businesses.isPending || (member && logo.isPending)) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (businesses.error) {
    return (
      <main className="page page-wide">
        <Banner tone="error">{errorText(businesses.error)}</Banner>
      </main>
    );
  }
  if (business && !member) return <NoAccess businessId={businessId} />;
  if (!business || !member || !FEATURES.invoicing || logo.data?.available === false || logo.error?.status === 404) return <NotFound />;

  const canEdit = EDITORS.has(business.role);
  const saved = logo.data?.logo ?? null;
  const editing = canEdit && (!saved || replacing);

  const pick = async (file: File | undefined) => {
    setProblem(null);
    setPicked(null);
    setKeepOriginal(false);
    if (!file) return;
    // #738: type, size and pixel count first, so a huge photo is never drawn in the browser.
    const wrong = await pictureProblem(file, "logo");
    if (wrong) return setProblem(wrong);
    // #760, D-173: a plain light background removed, margins trimmed, then square or wider only.
    const ready = await logoFileToImage(file);
    if ("image" in ready) setPicked(ready);
    else setProblem(ready.problem);
  };

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide">
        <SettingsEyebrow businessId={businessId} here="Invoice logo" />
        <h1>Invoice logo</h1>
        <p className="lead">
          Optional. Your logo prints at the top left of invoices, credit notes and debit notes you issue from now on, beside your business name.
          Documents already issued keep what they had. Without one, the invoice looks as it does today.
        </p>
        {logo.isError && <Banner tone="error">We couldn't load this. {errorText(logo.error)}</Banner>}

        {saved && !replacing && (
          <section className="panel" aria-labelledby="logo-saved">
            <div className="panel-h">
              <h2 id="logo-saved">Your logo</h2>
            </div>
            <div className="pad">
              <div className="logo-box">
                <img src={saved.image} alt="Your saved logo" />
              </div>
              <p className="hint">Saved {formatDate(saved.saved_at.slice(0, 10))}. Prints on new documents.</p>
              {canEdit && (
                <div className="sig-actions">
                  <Button type="button" variant="secondary" onClick={() => setReplacing(true)}>
                    Replace
                  </Button>
                  <Button type="button" variant="danger" onClick={() => setAsking(true)}>
                    Remove
                  </Button>
                </div>
              )}
              {!canEdit && (
                <MembersOnly>
                  <p className="hint">Only an owner or admin can change the logo.</p>
                </MembersOnly>
              )}
              {remove.isError && <Banner tone="error">{errorText(remove.error)}</Banner>}
            </div>
          </section>
        )}

        {!saved && !canEdit && <p className="hint">No logo yet.<MembersOnly> Only an owner or admin can add one.</MembersOnly></p>}

        {editing && (
          <section className="panel" aria-labelledby="logo-add">
            <div className="panel-h">
              <h2 id="logo-add">{saved ? "Replace your logo" : "Add your logo"}</h2>
            </div>
            <div className="pad">
              <div className="field">
                <label htmlFor="logo-file">Logo picture (PNG or JPG)</label>
                <FilePicker id="logo-file" accept="image/png,image/jpeg" onChange={(e) => void pick(e.target.files?.[0])} />
              </div>
              <p className="hint">
                Square or wider than tall, up to 4 times as wide, and under 5 MB. We remove a plain white or
                light background, and you see the result before you save. It prints beside your business name, up to 50 mm wide and 18 mm tall, keeping its shape.
              </p>
              {picked && <PictureChoice ready={picked} keep={keepOriginal} onKeep={setKeepOriginal} what="logo" />}
              {problem && <Banner tone="error">{problem}</Banner>}
              {save.isError && <Banner tone="error">{errorText(save.error)}</Banner>}
              <div className="sig-actions">
                <Button
                  type="button"
                  variant="primary"
                  busy={save.isPending}
                  disabled={!picked}
                  onClick={() => picked && save.mutate((keepOriginal && picked.original) || picked.image)}
                >
                  Save logo
                </Button>
                {saved && (
                  <Button type="button" variant="link" onClick={() => setReplacing(false)}>
                    Cancel
                  </Button>
                )}
              </div>
            </div>
          </section>
        )}
        {asking && (
          <ConfirmChange text={removePictureText("logo")} busy={remove.isPending} onConfirm={() => remove.mutate()} onBack={() => setAsking(false)} />
        )}
      </main>
    </>
  );
}
