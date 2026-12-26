import { useQuery } from "@tanstack/react-query";

import { api, call } from "../api/client";
import { errorText, type ApiError } from "../api/errors";
import type { components } from "../api/schema";
import { Banner } from "../kit/Banner";
import { Button } from "../kit/Button";
import { Loading } from "../kit/Loading";

type Usage = components["schemas"]["Usage"];
type Month = components["schemas"]["UsageMonth"];
type Count = components["schemas"]["UsageCount"];

const WAYS: [string, string][] = [
  ["computer_browser", "Computer browser"],
  ["phone_browser", "Phone browser"],
  ["installed", "Installed app"],
  ["android_app", "Android app"],
  ["2+", "Used 2 or more ways"],
];
const DEVICES: [string, string][] = [
  ["android", "Android"],
  ["ios", "iPhone or iPad"],
  ["windows", "Windows"],
  ["mac", "Mac"],
  ["other", "Other"],
];

export const monthShort = (m: string) => new Date(`${m}-01T00:00:00Z`).toLocaleDateString("en-IN", { month: "short", year: "numeric", timeZone: "UTC" });

const count = (list: Count[], bucket: string) => list.find((c) => c.bucket === bucket)?.people ?? 0;

function CountsTable({ label, columns, months, pick }: { label: string; columns: [string, string][]; months: Month[]; pick: (m: Month) => Count[] }) {
  return (
    <div className="tablewrap" tabIndex={0} role="region" aria-label={label}>
      <table className="ltable">
        <thead>
          <tr>
            <th scope="col">Month</th>
            <th scope="col" className="r">
              People
            </th>
            {columns.map(([key, name]) => (
              <th scope="col" className="r" key={key}>
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {months.map((m) => (
            <tr key={m.month}>
              <th scope="row">{monthShort(m.month)}</th>
              <td className="r num">{m.people}</td>
              {columns.map(([key]) => (
                <td className="r num" key={key}>
                  {count(pick(m), key)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * How customers open Kartaa (#825, D-184): different people per month by way of opening and by kind of device, and
 * how many used more than one way. Counts only, from GET /api/v1/staff/usage (the 'numbers' area).
 */
export function UsageSection() {
  const usage = useQuery<Usage, ApiError>({ queryKey: ["staff", "usage"], queryFn: () => call(() => api.GET("/api/v1/staff/usage")) });
  return (
    <section className="card" aria-labelledby="usage">
      <h2 id="usage">How customers open Kartaa</h2>
      <p className="hint">
        Different people each month, by how they opened Kartaa and on what kind of device. Someone who used two ways or two devices counts under
        each, so a row can add up to more than People. "Installed app" is Kartaa added to the home screen from the browser.
      </p>
      {usage.error ? (
        <Banner tone="error">
          {errorText(usage.error)}{" "}
          <Button type="button" variant="link" onClick={() => usage.refetch()}>
            Try again
          </Button>
        </Banner>
      ) : !usage.data ? (
        <Loading query={usage} />
      ) : usage.data.months.length === 0 ? (
        <p>No counts yet. They start from the first time a customer opens Kartaa after the update that records them.</p>
      ) : (
        <>
          <h3>How they opened it</h3>
          <CountsTable label="How they opened it" columns={WAYS} months={usage.data.months} pick={(m) => [...m.channels, ...m.ways]} />
          <h3>Kind of device</h3>
          <CountsTable label="Kind of device" columns={DEVICES} months={usage.data.months} pick={(m) => m.devices} />
        </>
      )}
    </section>
  );
}
