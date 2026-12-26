import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";

import { api, call } from "../api/client";
import { errorText, type ApiError } from "../api/errors";
import type { components } from "../api/schema";
import { Banner } from "../kit/Banner";
import { Button } from "../kit/Button";
import { Dialog } from "../kit/Dialog";
import { Loading } from "../kit/Loading";
import { Tabs } from "../kit/Tabs";
import { StaffPage, opens } from "./staff";

type Metrics = components["schemas"]["Metrics"];
type MetricList = components["schemas"]["MetricList"];
type Metric = MetricList["metric"];
type Group = components["schemas"]["ListRow"]["group"];
type Device = components["schemas"]["DeviceCount"]["channel"];
type SupportMetrics = components["schemas"]["SupportMetrics"];
type Area = import("./staff").Area;

/** The team metrics dashboards (D-196). Filters live in the address, so a view can be shared with a teammate. */
export function MetricsPage() {
  return <StaffPage area={["numbers", "support"]}>{(me) => <Dashboards areas={me.areas} />}</StaffPage>;
}

export const GROUPS: Record<Group, string> = {
  both: "Invoices and GST returns",
  invoices: "Invoices only",
  gst: "GST returns only",
  not_set_up: "Setup not finished",
  no_business: "No business yet",
};
export const DEVICES: Record<Device, string> = {
  computer_browser: "Computer browser",
  phone_browser: "Phone browser",
  installed: "Installed app",
  android_app: "Android app",
};
const MARKETS = { amazon: "Amazon", flipkart: "Flipkart", meesho: "Meesho" } as const;
const TIPS = { yes: "Agreed", no: "Not agreed" } as const;
const TIPS_SOURCES: Record<string, string> = { signup: "At sign-up", settings: "In Settings", ask: "When asked inside Kartaa" };
const RANGES: [string, string, number][] = [
  ["7d", "Last 7 days", 7],
  ["30d", "Last 30 days", 30],
  ["90d", "Last 90 days", 90],
  ["12m", "Last 12 months", 365],
];
const TABS = ["overview", "funnel", "features", "retention", "segments", "devices", "acquisition", "support"] as const;
type Tab = (typeof TABS)[number];
const TAB_LABELS: Record<Tab, string> = {
  overview: "Overview",
  funnel: "Sign-up to filing",
  features: "Feature use",
  retention: "Retention",
  segments: "Segments and at risk",
  devices: "Devices",
  acquisition: "Where sign-ups come from",
  support: "Support",
};

const SOURCE = {
  launch: "From records kept since launch, so past months show too.",
  devices: "Ways of opening Kartaa are recorded from 26 December 2026.",
  acquisition: "Where each sign-up came from, website visits and codes sent are recorded from the deploy after 26 December 2026; earlier sign-ups show as not recorded.",
};

const iso = (d: Date) => d.toISOString().slice(0, 10);
function todayIst(): Date {
  return new Date(Date.now() + 330 * 60 * 1000);
}

/** The query the page sends, from the address bar. Unknown values are dropped rather than sent. */
export function queryFrom(params: URLSearchParams) {
  const range = params.get("range") ?? "30d";
  const q: Record<string, string | boolean> = {};
  const preset = RANGES.find(([key]) => key === range);
  if (preset) {
    const end = todayIst();
    end.setUTCDate(end.getUTCDate() + 1);
    const start = new Date(end);
    start.setUTCDate(start.getUTCDate() - preset[2]);
    q.start = iso(start);
    q.end = iso(end);
  } else if (range === "custom") {
    const start = params.get("start");
    const end = params.get("end");
    if (start) q.start = start;
    if (end) q.end = end;
  }
  const group = params.get("group");
  if (group && group in GROUPS) q.group = group;
  const device = params.get("device");
  if (device && device in DEVICES) q.device = device;
  const market = params.get("market");
  if (market && market in MARKETS) q.market = market;
  const cohort = params.get("cohort");
  if (cohort && /^\d{4}-\d{2}$/.test(cohort)) q.cohort = cohort;
  const tips = params.get("tips");
  if (tips && tips in TIPS) q.tips = tips;
  q.compare = params.get("compare") !== "0";
  return q;
}

