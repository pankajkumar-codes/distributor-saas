import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { fakeApi } from "./fakeApi";

// Settings > Your data (issue #699): the owner prepares one ZIP of everything and downloads it.
const REFRESH = "/api/v1/auth/refresh";
const BUSINESSES = "/api/v1/me/businesses";
const LATEST = "GET /api/v1/b/b-1/data-exports/latest";
const START = "POST /api/v1/b/b-1/data-exports";
const businesses = (role: string, data_export: boolean) => ({
  status: 200,
  body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: "19ABCDE1234F1Z5", role }], features: { data_export } },
});
const ready = {
  status: 200,
  body: {
    status: "ready", job_id: "j-1", requested_at: "2026-12-14T10:00:00Z", finished_at: "2026-12-14T10:01:00Z",
    expires_at: "2026-12-21T10:01:00Z", size_bytes: 2048, pdfs_waiting: 2, url: "https://files.example/z.zip", error_code: null,
  },
};

let server: ReturnType<typeof fakeApi>;
beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
});
afterEach(() => vi.unstubAllGlobals());

function open(role: string, switchOn: boolean, path = "/b/b-1/settings/data") {
  server.reply(BUSINESSES, businesses(role, switchOn), businesses(role, switchOn), businesses(role, switchOn));
  window.history.replaceState(null, "", path);
  render(<App />);
}

describe("download all your data", () => {
  it("is not found while the switch is off", async () => {
    open("owner", false);
    expect(await screen.findByText(/The link may be wrong/)).toBeInTheDocument();
  });

  it("is not found for anyone but the owner", async () => {
    open("admin", true);
    expect(await screen.findByText(/The link may be wrong/)).toBeInTheDocument();
  });

  it("prepares the file, then says it is ready and how many PDFs are still to come", async () => {
    server.reply(LATEST, { status: 200, body: { status: "none" } }, ready, ready);
    server.reply(START, { status: 202, body: { job_id: "j-1" } });
    open("owner", true);
    fireEvent.click(await screen.findByRole("button", { name: "Prepare my data" }));
    expect(await screen.findByText(/Your file is ready \(2 KB\)/)).toBeInTheDocument();
    expect(screen.getByText(/2 invoice or note PDFs were still being made/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download ZIP" })).toBeInTheDocument();
    const posts = server.sent.filter((s) => s.method === "POST" && s.path === "/api/v1/b/b-1/data-exports");
    expect(posts).toHaveLength(1);
    expect(posts[0].headers.get("idempotency-key")).toBeTruthy();
  });

  it("is linked from Business setup for the owner only while the switch is on", async () => {
    open("owner", true, "/b/b-1/settings");
    expect(await screen.findByRole("link", { name: "Your data" })).toHaveAttribute("href", "/b/b-1/settings/data");
  });
});
