import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import { useMe } from "../../auth/useMe";
import { SUPPORT_ROLE, useMyBusinesses } from "../../auth/useMyBusinesses";
import { TIPS_SETTINGS } from "../../consent";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { ConfirmChange } from "../../kit/ConfirmChange";
import { Loading } from "../../kit/Loading";
import { NotFound } from "../../kit/NotFound";
import { TopBar } from "../../kit/TopBar";
import { SettingsEyebrow } from "./SettingsEyebrow";
import { tipsText } from "./changeTexts";

/**
 * Settings › Tips and offers (#833). Each person's own choice, whatever their role: Kartaa emails tips and offers only
 * to people who said yes, here or at sign-up. Sign-in codes and other account emails don't depend on it.
 */
export function TipsPage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const me = useMe();
  const client = useQueryClient();
  const [done, setDone] = useState<"on" | "off" | null>(null);
  const [asking, setAsking] = useState(false);

  const save = useMutation<void, ApiError, boolean>({
    mutationFn: (on) => call(() => api.PUT("/api/v1/me/tips", { body: { on } })),
    onSuccess: (_, on) => {
      setDone(on ? "on" : "off");
      return client.invalidateQueries({ queryKey: ["me"], exact: true });
    },
    // No answer or a server fault: the change may still have gone through, so show what is true now.
    onError: () => client.invalidateQueries({ queryKey: ["me"], exact: true }),
    onSettled: () => setAsking(false),
  });

  if (businesses.isPending || me.isPending) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (!business || business.role === SUPPORT_ROLE) return <NotFound />;
  if (me.error) {
    return (
      <main className="page">
        <Banner tone="error">{errorText(me.error)}</Banner>
      </main>
    );
  }
  const on = me.data?.user.tips === true;

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page">
        <SettingsEyebrow businessId={businessId} here="Tips and offers" />
        <h1>Tips and offers</h1>
        <p className="lead">{TIPS_SETTINGS} This setting is just for you. Other people in the business choose for themselves.</p>
        {save.error && <Banner tone="error">{errorText(save.error)}</Banner>}
        {done === "on" && <Banner>Tips and offers are on.</Banner>}
        {done === "off" && <Banner>Tips and offers are off.</Banner>}
        <section className="card" aria-labelledby="tips-state">
          <h2 id="tips-state">{on ? "On" : "Off"}</h2>
          <p>{on ? "We may email you tips and offers." : "We don't email you tips or offers."}</p>
          <Button type="button" variant={on ? "link" : undefined} onClick={() => setAsking(true)}>
            {on ? "Turn off tips and offers" : "Turn on tips and offers"}
          </Button>
        </section>
        {asking && <ConfirmChange text={tipsText(!on)} busy={save.isPending} onConfirm={() => save.mutate(!on)} onBack={() => setAsking(false)} />}
      </main>
    </>
  );
}