function Dashboards({ areas }: { areas: Area[] }) {
  const [params, setParams] = useSearchParams();
  const [open, setOpen] = useState<{ metric: Metric; label: string } | null>(null);
  const numbers = opens(areas, "numbers");
  const tabs: Tab[] = numbers ? [...TABS] : ["support"];
  const q = queryFrom(params);
  const asked = params.get("tab") as Tab | null;
  const tab: Tab = asked && tabs.includes(asked) ? asked : tabs[0];
  const set = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value === null || value === "") next.delete(key);
    else next.set(key, value);
    setParams(next, { replace: true });
  };
  const data = useQuery<Metrics, ApiError>({
    queryKey: ["staff", "metrics", q],
    queryFn: () => call(() => api.GET("/api/v1/staff/metrics", { params: { query: q } })),
    enabled: numbers && tab !== "support",
  });
  const dates = { start: q.start as string | undefined, end: q.end as string | undefined };
  const support = useQuery<SupportMetrics, ApiError>({
    queryKey: ["staff", "metrics", "support", dates],
    queryFn: () => call(() => api.GET("/api/v1/staff/metrics/support", { params: { query: dates } })),
    enabled: tab === "support",
  });
  const panel = (t: Tab) => {
    if (t === "support") return <Body data={support} render={(d) => <Support d={d} />} />;
    const view = {
      overview: (d: Metrics) => <Overview d={d} onOpen={setOpen} />,
      funnel: (d: Metrics) => <Funnel d={d} onOpen={setOpen} />,
      features: (d: Metrics) => <Features d={d} onOpen={setOpen} />,
      retention: (d: Metrics) => <Retention d={d} />,
      segments: (d: Metrics) => <Segments d={d} onOpen={setOpen} />,
      devices: (d: Metrics) => <Devices d={d} onOpen={setOpen} />,
      acquisition: (d: Metrics) => <AcquisitionView d={d} />,
    }[t];
    return <Body data={data} render={view} />;
  };

  return (
    <>
      <h1>Metrics</h1>
      <Filters params={params} set={set} datesOnly={!numbers} />
      <Tabs
        label="Dashboards"
        current={tabs.indexOf(tab)}
        onChange={(i) => set("tab", i === 0 ? null : tabs[i])}
        tabs={tabs.map((t) => ({ key: t, label: TAB_LABELS[t], panel: t === tab ? panel(t) : null }))}
      />
      {open && <ListDialog metric={open.metric} label={open.label} q={q} onClose={() => setOpen(null)} />}
    </>
  );
}

function Body<T>({ data, render }: { data: ReturnType<typeof useQuery<T, ApiError>>; render: (d: T) => React.ReactNode }) {
  if (data.error)
    return (
      <Banner tone="error">
        {errorText(data.error)}{" "}
        <Button type="button" variant="link" onClick={() => data.refetch()}>
          Try again
        </Button>
      </Banner>
    );
  if (!data.data) return <Loading query={data} />;
  return <>{render(data.data)}</>;
}

