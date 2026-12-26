import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import { useFeatures } from "../../auth/useFeatures";
import { useMe } from "../../auth/useMe";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { ConfirmChange } from "../../kit/ConfirmChange";
import { Loading } from "../../kit/Loading";
import { NotFound } from "../../kit/NotFound";
import { TopBar } from "../../kit/TopBar";
import { SettingsEyebrow } from "./SettingsEyebrow";
import { remindersText } from "./changeTexts";

/** Only owners get due-date reminder emails (#616, D-143), so only they see the setting. */
export const REMINDER_ROLES = new Set(["owner"]);

/**
 * Settings › Email reminders (#622). The signed-in owner turns the GST due-date reminder emails off or back on, for
 * themselves and every business they own; other owners keep theirs. Shown only while the server's reminders switch is
 * on (`features.due_reminders`). The server keeps the choice either way, and the reminder email links here.
 */
export function RemindersPage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const features = useFeatures();
  const me = useMe();
  const client = useQueryClient();
  const [done, setDone] = useState<"on" | "off" | null>(null);
  const [asking, setAsking] = useState(false);

  const save = useMutation<void, ApiError, boolean>({
    mutationFn: (on) => call(() => api.PUT("/api/v1/me/due-reminders", { body: { on } })),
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
  if (!business || !REMINDER_ROLES.has(business.role) || !features.due_reminders) return <NotFound />;
  if (me.error) {
    return (
      <main className="page">
        <Banner tone="error">{errorText(me.error)}</Banner>
      </main>
    );
  }
  const on = me.data?.user.due_reminders !== false;

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page">
        <SettingsEyebrow businessId={businessId} here="Email reminders" />
        <h1>Email reminders</h1>
        <p className="lead">
          We email you 3 days before a GST return is due, and once more within 7 days after the due date if it is overdue,
          unless you have marked it filed. This setting is just for you, for every business you own. Other owners keep their
          own setting.
        </p>
        {save.error && <Banner tone="error">{errorText(save.error)}</Banner>}
        {done === "on" && <Banner>Reminder emails are on.</Banner>}
        {done === "off" && <Banner>Reminder emails are off. You won't get any more.</Banner>}
        <section className="card" aria-labelledby="reminders-state">
          <h2 id="reminders-state">{on ? "On" : "Off"}</h2>
          <p>{on ? "You get an email before each GST return is due." : "You don't get reminder emails. Check your due dates on Home."}</p>
          <Button type="button" variant={on ? "link" : undefined} onClick={() => setAsking(true)}>
            {on ? "Turn off reminder emails" : "Turn on reminder emails"}
          </Button>
        </section>
        {asking && (
          <ConfirmChange text={remindersText(!on)} busy={save.isPending} onConfirm={() => save.mutate(!on)} onBack={() => setAsking(false)} />
        )}
      </main>
    </>
  );
}
