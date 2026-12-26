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
import { StaffPage } from "./staff";

type Metrics = components["schemas"]["Metrics"];
type MetricList = components["schemas"]["MetricList"];
type Metric = MetricList["metric"];
type Group = components["schemas"]["ListRow"]["group"];
type Device = components["schemas"]["DeviceCount"]["channel"];

/** The team metrics dashboards (D-194). Filters live in the address, so a view can be shared with a teammate. */
export function MetricsPage() {
  return <StaffPage area="numbers">{() => <Dashboards />}</StaffPage>;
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
const RANGES: [string, string, number][] = [
  ["7d", "Last 7 days", 7],
  ["30d", "Last 30 days", 30],
  ["90d", "Last 90 days", 90],
  ["12m", "Last 12 months", 365],
];
const TABS = ["overview", "funnel", "devices"] as const;
type Tab = (typeof TABS)[number];

const SOURCE = {
  launch: "From records kept since launch, so past months show too.",
  devices: "Ways of opening Kartaa are recorded from 26 December 2026.",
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
  q.compare = params.get("compare") !== "0";
  return q;
}

function Dashboards() {
  const [params, setParams] = useSearchParams();
  const [open, setOpen] = useState<{ metric: Metric; label: string } | null>(null);
  const q = queryFrom(params);
  const tab = (TABS as readonly string[]).includes(params.get("tab") ?? "") ? (params.get("tab") as Tab) : "overview";
  const set = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value === null || value === "") next.delete(key);
    else next.set(key, value);
    setParams(next, { replace: true });
  };
  const data = useQuery<Metrics, ApiError>({
    queryKey: ["staff", "metrics", q],
    queryFn: () => call(() => api.GET("/api/v1/staff/metrics", { params: { query: q } })),
  });

  return (
    <>
      <h1>Metrics</h1>
      <Filters params={params} set={set} />
      <Tabs
        label="Dashboards"
        current={TABS.indexOf(tab)}
        onChange={(i) => set("tab", i === 0 ? null : TABS[i])}
        tabs={[
          { label: "Overview", panel: <Body data={data} render={(d) => <Overview d={d} onOpen={setOpen} />} /> },
          { label: "Sign-up to filing", panel: <Body data={data} render={(d) => <Funnel d={d} onOpen={setOpen} />} /> },
          { label: "Devices", panel: <Body data={data} render={(d) => <Devices d={d} onOpen={setOpen} />} /> },
        ]}
      />
      {open && <ListDialog metric={open.metric} label={open.label} q={q} onClose={() => setOpen(null)} />}
    </>
  );
}

function Body({ data, render }: { data: ReturnType<typeof useQuery<Metrics, ApiError>>; render: (d: Metrics) => React.ReactNode }) {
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

function Filters({ params, set }: { params: URLSearchParams; set: (key: string, value: string | null) => void }) {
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
      <Pick label="Customer group" name="group" options={GROUPS} params={params} set={set} />
      <Pick label="Opened Kartaa on" name="device" options={DEVICES} params={params} set={set} />
      <Pick label="Sells on" name="market" options={MARKETS} params={params} set={set} />
      <label>
        Signed up in
        <input type="month" value={params.get("cohort") ?? ""} onChange={(e) => set("cohort", e.target.value)} />
      </label>
      <label className="metrics-check">
        <input type="checkbox" checked={params.get("compare") !== "0"} onChange={(e) => set("compare", e.target.checked ? null : "0")} />
        Compare with the period before
      </label>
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

function Overview({ d, onOpen }: { d: Metrics; onOpen: (o: { metric: Metric; label: string }) => void }) {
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

function ListDialog({ metric, label, q, onClose }: { metric: Metric; label: string; q: Record<string, string | boolean>; onClose: () => void }) {
  const filters = Object.fromEntries(Object.entries(q).filter(([key]) => key !== "compare"));
  const list = useQuery<MetricList, ApiError>({
    queryKey: ["staff", "metrics", "list", metric, filters],
    queryFn: () => call(() => api.GET("/api/v1/staff/metrics/list", { params: { query: { ...filters, metric } } })),
    gcTime: 0, // holds emails for some roles: not kept once closed
  });
  const [copied, setCopied] = useState(false);
  const emails = list.data?.rows.map((r) => r.email).filter((e): e is string => !!e) ?? [];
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
                setCopied(true);
              }}
            >
              {copied ? "Copied" : "Copy emails for a service notice"}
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
              Emails are for service notices only (a change to Kartaa, a due date, an account problem). These customers have not agreed to promotional
              email. Opening this list is recorded.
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
                  {list.data.emails_shown && <th scope="col">Owner email</th>}
                </tr>
              </thead>
              <tbody>
                {list.data.rows.map((r, i) => (
                  <tr key={i}>
                    <th scope="row">{r.business_name ?? <span className="hint">No business yet</span>}</th>
                    <td>{dateLabel(r.signed_up)}</td>
                    <td>{GROUPS[r.group]}</td>
                    <td>{r.devices.map((x) => DEVICES[x]).join(", ") || "—"}</td>
                    <td>{r.last_active ? new Date(r.last_active).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—"}</td>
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