function Filters({ params, set, datesOnly }: { params: URLSearchParams; set: (key: string, value: string | null) => void; datesOnly: boolean }) {
  const range = params.get("range") ?? "30d";
  return (
    <form className="metrics-filters" onSubmit={(e) => e.preventDefault()} aria-label="Filters">
      <label>
        Dates
        <select value={range} onChange={(e) => set("range", e.target.value === "30d" ? null : e.target.value)}>
          {RANGES.map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
          <option value="custom">Choose dates</option>
        </select>
      </label>
      {range === "custom" && (
        <>
          <label>
            From
            <input type="date" value={params.get("start") ?? ""} onChange={(e) => set("start", e.target.value)} />
          </label>
          <label>
            Until (not included)
            <input type="date" value={params.get("end") ?? ""} onChange={(e) => set("end", e.target.value)} />
          </label>
        </>
      )}
      {!datesOnly && (
        <>
          <Pick label="Customer group" name="group" options={GROUPS} params={params} set={set} />
          <Pick label="Opened Kartaa on" name="device" options={DEVICES} params={params} set={set} />
          <Pick label="Sells on" name="market" options={MARKETS} params={params} set={set} />
          <Pick label="Tips and offers" name="tips" options={TIPS} params={params} set={set} />
          <label>
            Signed up in
            <input type="month" value={params.get("cohort") ?? ""} onChange={(e) => set("cohort", e.target.value)} />
          </label>
          <label className="metrics-check">
            <input type="checkbox" checked={params.get("compare") !== "0"} onChange={(e) => set("compare", e.target.checked ? null : "0")} />
            Compare with the period before
          </label>
        </>
      )}
    </form>
  );
}

function Pick({ label, name, options, params, set }: { label: string; name: string; options: Record<string, string>; params: URLSearchParams; set: (key: string, value: string | null) => void }) {
  return (
    <label>
      {label}
      <select value={params.get(name) ?? ""} onChange={(e) => set(name, e.target.value)}>
        <option value="">Any</option>
        {Object.entries(options).map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
}

export function change(now: number, before: number | null | undefined): string | null {
  if (before === null || before === undefined) return null;
  if (before === 0) return now === 0 ? "No change" : "New this period";
  const pct = Math.round(((now - before) / before) * 100);
  return pct === 0 ? "No change" : `${pct > 0 ? "Up" : "Down"} ${Math.abs(pct)}%`;
}

const dateLabel = (d: string) => new Date(`${d}T00:00:00Z`).toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "UTC" });

function Overview({ d, onOpen }: { d: Metrics; onOpen: Open }) {
  const max = Math.max(1, ...d.daily.map((x) => x.businesses));
  const last = new Date(`${d.period.end}T00:00:00Z`);
  last.setUTCDate(last.getUTCDate() - 1);
  return (
    <>
      <p className="hint">
        {dateLabel(d.period.start)} to {dateLabel(iso(last))}
        {d.previous && `, compared with the ${d.daily.length} days before`}. {SOURCE.launch}
      </p>
      <ul className="metrics-kpis">
        {d.kpis.map((k) => (
          <li key={k.key}>
            <button type="button" onClick={() => onOpen({ metric: k.key as Metric, label: k.label })}>
              <span className="metrics-kpi-label">{k.label}</span>
              <span className="metrics-kpi-num">{k.count.toLocaleString("en-IN")}</span>
              {change(k.count, k.before) && <span className="metrics-kpi-change">{change(k.count, k.before)} (was {k.before?.toLocaleString("en-IN")})</span>}
              <span className="visually-hidden">Show the businesses</span>
            </button>
          </li>
        ))}
      </ul>
      <h2>Active businesses each day</h2>
      <svg className="metrics-bars" viewBox={`0 0 ${d.daily.length * 10} 100`} preserveAspectRatio="none" role="img" aria-label={`Active businesses each day, highest ${max}`}>
        {d.daily.map((x, i) => {
          const h = (x.businesses / max) * 100;
          return (
            <rect key={x.day} x={i * 10 + 1} y={100 - h} width={8} height={h}>
              <title>{`${dateLabel(x.day)}: ${x.businesses}`}</title>
            </rect>
          );
        })}
      </svg>
    </>
  );
}

/** A bar drawn with SVG attributes, not inline styles (the site's CSP allows no style attributes). */
function Bar({ pct }: { pct: number }) {
  return (
    <svg className="metrics-bar" viewBox="0 0 100 8" preserveAspectRatio="none" aria-hidden="true">
      <rect x={0} y={0} width={100} height={8} className="metrics-bar-bg" />
      <rect x={0} y={0} width={Math.max(0, Math.min(100, pct))} height={8} />
    </svg>
  );
}

function Funnel({ d, onOpen }: { d: Metrics; onOpen: (o: { metric: Metric; label: string }) => void }) {
  const top = d.funnel[0]?.people ?? 0;
  return (
    <>
      <p className="hint">People who signed up in these dates, and how far each got, ever. {SOURCE.launch}</p>
      <ol className="metrics-funnel">
        {d.funnel.map((s, i) => {
          const pct = top ? Math.round((s.people / top) * 100) : 0;
          const prev = i > 0 ? d.funnel[i - 1].people : null;
          return (
            <li key={s.key}>
              <button type="button" onClick={() => onOpen({ metric: `funnel.${s.key}` as Metric, label: s.label })}>
                <span className="metrics-step">{s.label}</span>
                <Bar pct={pct} />
                <span className="num">
                  {s.people.toLocaleString("en-IN")} <span className="hint">({pct}%{prev ? `, ${Math.round((s.people / prev) * 100)}% of the step before` : ""})</span>
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    </>
  );
}

function Devices({ d, onOpen }: { d: Metrics; onOpen: (o: { metric: Metric; label: string }) => void }) {
  const top = Math.max(1, ...d.devices.map((x) => x.people));
  return (
    <>
      <p className="hint">People who opened Kartaa each way in the months these dates touch. Someone who used two ways counts in both. {SOURCE.devices}</p>
      <ul className="metrics-funnel">
        {d.devices.map((x) => (
          <li key={x.channel}>
            <button type="button" onClick={() => onOpen({ metric: `device.${x.channel}` as Metric, label: DEVICES[x.channel] })}>
              <span className="metrics-step">{DEVICES[x.channel]}</span>
              <Bar pct={(x.people / top) * 100} />
              <span className="num">{x.people.toLocaleString("en-IN")}</span>
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

type Open = (o: { metric: Metric; label: string }) => void;

function Features({ d, onOpen }: { d: Metrics; onOpen: Open }) {
  const top = Math.max(1, ...d.features.map((f) => f.businesses));
  return (
    <>
      <p className="hint">Businesses that used each part of Kartaa in these dates. {SOURCE.launch}</p>
      <ul className="metrics-funnel">
        {d.features.map((f) => (
          <li key={f.key}>
            <button type="button" onClick={() => onOpen({ metric: `feature.${f.key}` as Metric, label: f.label })}>
              <span className="metrics-step">{f.label}</span>
              <Bar pct={(f.businesses / top) * 100} />
              <span className="num">
                {f.businesses.toLocaleString("en-IN")} {change(f.businesses, f.before) && <span className="hint">({change(f.businesses, f.before)})</span>}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

const monthLabel = (m: string) => new Date(`${m}-01T00:00:00Z`).toLocaleDateString("en-IN", { month: "short", year: "numeric", timeZone: "UTC" });
const heat = (pct: number | null) => (pct === null ? "" : `heat-${Math.min(10, Math.round(pct / 10))}`);

function Retention({ d }: { d: Metrics }) {
  const width = Math.max(1, ...d.retention.map((c) => c.active_pct.length));
  return (
    <>
      <p className="hint">
        People grouped by the month they signed up, and the share of them who used Kartaa in that month (month 0) and each month after. {SOURCE.launch}
      </p>
      <div className="tablewrap" tabIndex={0} role="region" aria-label="Retention by sign-up month">
        <table className="ltable metrics-cohorts">
          <thead>
            <tr>
              <th scope="col">Signed up</th>
              <th scope="col" className="r">
                People
              </th>
              {Array.from({ length: width }, (_, i) => (
                <th scope="col" className="r" key={i}>
                  Month {i}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {d.retention.map((c) => (
              <tr key={c.month}>
                <th scope="row">{monthLabel(c.month)}</th>
                <td className="r num">{c.people}</td>
                {Array.from({ length: width }, (_, i) => {
                  const v = c.people ? (c.active_pct[i] ?? null) : null;
                  return (
                    <td key={i} className={`r num ${heat(v)}`}>
                      {v === null ? "" : `${v}%`}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Segments({ d, onOpen }: { d: Metrics; onOpen: Open }) {
  return (
    <>
      <p className="hint">
        Customers to help or nudge, as of the end of these dates. Click a group to see who is in it. To reach them: a service email only when it is truly
        about their account or a due date. Tips and offers go only to people who agreed to them; messages inside Kartaa come later.
      </p>
      <ul className="metrics-kpis">
        {d.segments.map((x) => (
          <li key={x.key}>
            <button type="button" onClick={() => onOpen({ metric: `segment.${x.key}` as Metric, label: x.label })}>
              <span className="metrics-kpi-label">{x.label}</span>
              <span className="metrics-kpi-num">{x.count.toLocaleString("en-IN")}</span>
              <span className="metrics-kpi-change">{x.hint}</span>
              <span className="visually-hidden">Show the businesses</span>
            </button>
          </li>
        ))}
        <li>
          <button type="button" onClick={() => onOpen({ metric: "tips.agreed", label: "Agreed to tips and offers" })}>
            <span className="metrics-kpi-label">Agreed to tips and offers</span>
            <span className="metrics-kpi-num">{d.tips.agreed.toLocaleString("en-IN")}</span>
            <span className="metrics-kpi-change">
              {d.tips.by_source.map((x) => `${TIPS_SOURCES[x.key] ?? x.key}: ${x.count.toLocaleString("en-IN")}`).join(" · ")}
            </span>
            <span className="visually-hidden">Show the businesses</span>
          </button>
        </li>
      </ul>
    </>
  );
}

function Counts({ label, rows, name }: { label: string; rows: { key: string; count: number }[]; name: (k: string) => string }) {
  return (
    <div className="tablewrap" tabIndex={0} role="region" aria-label={label}>
      <table className="ltable">
        <thead>
          <tr>
            <th scope="col">{label}</th>
            <th scope="col" className="r">
              Visits
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 ? (
            <tr>
              <td colSpan={2}>None yet</td>
            </tr>
          ) : (
            rows.map((r) => (
              <tr key={r.key}>
                <td>{name(r.key)}</td>
                <td className="r num">{r.count.toLocaleString("en-IN")}</td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}

const PAGE_NAMES: Record<string, string> = { "/": "Front page", "/signup": "Sign-up", "/signin": "Sign-in", "/help": "Help", "/privacy": "Privacy", "/terms": "Terms" };

function AcquisitionView({ d }: { d: Metrics }) {
  const a = d.acquisition;
  return (
    <>
      <p className="hint">{SOURCE.acquisition}</p>
      <h2>Sign-ups by where they came from</h2>
      <div className="tablewrap" tabIndex={0} role="region" aria-label="Sign-ups by source">
        <table className="ltable">
          <thead>
            <tr>
              <th scope="col">Came from</th>
              <th scope="col" className="r">
                Signed up
              </th>
              <th scope="col" className="r">
                Added a business
              </th>
              <th scope="col" className="r">
                First invoice or upload
              </th>
            </tr>
          </thead>
          <tbody>
            {a.sources.length === 0 ? (
              <tr>
                <td colSpan={4}>No sign-ups in these dates</td>
              </tr>
            ) : (
              a.sources.map((x) => (
                <tr key={x.source}>
                  <td>{x.source}</td>
                  <td className="r num">{x.signed_up}</td>
                  <td className="r num">{x.added_business}</td>
                  <td className="r num">{x.reached_first_invoice_or_upload}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      <p>
        Sign-up codes sent: <strong className="num">{a.codes_sent.toLocaleString("en-IN")}</strong>
      </p>
      <h2>Website visits</h2>
      <div className="metrics-split">
        <Counts label="Page" rows={a.visits_by_page} name={(k) => PAGE_NAMES[k] ?? k} />
        <Counts label="Sent by" rows={a.visits_by_site} name={(k) => (k === "other" ? "Other sites (over 200 in a day)" : k || "No other site (typed in, bookmark)")} />
        <Counts label="Device" rows={a.visits_by_device} name={(k) => (k === "phone" ? "Phone" : "Computer")} />
      </div>
    </>
  );
}

function Support({ d }: { d: SupportMetrics }) {
  return (
    <>
      <p className="hint">Support requests by topic: opened and closed in these dates, open now, and how long our first reply took (median). Filters other than dates do not apply.</p>
      <div className="tablewrap" tabIndex={0} role="region" aria-label="Support requests by topic">
        <table className="ltable">
          <thead>
            <tr>
              <th scope="col">Topic</th>
              <th scope="col" className="r">
                Opened
              </th>
              <th scope="col" className="r">
                Closed
              </th>
              <th scope="col" className="r">
                Open now
              </th>
              <th scope="col" className="r">
                First reply (hours)
              </th>
            </tr>
          </thead>
          <tbody>
            {d.topics.length === 0 ? (
              <tr>
                <td colSpan={5}>No support requests yet</td>
              </tr>
            ) : (
              d.topics.map((t) => (
                <tr key={t.topic}>
                  <td>{t.label}</td>
                  <td className="r num">{t.opened}</td>
                  <td className="r num">{t.closed}</td>
                  <td className="r num">{t.open_now}</td>
                  <td className="r num">{t.median_hours_to_reply ?? "—"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}

function ListDialog({ metric, label, q, onClose }: { metric: Metric; label: string; q: Record<string, string | boolean>; onClose: () => void }) {
  const filters = Object.fromEntries(Object.entries(q).filter(([key]) => key !== "compare"));
  const list = useQuery<MetricList, ApiError>({
    queryKey: ["staff", "metrics", "list", metric, filters],
    queryFn: () => call(() => api.GET("/api/v1/staff/metrics/list", { params: { query: { ...filters, metric } } })),
    gcTime: 0, // holds emails for some roles: not kept once closed
  });
  const [copied, setCopied] = useState<"service" | "tips" | null>(null);
  const emails = list.data?.rows.map((r) => r.email).filter((e): e is string => !!e) ?? [];
  // Tips and offers may go only to people who agreed to them now (D-192), whatever list this is.
  const tipsEmails = list.data?.rows.filter((r) => r.tips).map((r) => r.email).filter((e): e is string => !!e) ?? [];
  return (
    <Dialog
      title={label}
      sub={list.data ? `${list.data.found.toLocaleString("en-IN")} in all${list.data.found > list.data.rows.length ? `, the ${list.data.rows.length} most recently active shown` : ""}` : undefined}
      onClose={onClose}
      footer={
        <>
          {emails.length > 0 && (
            <Button
              type="button"
              variant="secondary"
              onClick={async () => {
                await navigator.clipboard?.writeText(emails.join(", "));
                setCopied("service");
              }}
            >
              {copied === "service" ? "Copied" : "Copy emails for a service notice"}
            </Button>
          )}
          {tipsEmails.length > 0 && (
            <Button
              type="button"
              variant="secondary"
              onClick={async () => {
                await navigator.clipboard?.writeText(tipsEmails.join(", "));
                setCopied("tips");
              }}
            >
              {copied === "tips" ? "Copied" : `Copy emails for tips and offers (${tipsEmails.length} agreed)`}
            </Button>
          )}
          <Button type="button" onClick={onClose}>
            Close
          </Button>
        </>
      }
    >
      {list.error ? (
        <Banner tone="error">{errorText(list.error)}</Banner>
      ) : !list.data ? (
        <Loading query={list} />
      ) : list.data.rows.length === 0 ? (
        <p>No one here for these dates and filters.</p>
      ) : (
        <>
          {list.data.emails_shown && (
            <p className="hint">
              Emails are for service notices (a change to Kartaa, a due date, an account problem). Tips and offers go only to the people marked as agreed,
              with their own copy button. Opening this list is recorded.
            </p>
          )}
          <div className="tablewrap" tabIndex={0} role="region" aria-label={label}>
            <table className="ltable">
              <thead>
                <tr>
                  <th scope="col">Business</th>
                  <th scope="col">Signed up</th>
                  <th scope="col">Group</th>
                  <th scope="col">Opened on</th>
                  <th scope="col">Last active</th>
                  <th scope="col">Tips and offers</th>
                  {list.data.emails_shown && <th scope="col">Owner email</th>}
                </tr>
              </thead>
              <tbody>
                {list.data.rows.map((r, i) => (
                  <tr key={i}>
                    <td>{r.business_name ?? <span className="hint">No business yet</span>}</td>
                    <td>{dateLabel(r.signed_up)}</td>
                    <td>{GROUPS[r.group]}</td>
                    <td>{r.devices.map((x) => DEVICES[x]).join(", ") || "—"}</td>
                    <td>{r.last_active ? new Date(r.last_active).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—"}</td>
                    <td>{r.tips ? "Agreed" : "—"}</td>
                    {list.data.emails_shown && <td>{r.email ?? "—"}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Dialog>
  );
}
