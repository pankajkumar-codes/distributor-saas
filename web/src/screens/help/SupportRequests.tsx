import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { useFeatures } from "../../auth/useFeatures";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { formatDateTimeIst } from "../../format/dates";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { ErrorDetail } from "../../kit/ErrorDetail";
import { Field } from "../../kit/Field";
import { Loading } from "../../kit/Loading";
import { NotFound } from "../../kit/NotFound";
import { TopBar } from "../../kit/TopBar";
import { SolvedBanner } from "./SolvedBanner";
import { answersFor, categoryFor, STATUS_LABEL, SUPPORT_CATEGORIES, type SupportCategory } from "./supportCategories";
import "./help.css";

type Thread = components["schemas"]["SupportRequestThread"];
type RequestList = components["schemas"]["SupportRequestList"];

const SUBJECT_MAX = 150; // NewSupportRequestIn.subject
const MESSAGE_MAX = 4000; // NewSupportRequestIn.message
const SENT = "Sent. We'll reply here and email you.";
type Said = { text: string; at: string };
/** What a note is tied to: the number of messages and the status. */
const stamp = (t: Thread) => `${t.messages.length}:${t.request.status}`;
const NEVER_SEND = "Never send passwords, two-step codes or your GST portal login.";

/** Everyone in the business but support viewing under a grant (the server refuses them too: support.request). */
function useRequestsBusiness() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  return { businessId, businesses, business, allowed: Boolean(business && business.role !== "support") };
}

function Shell({ children }: { children: ReactNode }) {
  const { businesses, business, allowed } = useRequestsBusiness();
  if (businesses.isPending) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (businesses.error) {
    return (
      <main className="page">
        <Banner tone="error">
          {errorText(businesses.error)}
          <ErrorDetail error={businesses.error} />
        </Banner>
      </main>
    );
  }
  if (!business || !allowed) return <NotFound />;
  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page help">{children}</main>
    </>
  );
}

function Crumbs({ businessId, list = false }: { businessId: string; list?: boolean }) {
  return (
    <p className="help-crumb">
      <Link to={`/b/${businessId}/help`}>Help</Link>
      {list && (
        <>
          {" › "}
          <Link to={`/b/${businessId}/help/requests`}>Your support requests</Link>
        </>
      )}
    </p>
  );
}

function StatusChip({ status }: { status: keyof typeof STATUS_LABEL }) {
  const s = STATUS_LABEL[status];
  return <span className={s.chip}>{s.text}</span>;
}

const listKey = (businessId: string) => ["b", businessId, "support-requests"];

/** /b/{id}/help/requests: the business's requests, latest activity first (owners and admins see everyone's). */
export function SupportRequestsPage() {
  return (
    <Shell>
      <RequestsList />
    </Shell>
  );
}

