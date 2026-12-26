import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type PointerEvent } from "react";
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
import { SettingsEyebrow } from "./SettingsEyebrow";
import { removePictureText } from "./changeTexts";
import { PictureChoice } from "./PictureChoice";
import { MAX_H, MAX_W, fileToImage, prepareSignature, type Ready } from "./signatureImage";
import { FilePicker } from "../../kit/FilePicker";
import { pictureProblem } from "../../kit/limits";

type SignatureOut = components["schemas"]["SignatureOut"];

export const signatureKey = (businessId: string) => ["b", businessId, "signature"];

/** GET /signature: whether the feature is switched on, and the saved signature. Settings shows its link only when on. */
export function useSignature(businessId: string, enabled = true) {
  return useQuery<SignatureOut, ApiError>({
    queryKey: signatureKey(businessId),
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/signature", { params: { path: { business_id: businessId } } })),
    enabled,
  });
}

/** A signing pad: pointer events, so a mouse, a finger on Android and a stylus all draw the same way. */
function DrawPad({ onChange }: { onChange: (drawn: boolean) => void }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const last = useRef<{ x: number; y: number } | null>(null);
  const point = (e: PointerEvent<HTMLCanvasElement>) => {
    const c = e.currentTarget;
    const r = c.getBoundingClientRect();
    return { x: ((e.clientX - r.left) * c.width) / (r.width || 1), y: ((e.clientY - r.top) * c.height) / (r.height || 1) };
  };
  const down = (e: PointerEvent<HTMLCanvasElement>) => {
    e.currentTarget.setPointerCapture?.(e.pointerId);
    last.current = point(e);
  };
  const move = (e: PointerEvent<HTMLCanvasElement>) => {
    const from = last.current;
    const ctx = e.currentTarget.getContext("2d");
    if (!from || !ctx) return;
    const to = point(e);
    ctx.strokeStyle = "#111111";
    ctx.lineWidth = 3;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.beginPath();
    ctx.moveTo(from.x, from.y);
    ctx.lineTo(to.x, to.y);
    ctx.stroke();
    last.current = to;
    onChange(true);
  };
  const up = () => {
    last.current = null;
  };
  return (
    <canvas
      ref={canvas}
      id="signature-pad"
      className="sig-pad"
      width={MAX_W}
      height={MAX_H}
      aria-label="Signature pad: sign here with your mouse, finger or stylus"
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={up}
      onPointerLeave={up}
      onPointerCancel={up}
    />
  );
}

/**
 * Settings › Invoice signature (#601, D-138): an optional picture of the authorised signatory's signature, drawn or
 * uploaded, that prints above "Authorised Signatory" on invoices, credit notes and debit notes issued from now on.
 * Owners and admins change it; every member sees it. Hidden (not found) while the feature is switched off.
 * Desktop and the Android app show the same page.
 */
