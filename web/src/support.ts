/**
 * The support contact shown inside the app (#615). It is the same value as the landing page's: `support_contact` in
 * landing/site.config.json, read when the app is built (vite.config.ts defines __SUPPORT_CONTACT__), so it changes in
 * one place. A value starting with TODO, or an empty one, means it is not decided yet.
 */
declare const __SUPPORT_CONTACT__: string;

export type SupportContact = { kind: "email"; address: string } | { kind: "link"; href: string } | { kind: "text"; text: string } | { kind: "unset" };

export function supportContact(value: string = typeof __SUPPORT_CONTACT__ === "string" ? __SUPPORT_CONTACT__ : ""): SupportContact {
  const v = value.trim();
  if (!v || /^TODO\b/i.test(v)) return { kind: "unset" };
  if (/^https:\/\/\S+$/.test(v)) return { kind: "link", href: v };
  if (/^[^\s@<>"]+@[^\s@<>"]+\.[^\s@<>"]+$/.test(v)) return { kind: "email", address: v };
  return { kind: "text", text: v };
}
