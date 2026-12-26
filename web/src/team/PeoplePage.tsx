import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, call } from "../api/client";
import { errorText, type ApiError } from "../api/errors";
import type { components } from "../api/schema";
import { formatDateTimeIst } from "../format/dates";
import { Banner } from "../kit/Banner";
import { Button } from "../kit/Button";
import { Field } from "../kit/Field";
import { Loading } from "../kit/Loading";
import { SelectField } from "../kit/SelectField";
import { ROLES, roleLabel, StaffPage, type Role } from "./staff";

type Team = components["schemas"]["Team"];
type Person = Team["people"][number];

/** Who works here and what each may open (D-187). Only the owner sees this page. */
export function PeoplePage() {
  return <StaffPage area="team">{() => <People />}</StaffPage>;
}

const KEY = ["staff", "team"];

function People() {
  const client = useQueryClient();
  const team = useQuery<Team, ApiError>({ queryKey: KEY, queryFn: () => call(() => api.GET("/api/v1/staff/team")) });
  const [done, setDone] = useState<string | null>(null);
  const changed = (what: string) => {
    setDone(what);
    client.invalidateQueries({ queryKey: KEY });
  };
  return (
    <>
      <h1>Team</h1>
      {done && <Banner>{done}</Banner>}
      <AddPerson onAdded={changed} onStart={() => setDone(null)} />
      <section className="card" aria-labelledby="people">
        <h2 id="people">People</h2>
        {team.error && (
          <Banner tone="error">
            {errorText(team.error)}{" "}
            <Button type="button" variant="link" onClick={() => team.refetch()}>
              Try again
            </Button>
          </Banner>
        )}
        {team.isPending && <Loading query={team} />}
        {team.data && (
          <ul className="list">
            {team.data.people.map((p) => (
              <PersonRow key={p.id} person={p} onChanged={changed} onStart={() => setDone(null)} />
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

function AddPerson({ onAdded, onStart }: { onAdded: (what: string) => void; onStart: () => void }) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role | "">("");
  const [missing, setMissing] = useState<{ email?: string; role?: string }>({});
  const add = useMutation<components["schemas"]["StaffInviteOut"], ApiError>({
    mutationFn: () => call(() => api.POST("/api/v1/staff/team/invites", { body: { email: email.trim(), role: role as Role } })),
    onMutate: onStart,
    onSuccess: (made) => {
      setEmail("");
      setRole("");
      onAdded(`${made.email} is added as ${roleLabel(made.role)}. We've emailed them a link to set up their account. It works until ${formatDateTimeIst(made.expires_at)}.`);
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const empty = { email: email.trim() ? undefined : "Enter their work email.", role: role ? undefined : "Choose a role." };
    setMissing(empty);
    if (!empty.email && !empty.role) add.mutate();
  };
  return (
    <form className="card" onSubmit={submit} noValidate aria-labelledby="add">
      <h2 id="add">Add a person</h2>
      {add.error && add.error.field !== "email" && <Banner tone="error">{errorText(add.error)}</Banner>}
      <Field
        label="Work email"
        type="email"
        autoComplete="off"
        value={email}
        onChange={(e) => {
          setEmail(e.target.value);
          if (add.error) add.reset();
        }}
        hint="Not an email they use as a Kartaa customer."
        error={missing.email ?? (add.error?.field === "email" ? errorText(add.error) : undefined)}
      />
      <SelectField
        label="Role"
        options={ROLES.map(({ value, label }) => ({ value, label }))}
        value={role}
        onChange={(e) => setRole(e.target.value as Role | "")}
        hint={role ? ROLES.find((r) => r.value === role)!.can : undefined}
        error={missing.role}
      />
      <Button type="submit" busy={add.isPending}>
        Add
      </Button>
    </form>
  );
}

function PersonRow({ person: p, onChanged, onStart }: { person: Person; onChanged: (what: string) => void; onStart: () => void }) {
  const [asking, setAsking] = useState(false);
  const params = { params: { path: { user_id: p.id } } };
  const setRole = useMutation<unknown, ApiError, Role>({
    mutationFn: (role) => call(() => api.PATCH("/api/v1/staff/team/people/{user_id}", { ...params, body: { role } })),
    onMutate: onStart,
    onSuccess: (_, role) => onChanged(`${p.email} is now ${roleLabel(role)}.`),
  });
  const end = useMutation<unknown, ApiError>({
    mutationFn: () =>
      p.joined
        ? call(() => api.DELETE("/api/v1/staff/team/people/{user_id}", params))
        : call(() => api.DELETE("/api/v1/staff/team/invites/{invite_id}", { params: { path: { invite_id: p.id } } })),
    onMutate: onStart,
    onSuccess: () => onChanged(p.joined ? `${p.email} no longer has access.` : `The invitation to ${p.email} is cancelled.`),
  });
  const error = setRole.error ?? end.error;
  const status = p.joined
    ? p.two_step_on
      ? "Two-step sign-in is on"
      : "Hasn't turned on two-step sign-in, so nothing opens yet"
    : p.invite_expired
      ? "Invitation ran out. Add them again to send a new one"
      : `Invited, works until ${formatDateTimeIst(p.invite_expires_at!)}`;
  return (
    <li>
      <div className="staff-person">
        <span>
          <strong>{p.email}</strong>
          <span className="hint">
            {p.me ? "You · " : ""}
            {p.joined && !p.me ? "" : `${roleLabel(p.role)} · `}
            {status}
          </span>
        </span>
        {!p.me && (
          <span className="staff-actions">
            {p.joined && (
              <select aria-label={`Role of ${p.email}`} value={p.role} disabled={setRole.isPending} onChange={(e) => setRole.mutate(e.target.value as Role)}>
                {ROLES.map((r) => (
                  <option key={r.value} value={r.value}>
                    {r.label}
                  </option>
                ))}
              </select>
            )}
            {!asking && (
              <Button type="button" variant="link" onClick={() => setAsking(true)}>
                {p.joined ? "Remove" : "Cancel invitation"}
              </Button>
            )}
          </span>
        )}
      </div>
      {asking && (
        <div role="group" aria-label={`Confirm for ${p.email}`}>
          <p>{p.joined ? `Remove ${p.email}? They are signed out now and their login is deleted.` : `Cancel the invitation to ${p.email}? The link in their email stops working.`}</p>
          <div className="actions">
            <Button type="button" variant="link" onClick={() => setAsking(false)}>
              Keep
            </Button>
            <Button type="button" busy={end.isPending} onClick={() => end.mutate()}>
              {p.joined ? "Remove" : "Cancel invitation"}
            </Button>
          </div>
        </div>
      )}
      {error && <Banner tone="error">{errorText(error)}</Banner>}
    </li>
  );
}
