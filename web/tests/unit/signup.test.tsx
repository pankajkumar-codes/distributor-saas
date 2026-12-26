import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { tokenStore } from "../../src/auth/tokenStore";
import { OPERATOR } from "../../src/screens/legal/legalContent";
import { fakeApi, type Reply, type Sent } from "./fakeApi";

const EMAIL = "owner@vashi.example";
const PASSWORD = "Seven-Lamps-42!";

let sent: Sent[];
let reply: (path: string, ...answers: Reply[]) => void;

beforeEach(() => {
  resetSessionForTests();
  window.history.replaceState(null, "", "/signup");
  ({ sent, reply } = fakeApi());
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

const SIGNUP = "/api/v1/auth/signup";
const REFRESH = "/api/v1/auth/refresh";
const VERIFY = "/api/v1/auth/signup/verify";
const VISIT = "/api/v1/auth/visit";
const POLICY = "/api/v1/auth/password-policy";
const RULES = {
  min_length: 10,
  max_length: 99,
  specials: "!@#$",
  rules: [
    { id: "length", label: "At least 10 characters" },
    { id: "upper", label: "An uppercase letter (A to Z)" },
    { id: "lower", label: "A lowercase letter (a to z)" },
    { id: "digit", label: "A digit (0 to 9)" },
    { id: "special", label: "A special character: !@#$" },
  ],
};
const STATES = "/api/v1/refdata/state-codes"; // the onboarding screen loads its state picker
const VERIFIED = { status: 200, body: { access_token: "tok-1", expires_in: 3600, user: { id: "u1", email: EMAIL } } };

const agree = () => fireEvent.click(screen.getByRole("checkbox", { name: /I agree to the Terms of use/ }));
const TIPS = /Email me GST tips/;
const typeEmail = () => fireEvent.change(screen.getByLabelText("Email"), { target: { value: EMAIL } });

async function stepOne(password = PASSWORD) {
  reply(SIGNUP, { status: 202, body: { status: "code_sent" } });
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: EMAIL } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: password } });
  agree();
  fireEvent.click(screen.getByRole("button", { name: "Email me a code" }));
  await screen.findByRole("heading", { name: "Check your email" });
}

async function enterCode(code = "123456") {
  fireEvent.paste(screen.getByLabelText("Digit 1 of 6"), { clipboardData: { getData: () => code } });
  fireEvent.click(screen.getByRole("button", { name: "Create account" }));
  await act(async () => {});
}

