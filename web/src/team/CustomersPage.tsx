import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { api, call } from "../api/client";
import { errorText, type ApiError } from "../api/errors";
import type { components } from "../api/schema";
import { Banner } from "../kit/Banner";
import { Button } from "../kit/Button";
import { Loading } from "../kit/Loading";
import { StaffPage } from "./staff";
import { UsageSection } from "./UsageSection";

type Customers = components["schemas"]["Customers"];
type Kind = Customers["kinds"][number]["kind"];
type Emails = components["schemas"]["CustomerEmails"];

const KINDS: Record<Kind, { label: string; hint: string }> = {
  both: { label: "Invoices and GST returns", hint: "Bring sales reports or outside invoices too" },
  invoices: { label: "Invoices only", hint: "Don't sell anywhere they bring reports from" },
  gst: { label: "GST returns only", hint: "Invoicing is turned off" },
  not_set_up: { label: "Setup not finished", hint: "Have a business but haven't said where they sell" },
  no_business: { label: "Signed up, no business yet", hint: "Stopped after creating a login" },
};
const ORDER: Kind[] = ["both", "invoices", "gst", "not_set_up", "no_business"];

const monthName = (m: string) => new Date(`${m}-01T00:00:00Z`).toLocaleDateString("en-IN", { month: "long", year: "numeric", timeZone: "UTC" });

/** How many customers there are and what they use; for owner and marketing, their email addresses too (D-187). */
export function CustomersPage() {
  return <StaffPage area="numbers">{() => <Numbers />}</StaffPage>;
}

function Numbers() {
  const customers = useQuery<Customers, ApiError>({ queryKey: ["staff", "customers"], queryFn: () => call(() => api.GET("/api/v1/staff/customers")) });
  if (customers.error)
    return (
      <Banner tone="error">
        {errorText(customers.error)}{" "}
        <Button type="button" variant="link" onClick={() => customers.refetch()}>
          Try again
        </Button>
      </Banner>
    );
  if (!customers.data) return <Loading query={customers} />;
  const c = customers.data;
  const count = (k: Kind) => c.kinds.find((x) => x.kind === k) ?? { businesses: 0, people: 0 };
  return (
    <>
      <h1>Customers</h1>
      <dl className="staff-stats">
        <div>
          <dt>Businesses</dt>
          <dd>{c.businesses}</dd>
        </div>
        <div>
          <dt>Business owners</dt>
          <dd>{c.owners}</dd>
        </div>
        <div>
          <dt>People with a login</dt>
          <dd>{c.people}</dd>
        </div>
      </dl>
      <section className="card" aria-labelledby="by-use">
        <h2 id="by-use">By what they use</h2>
        <ul className="list staff-rows">
          {ORDER.map((k) => (
            <li key={k}>
              <span>
                <strong>{KINDS[k].label}</strong>
                <span className="hint">{KINDS[k].hint}</span>
              </span>
              <span className="num">{k === "no_business" ? count(k).people : count(k).businesses}</span>
            </li>
          ))}
        </ul>
        <p className="hint">The last line counts people. The others count businesses.</p>
      </section>
      <section className="card" aria-labelledby="by-month">
        <h2 id="by-month">New businesses by month</h2>
        {c.new_businesses.length === 0 ? (
          <p>No businesses yet.</p>
        ) : (
          <ul className="list staff-rows">
            {c.new_businesses.map((m) => (
              <li key={m.month}>
                <span>{monthName(m.month)}</span>
                <span className="num">{m.businesses}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <UsageSection />
      {c.can_see_emails && <EmailList />}
    </>
  );
}

function EmailList() {
  const [kind, setKind] = useState<Kind | "">("");
  const [copied, setCopied] = useState<"yes" | "no" | null>(null);
  // Asked for only on the button, never kept or refetched: every opening is recorded.
  const list = useMutation<Emails, ApiError, Kind | "">({
    mutationFn: (k) => call(() => api.GET("/api/v1/staff/customers/emails", { params: { query: k ? { kind: k } : {} } })),
    onMutate: () => setCopied(null),
  });
  const text = list.data?.emails.join(", ") ?? "";
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied("yes");
    } catch {
      setCopied("no");
    }
  };
  return (
    <section className="card" aria-labelledby="emails">
      <h2 id="emails">Email addresses</h2>
      <p className="hint">
        Use these for messages about the service, such as a price or terms change. Nobody has agreed to promotional email. Each time a list is
        opened, it is recorded.
      </p>
      <div className="field">
        <label htmlFor="email-kind">Which customers</label>
        <select
          id="email-kind"
          value={kind}
          onChange={(e) => {
            setKind(e.target.value as Kind | "");
            list.reset();
          }}
        >
          <option value="">Everyone</option>
          {ORDER.map((k) => (
            <option key={k} value={k}>
              {KINDS[k].label}
            </option>
          ))}
        </select>
      </div>
      {list.error && <Banner tone="error">{errorText(list.error)}</Banner>}
      {!list.data ? (
        <Button type="button" variant="secondary" busy={list.isPending} onClick={() => list.mutate(kind)}>
          Show the emails
        </Button>
      ) : list.data.emails.length === 0 ? (
        <p>No one in this group.</p>
      ) : (
        <>
          <div className="field">
            <label htmlFor="email-list">
              {list.data.emails.length} {list.data.emails.length === 1 ? "address" : "addresses"}
            </label>
            <textarea id="email-list" readOnly rows={5} value={text} />
            <p className="hint">Paste them in Bcc, so customers don't see each other's address.</p>
          </div>
          <Button type="button" onClick={copy}>
            Copy
          </Button>
          <p role="status">{copied === "yes" ? "Copied." : copied === "no" ? "Couldn't copy. Select the text and copy it." : ""}</p>
        </>
      )}
    </section>
  );
}
