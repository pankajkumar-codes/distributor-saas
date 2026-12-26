import { type InfiniteData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { api, call } from "../api/client";
import { errorText, type ApiError } from "../api/errors";
import type { components } from "../api/schema";
import { formatDateTimeIst } from "../format/dates";
import { Banner } from "../kit/Banner";
import { Button } from "../kit/Button";
import { Loading } from "../kit/Loading";
import "../screens/help/help.css";
import { SolvedBanner } from "../screens/help/SolvedBanner";
import { StaffPage } from "./staff";

type Inbox = components["schemas"]["StaffSupportRequestList"];
type Thread = components["schemas"]["StaffSupportThread"];
type Status = Thread["request"]["status"];

const MESSAGE_MAX = 4000; // StaffReplyIn.message
const EVERY_MINUTE = 60_000; // new requests and messages show up without a reload, while the page is in view
const INBOX = ["support", "requests"];

const STATUS: Record<Status, { label: string; chip: string; none: string }> = {
  open: { label: "Needs a reply", chip: "chip chip-warn", none: "Nothing is waiting for a reply." },
  answered: { label: "Replied", chip: "chip chip-info", none: "No request is waiting for the customer." },
  closed: { label: "Solved", chip: "chip chip-ok", none: "No solved requests yet." },
};
const FILTERS = [...(Object.keys(STATUS) as Status[]), "all"] as const;
type Filter = (typeof FILTERS)[number];

/** Customers' support requests (#821, D-188), latest activity first, starting with the ones that need a reply. */
export function RequestsPage() {
  return <StaffPage area="support">{() => <Requests />}</StaffPage>;
}

function Requests() {
  const [params, setParams] = useSearchParams();
  // In the address, so Back from a request returns to the same list.
  const filter: Filter = FILTERS.find((f) => f === params.get("show")) ?? "open";
  const inbox = useInfiniteQuery<Inbox, ApiError, InfiniteData<Inbox>, string[], Inbox | null>({
    queryKey: [...INBOX, "list", filter],
    initialPageParam: null,
    queryFn: ({ pageParam }) =>
      call(() =>
        api.GET("/api/v1/support/requests", {
          params: {
            query: {
              ...(filter === "all" ? {} : { status: filter }),
              ...(pageParam ? { before_at: pageParam.next_before_at, before_id: pageParam.next_before_id } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (last) => (last.next_before_id ? last : null),
    refetchInterval: EVERY_MINUTE,
  });
  const rows = inbox.data?.pages.flatMap((p) => p.requests) ?? [];
  return (
    <>
      <h1>Support requests</h1>
      <div className="staff-filter" role="group" aria-label="Show">
        {FILTERS.map((f) => (
          <button key={f} type="button" className="fchip" aria-pressed={f === filter} onClick={() => setParams({ show: f }, { replace: true })}>
            {f === "all" ? "All" : STATUS[f].label}
          </button>
        ))}
      </div>
      {inbox.isPending && <Loading query={inbox} />}
      {inbox.error && (
        <Banner tone="error">
          {errorText(inbox.error)}{" "}
          <Button type="button" variant="link" onClick={() => (inbox.isFetchNextPageError ? inbox.fetchNextPage() : inbox.refetch())}>
            Try again
          </Button>
        </Banner>
      )}
      {inbox.data && rows.length === 0 && <p>{filter === "all" ? "No customer has raised a request yet." : STATUS[filter].none}</p>}
      {rows.length > 0 && (
        <ul className="sr-list" aria-label="Support requests">
          {rows.map((r) => (
            <li key={r.id}>
              <Link to={`/requests/${r.id}`} className="sr-row">
                <span className="sr-subject">{r.subject}</span>
                <span className={STATUS[r.status].chip}>{STATUS[r.status].label}</span>
                <span className="sr-meta">
                  {r.business_name} · {r.category_label} · last message {formatDateTimeIst(r.last_message_at)}{" "}
                  {r.last_author === "staff" ? "from us" : "from the customer"}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {inbox.hasNextPage && (
        <p>
          <Button type="button" variant="secondary" busy={inbox.isFetchingNextPage} onClick={() => inbox.fetchNextPage()}>
            Show more
          </Button>
        </p>
      )}
    </>
  );
}

/** One request: who raised it, every message, the reply box and its status. */
export function RequestPage() {
  const { requestId = "" } = useParams();
  return <StaffPage area="support">{() => <Request key={requestId} id={requestId} />}</StaffPage>;
}

function Request({ id }: { id: string }) {
  const queryClient = useQueryClient();
  const path = { request_id: id };
  const thread = useQuery<Thread, ApiError>({
    queryKey: [...INBOX, "one", id],
    queryFn: () => call(() => api.GET("/api/v1/support/requests/{request_id}", { params: { path } })),
    refetchInterval: EVERY_MINUTE,
  });
  // The id goes with the text: sending the same text again after a dropped answer adds it once; changed text is a new message.
  const [reply, setReply] = useState(() => ({ id: crypto.randomUUID() as string, text: "" }));
  const [said, setSaid] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const [focusBox, setFocusBox] = useState(false);
  useEffect(() => {
    if (focusBox && box.current && !box.current.disabled) {
      box.current.focus();
      setFocusBox(false);
    }
  });
  const done = (t: Thread, words: string) => {
    queryClient.setQueryData([...INBOX, "one", id], t);
    queryClient.invalidateQueries({ queryKey: [...INBOX, "list"] });
    setSaid(words);
  };
  const send = useMutation<Thread, ApiError>({
    mutationFn: () =>
      call(() => api.POST("/api/v1/support/requests/{request_id}/messages", { params: { path }, body: { message_id: reply.id, message: reply.text.trim() } })),
    onMutate: () => {
      setSaid("");
      setStatus.reset();
    },
    onSuccess: (t) => {
      setReply({ id: crypto.randomUUID(), text: "" });
      done(t, "Reply sent. The customer sees it in Kartaa.");
    },
  });
  const setStatus = useMutation<Thread, ApiError, Status>({
    mutationFn: (status) => call(() => api.POST("/api/v1/support/requests/{request_id}/status", { params: { path }, body: { status } })),
    onMutate: () => {
      setSaid("");
      send.reset();
    },
    onSuccess: (t) => {
      done(t, t.request.status === "closed" ? "" : "Open again. It is back under Needs a reply."); // the Solved banner says solved
      if (t.request.status !== "closed") setFocusBox(true);
    },
  });

  const back = (
    <p className="help-crumb">
      <Link to="/requests">Support requests</Link>
    </p>
  );
  if (thread.error && !thread.data)
    return (
      <>
        {back}
        {thread.error.status === 404 ? (
          <>
            <h1>This request isn't here</h1>
            <p>The business may have closed its account.</p>
          </>
        ) : (
          <Banner tone="error">
            {errorText(thread.error)}{" "}
            <Button type="button" variant="link" onClick={() => thread.refetch()}>
              Try again
            </Button>
          </Banner>
        )}
      </>
    );
  if (!thread.data) return <Loading query={thread} />;
  const { request: r, messages } = thread.data;
  const failed = send.error ?? setStatus.error;
  const closed = r.status === "closed";
  return (
    <>
      {back}
      <div className="help-head">
        <h1>{r.subject}</h1>
        {!closed && <span className={STATUS[r.status].chip}>{STATUS[r.status].label}</span>}
      </div>
      <p className="hint sr-from">
        {r.business_name} · {r.category_label} · raised {formatDateTimeIst(r.created_at)}
        {r.requester_email ? ` by ${r.requester_email}` : ""}
      </p>
      {closed && (
        <SolvedBanner
          closedAt={r.closed_at}
          note="Reopen it to reply. The customer can reopen it too."
          busy={setStatus.isPending}
          onReopen={() => setStatus.mutate("open")}
        />
      )}
      <ol className="sr-thread" aria-label="Messages">
        {messages.map((m) => (
          <li key={m.id} className={m.author === "staff" ? "sr-msg sr-staff" : "sr-msg"}>
            <p className="sr-who">
              {m.author === "staff" ? "Kartaa support" : "Customer"} · {formatDateTimeIst(m.created_at)}
            </p>
            <p className="sr-body">{m.body}</p>
          </li>
        ))}
      </ol>
      <form
        className={closed ? "card sr-box-off" : "card"}
        onSubmit={(e) => {
          e.preventDefault();
          if (!closed) send.mutate();
        }}
      >
        <div className="field">
          <label htmlFor="reply">{closed ? "Reopen the request to reply" : "Your reply"}</label>
          <textarea
            id="reply"
            ref={box}
            disabled={closed}
            className="sr-text"
            rows={5}
            maxLength={MESSAGE_MAX}
            value={reply.text}
            readOnly={send.isPending}
            onChange={(e) => setReply({ id: crypto.randomUUID(), text: e.target.value })}
            aria-describedby="reply-hint"
          />
          <p id="reply-hint" className="hint">
            The customer reads it in Kartaa as "Kartaa support". Never ask for a password, a code or their GST portal login.
          </p>
        </div>
        {failed && <Banner tone="error">{errorText(failed)}</Banner>}
        <div className="sr-actions">
          <Button type="submit" busy={send.isPending} disabled={closed || !reply.text.trim() || setStatus.isPending}>
            Send reply
          </Button>
          {!closed && (
            <Button type="button" variant="secondary" busy={setStatus.isPending} disabled={send.isPending} onClick={() => setStatus.mutate("closed")}>
              Mark as solved
            </Button>
          )}
        </div>
        <p role="status">{said}</p>
      </form>
    </>
  );
}