describe("sign-up", () => {
  it("counts one visit to the page, without cookies, naming only the page and the sending site", async () => {
    render(<App />);
    await screen.findByLabelText("Email");
    const visits = sent.filter((s) => s.path === VISIT);
    expect(visits).toHaveLength(1);
    expect(visits[0].request.credentials).toBe("omit");
    expect(visits[0].body).toEqual({ page: "/signup", referrer: "" });
  });

  it("carries the campaign tags and the sending site through both steps and sends them once with the sign-up", async () => {
    window.history.replaceState(null, "", "/signup?start=gst&utm_source=google&utm_medium=cpc&utm_campaign=diwali&ref=t.co");
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    render(<App />);
    await stepOne();
    expect(window.location.pathname + window.location.search).toBe(
      "/signup?start=gst&utm_source=google&utm_medium=cpc&utm_campaign=diwali&ref=t.co",
    );
    reply(VERIFY, VERIFIED);
    reply(STATES, { status: 200, body: [] });
    await enterCode();
    expect(sent.find((s) => s.path === VERIFY)?.body?.came_from).toEqual({
      source: "google", medium: "cpc", campaign: "diwali", referrer: "t.co", start: "gst",
    });
    await waitFor(() => expect(window.location.pathname + window.location.search).toBe("/onboarding/business?start=gst"));
    expect(setItem).not.toHaveBeenCalled();
  });

  it("carries the free-summary start from the landing page through both steps to setup, in the URL only (#624)", async () => {
    window.history.replaceState(null, "", "/signup?start=marketplace");
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    render(<App />);
    await stepOne();
    expect(window.location.pathname + window.location.search).toBe("/signup?start=marketplace");
    reply(VERIFY, VERIFIED);
    reply(STATES, { status: 200, body: [] });
    await enterCode();
    await waitFor(() => expect(window.location.pathname + window.location.search).toBe("/onboarding/business?start=marketplace"));
    expect(setItem).not.toHaveBeenCalled();
  });

  it("keeps the email out of the URL and storage, and lands on onboarding with the token in memory", async () => {
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    render(<App />);
    await stepOne();

    expect(window.location.pathname).toBe("/signup");
    expect(window.location.search).toBe("");
    expect(window.location.href).not.toContain("vashi");
    expect(window.history.state.usr.email).toBe(EMAIL);
    expect(screen.queryByLabelText("Password")).toBeNull(); // still in memory, not asked again

    reply(VERIFY, VERIFIED);
    await enterCode();
    await screen.findByRole("heading", { name: "Your business and GST" });

    expect(sent.map((s) => s.path).filter((p) => p !== REFRESH && p !== STATES && p !== POLICY && p !== VISIT)).toEqual([SIGNUP, VERIFY]);
    expect(sent.find((s) => s.path === VERIFY)?.body).toEqual({ email: EMAIL, code: "123456", password: PASSWORD, terms_version: OPERATOR.version, tips: false, came_from: {} });
    expect(tokenStore.get()).toBe("tok-1");
    expect(window.location.pathname).toBe("/onboarding/business");
    expect(JSON.stringify(window.history.state)).not.toContain(EMAIL);
    expect(setItem).not.toHaveBeenCalled();
    expect(localStorage.length + sessionStorage.length).toBe(0);
  });

  it("asks for the password again after a reload, then finishes [RM41-12]", async () => {
    const first = render(<App />);
    await stepOne();
    first.unmount(); // a reload: history.state survives, component memory doesn't

    render(<App />);
    await screen.findByRole("heading", { name: "Check your email" });
    expect(screen.getByText(/Enter your password again/)).toBeInTheDocument();
    expect(screen.getByText(EMAIL)).toBeInTheDocument();

    await enterCode();
    expect(screen.getByText("Enter your password.")).toBeInTheDocument();
    expect(sent.filter((s) => s.path === VERIFY)).toHaveLength(0);

    reply(VERIFY, VERIFIED);
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: PASSWORD } });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    await screen.findByRole("heading", { name: "Your business and GST" });
    expect(sent.filter((s) => s.path === VERIFY).at(-1)?.body?.password).toBe(PASSWORD);
  });

  it("goes back to step 1 on a reload with no email in history", async () => {
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Create your account" })).toBeInTheDocument();
  });

  it("shows a weak password's fix inline, under a password field on the code step", async () => {
    render(<App />);
    await stepOne("Password-123!");
    reply(VERIFY, {
      status: 422,
      body: { error: { code: "password_weak", message: "weak", field: "password", fix: "That password is too common. Choose another." } },
    });
    await enterCode();

    const field = await screen.findByLabelText("Password");
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(field).toHaveAccessibleDescription("That password is too common. Choose another.");
  });

  it("shows a refused code under the code boxes", async () => {
    render(<App />);
    await stepOne();
    reply(VERIFY, { status: 400, body: { error: { code: "code_not_accepted", message: "no" } } });
    await enterCode("000000");
    expect(await screen.findByText(/code didn't work/)).toBeInTheDocument();
    expect(screen.getByLabelText("Digit 1 of 6")).toHaveAttribute("aria-invalid", "true");
  });

  it("shows an invalid email inline and a rate limit as minutes", async () => {
    render(<App />);
    reply(SIGNUP, { status: 422, body: { error: { code: "email_invalid", message: "bad", field: "email" } } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "asha@shop..example" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: PASSWORD } });
    agree();
    fireEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    expect(await screen.findByLabelText("Email")).toHaveAccessibleDescription(/valid email address/);

    reply(SIGNUP, { status: 429, body: { error: { code: "rate_limited", message: "" } }, headers: { "Retry-After": "90" } });
    fireEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many tries. Try again in 2 minutes.");
  });

  it("drops an old code error when a resend is refused (stale error fix)", async () => {
    render(<App />);
    await stepOne();
    reply(VERIFY, { status: 400, body: { error: { code: "code_not_accepted", message: "no" } } });
    await enterCode("000000");
    expect(await screen.findByText(/code didn't work/)).toBeInTheDocument();

    reply(SIGNUP, { status: 429, body: { error: { code: "rate_limited", message: "" } }, headers: { "Retry-After": "300" } });
    fireEvent.click(screen.getByRole("button", { name: "Send a new code" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many tries. Try again in 5 minutes.");
    expect(screen.queryByText(/code didn't work/)).toBeNull();
  });

  it("lists the server's rules, ticks them as the person types and keeps the button off until they pass", async () => {
    reply(POLICY, { status: 200, body: RULES });
    render(<App />);
    expect(await screen.findByText("An uppercase letter (A to Z)")).toBeInTheDocument();
    const send = screen.getByRole("button", { name: "Email me a code" });
    const password = screen.getByLabelText("Password");
    expect(send).toBeDisabled();
    typeEmail();
    agree();
    for (const weak of ["Short1!", "alllowercase-123!", "ALLUPPERCASE-123!", "NoDigitsHere-!!", "NoSpecial12345", "Seven-Lamps-42?"]) {
      fireEvent.change(password, { target: { value: weak } }); // "?" is not in this policy's special characters
      expect(send).toBeDisabled();
    }
    fireEvent.change(password, { target: { value: "Seven-Lamps-42!" } });
    expect(send).toBeEnabled();
    expect(screen.getAllByText("(done)").length).toBe(5);
  });

  it("takes the rules from the policy it is given, not from a copy: a longer minimum changes the check", async () => {
    reply(POLICY, { status: 200, body: { ...RULES, min_length: 16, rules: [{ id: "length", label: "At least 16 characters" }] } });
    render(<App />);
    await screen.findByText("At least 16 characters");
    typeEmail();
    agree();
    const send = screen.getByRole("button", { name: "Email me a code" });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "Seven-Lamps-42!" } }); // 15
    expect(send).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "Seven-Lamps-42!!" } });
    expect(send).toBeEnabled();
  });

  it("never blocks on a rule it does not know, and does not block when the list cannot be loaded", async () => {
    reply(POLICY, { status: 200, body: { ...RULES, rules: [...RULES.rules, { id: "no_repeats", label: "No letter three times in a row" }] } });
    render(<App />);
    await screen.findByText("No letter three times in a row");
    typeEmail();
    agree();
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "Seven-Lamps-42!" } });
    expect(screen.getByRole("button", { name: "Email me a code" })).toBeEnabled(); // the server decides that rule
  });

  it("sends the password with the request and shows the server's refusal under the field", async () => {
    reply(POLICY, { status: 200, body: RULES });
    render(<App />);
    await screen.findByText("An uppercase letter (A to Z)");
    reply(SIGNUP, {
      status: 422,
      body: { error: { code: "password_weak", message: "weak", field: "password", fix: "This password is too common. Choose one that is harder to guess.", unmet: ["common"] } },
    });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: EMAIL } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "Password-123!" } });
    agree();
    fireEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    expect(await screen.findByText("This password is too common. Choose one that is harder to guess.")).toBeInTheDocument();
    expect(sent.find((x) => x.path === SIGNUP)?.body).toEqual({ email: EMAIL, password: "Password-123!" });
  });

  it("sends a new code and restarts the countdown", async () => {
    render(<App />);
    await stepOne();
    reply(SIGNUP, { status: 202, body: { status: "code_sent" } });
    fireEvent.click(screen.getByRole("button", { name: "Send a new code" }));
    expect(await screen.findByText(/We sent a new code/)).toBeInTheDocument();
    expect(sent.filter((s) => s.path === SIGNUP)).toHaveLength(2);
    expect(screen.getByText(/Code expires in (10:00|9:5\d)/)).toBeInTheDocument();
  });
  it("gives up on a code request that gets no answer, says so, and lets the button be pressed again", async () => {
    const real = AbortSignal.timeout.bind(AbortSignal);
    const spy = vi.spyOn(AbortSignal, "timeout").mockImplementation(() => real(30));
    onTestFinished(() => spy.mockRestore());
    vi.stubGlobal(
      "fetch",
      vi.fn((input: Request, init?: RequestInit) =>
        new URL(input.url).pathname === REFRESH
          ? Promise.resolve(new Response(null, { status: 401 }))
          : new Promise<Response>((_, reject) => init?.signal?.addEventListener("abort", () => reject(init.signal?.reason))),
      ),
    );
    render(<App />);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: EMAIL } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: PASSWORD } });
    agree();
    const button = screen.getByRole("button", { name: "Email me a code" });
    fireEvent.click(button);
    await waitFor(() => expect(button).toBeDisabled());
    expect(await screen.findByText("The server is taking too long to answer. Try again in a moment.")).toBeInTheDocument();
    expect(button).toBeEnabled();
  });

  it("tells the person what to do when the code check gets no answer, instead of 'try again'", async () => {
    render(<App />);
    await stepOne();
    const real = AbortSignal.timeout.bind(AbortSignal);
    const spy = vi.spyOn(AbortSignal, "timeout").mockImplementation(() => real(30));
    onTestFinished(() => spy.mockRestore());
    const fetchMock = vi.fn(
      (_input: Request, init?: RequestInit) =>
        new Promise<Response>((_, reject) => init?.signal?.addEventListener("abort", () => reject(init.signal?.reason))),
    );
    vi.stubGlobal("fetch", fetchMock);
    await enterCode();
    expect(await screen.findByText(/send a new code and try again/)).toBeInTheDocument();
    expect(screen.queryByText(/couldn't reach the server/)).not.toBeInTheDocument();
  });

  it("a refresh that hangs on load shows the plain message and a manual retry, and is not retried by itself", async () => {
    window.history.replaceState(null, "", "/onboarding/business");
    const real = AbortSignal.timeout.bind(AbortSignal);
    const spy = vi.spyOn(AbortSignal, "timeout").mockImplementation(() => real(30));
    onTestFinished(() => spy.mockRestore());
    const fetchMock = vi.fn(
      (_input: Request, init?: RequestInit) =>
        new Promise<Response>((_, reject) => init?.signal?.addEventListener("abort", () => reject(init.signal?.reason))),
    );
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    expect(await screen.findByText("The server is taking too long to answer. Try again in a moment.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
    await new Promise((r) => setTimeout(r, 150)); // no automatic second attempt with the same cookie
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("keeps a caller's own abort signal working alongside the time limit", async () => {
    const { withAuthTimeout } = await import("../../src/api/timeout");
    const own = new AbortController();
    const joined = withAuthTimeout(own.signal);
    expect(joined.aborted).toBe(false);
    own.abort();
    expect(joined.aborted).toBe(true);
  });

  it("joins the caller's signal and the limit in a browser without AbortSignal.any", async () => {
    const { withAuthTimeout } = await import("../../src/api/timeout");
    const original = (AbortSignal as { any?: unknown }).any;
    Object.defineProperty(AbortSignal, "any", { value: undefined, configurable: true });
    onTestFinished(() => {
      Object.defineProperty(AbortSignal, "any", { value: original, configurable: true });
    });
    const own = new AbortController();
    const joined = withAuthTimeout(own.signal);
    expect(joined.aborted).toBe(false);
    own.abort();
    expect(joined.aborted).toBe(true);
    const real = AbortSignal.timeout.bind(AbortSignal);
    const spy = vi.spyOn(AbortSignal, "timeout").mockImplementation(() => real(20));
    onTestFinished(() => spy.mockRestore());
    const second = withAuthTimeout(new AbortController().signal);
    await new Promise((r) => setTimeout(r, 80));
    expect(second.aborted).toBe(true);
  });

  it("keeps the button grey until email, password and the terms are done, and says what is missing; tips never matters (#833)", async () => {
    reply(POLICY, { status: 200, body: RULES });
    render(<App />);
    await screen.findByText("An uppercase letter (A to Z)");
    const [tips, terms] = screen.getAllByRole("checkbox");
    expect(tips).toHaveAccessibleName(/Email me GST tips, new features and offers\. Optional/);
    expect(terms).toHaveAccessibleName("I agree to the Terms of use and Privacy policy.");
    expect(tips).not.toBeChecked();
    expect(terms).not.toBeChecked();
    const button = screen.getByRole("button", { name: "Email me a code" });
    const says = (text: string) => {
      expect(button).toBeDisabled();
      expect(screen.getByText(text)).toHaveAttribute("role", "status");
    };
    says("Still needed: a valid email, a strong password and “I agree”.");
    fireEvent.click(tips);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "owner@vashi" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: PASSWORD } });
    says("Still needed: a valid email and “I agree”.");
    typeEmail();
    says("Still needed: “I agree”.");
    fireEvent.submit(button.closest("form")!); // Enter can't get round it
    expect(sent.filter((s) => s.path === SIGNUP)).toHaveLength(0);

    fireEvent.click(terms);
    fireEvent.click(tips); // unticked again: still fine
    expect(button).toBeEnabled();
    expect(screen.queryByText(/Still needed/)).toBeNull();
    fireEvent.click(terms);
    says("Still needed: “I agree”.");
    fireEvent.click(terms);
    reply(SIGNUP, { status: 202, body: { status: "code_sent" } });
    fireEvent.click(button);
    await screen.findByRole("heading", { name: "Check your email" });
    expect(sent.filter((s) => s.path === SIGNUP)).toHaveLength(1);
  });

  it("counts an email and password the browser filled in by itself (#833)", async () => {
    render(<App />);
    // The browser's own setter: the box shows the value and React hears nothing.
    const fill = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    fill.call(screen.getByLabelText("Email"), EMAIL);
    fill.call(screen.getByLabelText("Password"), PASSWORD);
    agree();
    expect(screen.getByLabelText("Email")).toHaveValue(EMAIL);
    expect(screen.getByRole("button", { name: "Email me a code" })).toBeEnabled();
    reply(SIGNUP, { status: 202, body: { status: "code_sent" } });
    fireEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    await screen.findByRole("heading", { name: "Check your email" });
    expect(sent.find((s) => s.path === SIGNUP)?.body).toEqual({ email: EMAIL, password: PASSWORD });
  });

  it("carries both answers through a reload to the account it makes, and back to step 1 (#833)", async () => {
    const first = render(<App />);
    fireEvent.click(screen.getByRole("checkbox", { name: TIPS }));
    await stepOne();
    first.unmount();
    render(<App />);
    fireEvent.change(await screen.findByLabelText("Password"), { target: { value: PASSWORD } });
    reply(VERIFY, { status: 400, body: { error: { code: "code_not_accepted", message: "no" } } });
    await enterCode();
    expect(sent.find((s) => s.path === VERIFY)?.body).toMatchObject({ terms_version: OPERATOR.version, tips: true });
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByRole("checkbox", { name: TIPS })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /I agree/ })).toBeChecked();
  });

  it("says where the code is in the local demo build only", async () => {
    vi.stubEnv("VITE_DEMO", "1");
    const view = render(<App />);
    expect(screen.getByText(/Local demo: no email is sent/)).toBeInTheDocument();
    view.unmount();
    vi.stubEnv("VITE_DEMO", "");
    render(<App />);
    expect(screen.queryByText(/Local demo/)).not.toBeInTheDocument();
  });

  it("shows plain words, not a generic failure, when the code step is refused", async () => {
    render(<App />);
    await stepOne();
    reply(VERIFY, { status: 401, body: { error: { code: "session_invalid", message: "x" } } });
    await enterCode();
    expect(await screen.findByText("Your session has ended. Sign in again.")).toBeInTheDocument();
  });

  it("explains a refused page address in the local demo only", async () => {
    vi.stubEnv("VITE_DEMO", "1");
    render(<App />);
    await stepOne();
    reply(VERIFY, { status: 401, body: { error: { code: "session_invalid", message: "x" } } });
    await enterCode();
    expect(await screen.findByText(/did not accept the address this page is open at/)).toBeInTheDocument();
  });
});

it("shows the not-found page for an unknown path", async () => {
  window.history.replaceState(null, "", "/nope");
  render(<App />);
  expect(await screen.findByRole("heading", { name: "We couldn't find that page" })).toBeInTheDocument();
});