function RequestsList() {
  const { businessId, business } = useRequestsBusiness();
  const list = useQuery<RequestList, ApiError>({
    queryKey: listKey(businessId),
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/support/requests", { params: { path: { business_id: businessId } } })),
  });
  const everyone = business?.role === "owner" || business?.role === "admin";
  const rows = list.data?.requests ?? [];
  return (
    <>
      <Crumbs businessId={businessId} />
      <div className="help-head">
        <h1>Your support requests</h1>
        <Link className="btn btn-primary" to={`/b/${businessId}/help/requests/new`}>
          Get help with a problem
        </Link>
      </div>
      <p className="ph-sub">
        {everyone ? "Requests raised by anyone in this business." : "Requests you have raised."} We answer here and email you when we
        reply.
      </p>
      {list.isPending && <Loading query={list} />}
      {list.error && (
        <Banner tone="error">
          {errorText(list.error)}
          <ErrorDetail error={list.error} />{" "}
          <Button type="button" variant="link" onClick={() => list.refetch()}>
            Try again
          </Button>
        </Banner>
      )}
      {list.data && rows.length === 0 && (
        <section className="panel">
          <div className="pad">
            <p>No requests yet. If something isn't working, press Get help with a problem.</p>
          </div>
        </section>
      )}
      {rows.length > 0 && (
        <ul className="sr-list" aria-label="Support requests">
          {rows.map((r) => (
            <li key={r.id}>
              <Link to={`/b/${businessId}/help/requests/${r.id}`} className="sr-row">
                <span className="sr-subject">{r.subject}</span>
                <StatusChip status={r.status} />
                <span className="sr-meta">
                  {r.category_label} · last update {formatDateTimeIst(r.last_message_at)}
                  {everyone && !r.mine ? " · raised by a team member" : ""}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/**
 * /b/{id}/help/requests/new: pick the problem, read the matching Help answers, and only then write the request.
 * A category with no answers goes straight to the form.
 */
export function NewSupportRequestPage() {
  return (
    <Shell>
      <NewRequest />
    </Shell>
  );
}

function NewRequest() {
  const { businessId } = useRequestsBusiness();
  const features = useFeatures();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [category, setCategory] = useState<SupportCategory | undefined>();
  const [writing, setWriting] = useState(false);
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [missing, setMissing] = useState<"subject" | "message" | "">("");
  // One key per request being written: a retry after a dropped answer returns the first request, not a second one.
  const key = useRef(crypto.randomUUID());

  const send = useMutation<Thread, ApiError>({
    mutationFn: () =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/support/requests", {
          params: { path: { business_id: businessId }, header: { "idempotency-key": key.current } },
          body: { category: category!.code, category_label: category!.label, subject: subject.trim(), message: message.trim() },
        }),
      ),
    onSuccess: (t) => {
      queryClient.invalidateQueries({ queryKey: listKey(businessId) });
      navigate(`/b/${businessId}/help/requests/${t.request.id}`, { state: { sent: true } });
    },
  });

  const answers = category ? answersFor(category, features) : [];
  const step = !category ? "pick" : writing || answers.length === 0 ? "write" : "read";

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!subject.trim()) return setMissing("subject");
    if (!message.trim()) return setMissing("message");
    setMissing("");
    send.mutate();
  };

  return (
    <>
      <Crumbs businessId={businessId} list />
      <h1>Get help with a problem</h1>
      {step === "pick" && (
        <>
          <p className="ph-sub">What is it about? We'll show you the answers we already have first.</p>
          <ul className="sr-cats" aria-label="What the problem is about">
            {SUPPORT_CATEGORIES.map((c) => (
              <li key={c.code}>
                <button type="button" className="sr-cat" onClick={() => setCategory(c)}>
                  <b>{c.label}</b>
                  <span>{c.hint}</span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}

      {category && step !== "pick" && (
        <p className="sr-picked">
          <span>{category.label}</span>{" "}
          <Button
            type="button"
            variant="link"
            onClick={() => {
              setCategory(undefined);
              setWriting(false);
            }}
          >
            Change
          </Button>
        </p>
      )}

      {step === "read" && (
        <section className="panel" aria-labelledby="sr-answers">
          <div className="panel-h">
            <h2 id="sr-answers">These may answer it</h2>
          </div>
          <div className="pad">
            {answers.map((a) => (
              <details key={a.id} className="help-q">
                <summary>{a.q}</summary>
                {a.a.map((p, i) => (
                  <p key={i}>{p}</p>
                ))}
                {a.link && (
                  <Link className="help-go" to={`/b/${businessId}${a.link.to}`}>
                    Open {a.link.label}
                  </Link>
                )}
              </details>
            ))}
            <div className="sr-actions">
              <Button type="button" onClick={() => setWriting(true)}>
                I still need help
              </Button>
              <Link className="btn btn-secondary" to={`/b/${businessId}/help`}>
                That answered it
              </Link>
            </div>
          </div>
        </section>
      )}

      {step === "write" && (
        <section className="panel" aria-labelledby="sr-form">
          <div className="panel-h">
            <h2 id="sr-form">Tell us what happened</h2>
          </div>
          <form className="pad" onSubmit={submit} noValidate>
            <Field
              label="In a few words"
              hint="For example: Finalise shows an error on invoice INV/26-12/000004"
              value={subject}
              maxLength={SUBJECT_MAX}
              onChange={(e) => setSubject(e.target.value)}
              error={missing === "subject" ? "Write a few words about the problem." : send.error?.field === "subject" ? send.error.message : undefined}
            />
            <div className="field">
              <label htmlFor="sr-message">What were you trying to do, and what did you see?</label>
              <textarea
                id="sr-message"
                className="sr-text"
                rows={6}
                maxLength={MESSAGE_MAX}
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                aria-describedby="sr-message-hint"
                aria-invalid={missing === "message" || undefined}
              />
              <p id="sr-message-hint" className="hint">
                Copy any error message you saw, and the invoice number or return period. {NEVER_SEND}
              </p>
              {missing === "message" && <p className="error">Tell us what happened.</p>}
            </div>
            {send.error && !send.error.field && <Banner tone="error">{send.error.message || errorText(send.error)}</Banner>}
            <Button type="submit" busy={send.isPending}>
              Send to Kartaa support
            </Button>
          </form>
        </section>
      )}
    </>
  );
}

/** /b/{id}/help/requests/{rid}: the request, every message, a reply box, and Mark as solved. */
export function SupportRequestPage() {
  return (
    <Shell>
      <RequestThread />
    </Shell>
  );
}

function RequestThread() {
  const { requestId = "" } = useParams();
  const { businessId, business } = useRequestsBusiness();
  const queryClient = useQueryClient();
  const threadKey = ["b", businessId, "support-requests", requestId];
  const thread = useQuery<Thread, ApiError>({
    queryKey: threadKey,
    queryFn: () =>
      call(() =>
        api.GET("/api/v1/b/{business_id}/support/requests/{request_id}", {
          params: { path: { business_id: businessId, request_id: requestId } },
        }),
      ),
  });
  const [reply, setReply] = useState("");
  const location = useLocation();
  const navigate = useNavigate();
  // A note belongs to the thread as it was when it was said (`at` = its message count and status), so it goes once a
  // reply arrives or the status changes. "Sent" after raising the request comes once: the history entry forgets it.
  const [said, setSaid] = useState<Said | null>(() =>
    (location.state as { sent?: boolean } | null)?.sent ? { text: SENT, at: "1:open" } : null,
  );
  useEffect(() => {
    if ((location.state as { sent?: boolean } | null)?.sent) navigate(location.pathname, { replace: true, state: null });
  }, [location, navigate]);
  const box = useRef<HTMLTextAreaElement>(null);
  const [focusBox, setFocusBox] = useState(false);
  useEffect(() => {
    if (focusBox && box.current && !box.current.disabled) {
      box.current.focus();
      setFocusBox(false);
    }
  });
  const key = useRef(crypto.randomUUID());
  const done = (t: Thread, words: string) => {
    queryClient.setQueryData(threadKey, t);
    queryClient.invalidateQueries({ queryKey: listKey(businessId) });
    setSaid({ text: words, at: stamp(t) });
  };
  const send = useMutation<Thread, ApiError>({
    mutationFn: () =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/support/requests/{request_id}/messages", {
          params: { path: { business_id: businessId, request_id: requestId }, header: { "idempotency-key": key.current } },
          body: { message: reply.trim() },
        }),
      ),
    onSuccess: (t) => {
      setReply("");
      key.current = crypto.randomUUID();
      done(t, SENT);
    },
  });
  const close = useMutation<Thread, ApiError>({
    mutationFn: () =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/support/requests/{request_id}/close", {
          params: { path: { business_id: businessId, request_id: requestId } },
        }),
      ),
    onSuccess: (t) => done(t, ""), // the Solved banner says it
  });
  const reopen = useMutation<Thread, ApiError>({
    mutationFn: () =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/support/requests/{request_id}/reopen", {
          params: { path: { business_id: businessId, request_id: requestId } },
        }),
      ),
    onSuccess: (t) => {
      done(t, "Open again. Write what is still wrong below.");
      setFocusBox(true);
    },
  });

  if (thread.error?.status === 404) return <NotFound />;
  if (thread.isPending) return <Loading query={thread} />;
  if (thread.error) {
    return (
      <Banner tone="error">
        {errorText(thread.error)}
        <ErrorDetail error={thread.error} />{" "}
        <Button type="button" variant="link" onClick={() => thread.refetch()}>
          Try again
        </Button>
      </Banner>
    );
  }
  const { request: r, messages } = thread.data;
  const failed = send.error ?? close.error ?? reopen.error;
  const known = categoryFor(r.category);
  const solved = r.status === "closed";
  const note = said && said.at === stamp(thread.data) ? said.text : "";
  return (
    <>
      <Crumbs businessId={businessId} list />
      <div className="help-head">
        <h1>{r.subject}</h1>
        {!solved && <StatusChip status={r.status} />}
      </div>
      <p className="ph-sub">
        {known?.label ?? r.category_label} · raised {formatDateTimeIst(r.created_at)}
      </p>
      {solved && (
        <SolvedBanner
          closedAt={r.closed_at}
          note="Still a problem? Reopen it to write to Kartaa support again."
          busy={reopen.isPending}
          onReopen={() => {
            setSaid(null);
            reopen.mutate();
          }}
        />
      )}
      {note && <Banner>{note}</Banner>}
      {failed && <Banner tone="error">{failed.message || errorText(failed)}</Banner>}
      <ol className="sr-thread" aria-label="Messages">
        {messages.map((m) => (
          <li key={m.id} className={m.author === "staff" ? "sr-msg sr-staff" : "sr-msg"}>
            <p className="sr-who">
              {m.author === "staff" ? "Kartaa support" : m.mine ? "You" : "A team member"} · {formatDateTimeIst(m.created_at)}
            </p>
            <p className="sr-body">{m.body}</p>
          </li>
        ))}
      </ol>
      {r.status !== "closed" && business?.role === "owner" && (
        <p className="hint">
          If we need to look at your screens to help, you can{" "}
          <Link to={`/b/${businessId}/settings/support?${new URLSearchParams({ ...(known?.section ? { for: known.section } : {}), why: r.subject })}`}>
            give support access
          </Link>{" "}
          and choose what we can see.
        </p>
      )}
      <form
        className={solved ? "panel pad sr-box-off" : "panel pad"}
        onSubmit={(e) => {
          e.preventDefault();
          if (reply.trim() && !solved) send.mutate();
        }}
      >
        <div className="field">
          <label htmlFor="sr-reply">{solved ? "Reopen the request to write a message" : "Add a message"}</label>
          <textarea
            id="sr-reply"
            ref={box}
            disabled={solved}
            className="sr-text"
            rows={4}
            maxLength={MESSAGE_MAX}
            value={reply}
            onChange={(e) => setReply(e.target.value)}
            aria-describedby="sr-reply-hint"
          />
          <p id="sr-reply-hint" className="hint">
            {NEVER_SEND}
          </p>
        </div>
        <div className="sr-actions">
          <Button type="submit" busy={send.isPending} disabled={solved || !reply.trim()}>
            Send
          </Button>
          {!solved && (
            <Button type="button" variant="secondary" busy={close.isPending} onClick={() => close.mutate()}>
              Mark as solved
            </Button>
          )}
        </div>
      </form>
    </>
  );
}
