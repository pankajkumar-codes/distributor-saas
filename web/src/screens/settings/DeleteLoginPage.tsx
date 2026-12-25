import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import { signOut } from "../../auth/session";
import { useFeatures } from "../../auth/useFeatures";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { Loading } from "../../kit/Loading";
import { NotFound } from "../../kit/NotFound";
import { TopBar } from "../../kit/TopBar";
import { SettingsEyebrow } from "./SettingsEyebrow";

/**
 * Settings › Two-step sign-in › Delete my login (issue #699 part 4). For a team member who is leaving: it removes
 * them from every business, ends every session, deletes their sign-in and takes their name and email off the
 * records they worked on. The businesses keep those records. An owner of an open business is refused by the server
 * (409 owns_business) and told here to close the business first. Shown only while the closure switch is on.
 */
export function DeleteLoginPage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const features = useFeatures();
  const navigate = useNavigate();
  const here = useLocation().pathname;
  const [email, setEmail] = useState("");
  const [missing, setMissing] = useState<string>();

  const remove = useMutation<unknown, ApiError>({
    mutationFn: () => call(() => api.POST("/api/v1/me/delete-login", { body: { confirm_email: email.trim() } })),
    // The server has already ended every session; this clears the tab, and the sign-in page says the login is gone.
    onSuccess: () => signOut({ rememberPage: false, deleted: true }),
  });

  if (businesses.isPending) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (!business || !features.account_closure) return <NotFound />;

  const owner = business.role === "owner";
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const empty = email.trim() ? undefined : "Type the email you sign in with.";
    setMissing(empty);
    if (!empty) remove.mutate();
  };
  const signInAgain = async () => {
    await signOut();
    navigate(`/signin?next=${encodeURIComponent(here)}`, { replace: true });
  };
  const err = remove.error;
  const emailError = err?.code === "email_mismatch" ? "That isn't the email you sign in with." : missing;

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page">
        <SettingsEyebrow businessId={businessId} here="Delete my login" />
        <h1>Delete my login</h1>
        <p className="lead">
          For team members who are leaving. Your login is deleted and you are removed from every business on Kartaa. The
          businesses keep the invoices and records you worked on, without your name or email.
        </p>

        {owner || err?.code === "owns_business" ? (
          <Banner>
            You own a business on Kartaa, so you can't delete your login yet. First{" "}
            <Link to={`/b/${businessId}/settings/close`}>close the business</Link>. Your login can be deleted after that.
          </Banner>
        ) : (
          <form className="panel pad" onSubmit={submit} noValidate>
            <p>This can't be undone. To use Kartaa again later, you would sign up and be invited again.</p>
            <Field
              label="Type the email you sign in with"
              type="email"
              autoComplete="off"
              value={email}
              maxLength={254}
              error={emailError}
              onChange={(e) => setEmail(e.target.value)}
            />
            {err?.code === "reauth_required" && (
              <Banner>
                To delete your login, sign in again first. It's a check that it's really you.{" "}
                <Button type="button" variant="link" onClick={signInAgain}>
                  Sign in again
                </Button>
              </Banner>
            )}
            {err && !["email_mismatch", "reauth_required", "owns_business"].includes(err.code) && (
              <Banner tone="error">{errorText(err)}</Banner>
            )}
            <div className="actions">
              <Link className="btn btn-secondary" to={`/b/${businessId}/settings/security`}>
                Keep my login
              </Link>
              <Button type="submit" variant="danger" busy={remove.isPending}>
                Delete my login
              </Button>
            </div>
          </form>
        )}
      </main>
    </>
  );
}