export function SignaturePage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const member = Boolean(business && canViewSettings(business));
  const signature = useSignature(businessId, member && FEATURES.invoicing);
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<"draw" | "upload">("draw");
  const [replacing, setReplacing] = useState(false);
  const [drawn, setDrawn] = useState(false);
  const [padKey, setPadKey] = useState(0);
  const [picked, setPicked] = useState<Ready | null>(null);
  const [keepOriginal, setKeepOriginal] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const done = (out: SignatureOut) => {
    queryClient.setQueryData(signatureKey(businessId), out);
    setReplacing(false);
    setDrawn(false);
    setPicked(null);
    setPadKey((k) => k + 1);
  };
  const save = useMutation<SignatureOut, ApiError, string>({
    mutationFn: (image) =>
      call(() => api.PUT("/api/v1/b/{business_id}/signature", { params: { path: { business_id: businessId } }, body: { image } })),
    onSuccess: done,
  });
  const [asking, setAsking] = useState(false); // Remove asks first
  const remove = useMutation<SignatureOut, ApiError, void>({
    mutationFn: () => call(() => api.DELETE("/api/v1/b/{business_id}/signature", { params: { path: { business_id: businessId } } })),
    onSuccess: done,
    onSettled: () => setAsking(false),
  });

  if (businesses.isPending || (member && signature.isPending)) {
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
  if (!business || !member || !FEATURES.invoicing || signature.data?.available === false || signature.error?.status === 404) return <NotFound />;

  const canEdit = EDITORS.has(business.role);
  const saved = signature.data?.signature ?? null;
  const editing = canEdit && (!saved || replacing);

  const submit = () => {
    setProblem(null);
    if (mode === "upload") {
      if (picked) save.mutate((keepOriginal && picked.original) || picked.image);
      return;
    }
    const pad = document.getElementById("signature-pad") as HTMLCanvasElement | null;
    // #760: trimmed to the ink and widened to the signature shape, like an upload.
    const ready = pad ? prepareSignature(pad, pad.width, pad.height, false) : null;
    if (ready && "image" in ready) save.mutate(ready.image);
    else setProblem("We couldn't read the signature. Try drawing it again.");
  };
  const pick = async (file: File | undefined) => {
    setProblem(null);
    setPicked(null);
    setKeepOriginal(false);
    if (!file) return;
    // #738: type, size and pixel count first, so a huge photo is never drawn in the browser.
    const wrong = await pictureProblem(file, "signature");
    if (wrong) return setProblem(wrong);
    // #760, D-173: the paper removed, a photo refused, the shape fitted; the words say what to change.
    const ready = await fileToImage(file);
    if ("image" in ready) setPicked(ready);
    else setProblem(ready.problem);
  };

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide">
        <SettingsEyebrow businessId={businessId} here="Invoice signature" />
        <h1>Invoice signature</h1>
        <p className="lead">
          Optional. Your signature prints above "Authorised Signatory" on invoices, credit notes and debit notes you issue from
          now on. Documents already issued keep what they had. Without one, the space stays blank for a hand signature. It is a picture of
          your signature, not a digital signature.
        </p>
        {signature.isError && <Banner tone="error">We couldn't load this. {errorText(signature.error)}</Banner>}

        {saved && !replacing && (
          <section className="panel" aria-labelledby="sig-saved">
            <div className="panel-h">
              <h2 id="sig-saved">Your signature</h2>
            </div>
            <div className="pad">
              <div className="sig-box">
                <img src={saved.image} alt="Your saved signature" />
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
                  <p className="hint">Only an owner or admin can change the signature.</p>
                </MembersOnly>
              )}
              {remove.isError && <Banner tone="error">{errorText(remove.error)}</Banner>}
            </div>
          </section>
        )}

        {!saved && !canEdit && <p className="hint">No signature yet.<MembersOnly> Only an owner or admin can add one.</MembersOnly></p>}

        {editing && (
          <section className="panel" aria-labelledby="sig-add">
            <div className="panel-h">
              <h2 id="sig-add">{saved ? "Replace your signature" : "Add a signature"}</h2>
            </div>
            <div className="pad">
              <div className="sig-tabs" role="radiogroup" aria-label="How to add your signature">
                {(["draw", "upload"] as const).map((m) => (
                  <button
                    key={m}
                    type="button"
                    role="radio"
                    aria-checked={mode === m}
                    className={`sig-tab${mode === m ? " on" : ""}`}
                    onClick={() => {
                      setMode(m);
                      setProblem(null);
                    }}
                  >
                    {m === "draw" ? "Draw" : "Upload a picture"}
                  </button>
                ))}
              </div>
              {mode === "draw" ? (
                <>
                  <DrawPad key={padKey} onChange={setDrawn} />
                  <p className="hint">Sign with your mouse, finger or stylus, on the line.</p>
                </>
              ) : (
                <>
                  <div className="field">
                    <label htmlFor="signature-file">Picture of your signature (PNG or JPG)</label>
                    <FilePicker id="signature-file" accept="image/png,image/jpeg" onChange={(e) => void pick(e.target.files?.[0])} />
                  </div>
                  <p className="hint">
                    Sign in dark ink on plain white paper and take a photo with only the paper around it. Under 5 MB. We remove the paper
                    and shadows, trim the empty edges and shrink it to fit the signature space. You see the result before you save.
                  </p>
                  {picked && <PictureChoice ready={picked} keep={keepOriginal} onKeep={setKeepOriginal} what="signature" />}
                </>
              )}
              {problem && <Banner tone="error">{problem}</Banner>}
              {save.isError && <Banner tone="error">{errorText(save.error)}</Banner>}
              <div className="sig-actions">
                <Button
                  type="button"
                  variant="primary"
                  busy={save.isPending}
                  disabled={mode === "draw" ? !drawn : !picked}
                  onClick={submit}
                >
                  Save signature
                </Button>
                {mode === "draw" && (
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => {
                      setDrawn(false);
                      setPadKey((k) => k + 1);
                    }}
                  >
                    Clear
                  </Button>
                )}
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
          <ConfirmChange text={removePictureText("signature")} busy={remove.isPending} onConfirm={() => remove.mutate()} onBack={() => setAsking(false)} />
        )}
      </main>
    </>
  );
}
