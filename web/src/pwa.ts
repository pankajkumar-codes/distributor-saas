// Registers /sw.js (web/public/sw.js, #805), which lets phone browsers offer to install Kartaa as an app and shows
// a plain offline page. The worker stores no business data; see the file itself.
//
// Not registered in development (Vite serves no sw.js), and not inside the Android app (Capacitor's WebView serves
// the packed files itself, D-132). `updateViaCache: "none"` makes the browser check the server for a new sw.js on
// every visit rather than trusting its HTTP cache.
type Env = { prod: boolean; hasServiceWorker: boolean; inAndroidApp: boolean };

export function shouldRegister(env: Env): boolean {
  return env.prod && env.hasServiceWorker && !env.inAndroidApp;
}

export function registerServiceWorker(): void {
  const env: Env = {
    prod: import.meta.env.PROD,
    hasServiceWorker: typeof navigator !== "undefined" && "serviceWorker" in navigator,
    inAndroidApp: typeof window !== "undefined" && "Capacitor" in window,
  };
  if (!shouldRegister(env)) return;
  const register = () => {
    navigator.serviceWorker.register("/sw.js", { scope: "/", updateViaCache: "none" }).catch(() => {
      // No worker means no install offer and no offline page; the app itself works the same.
    });
  };
  if (document.readyState === "complete") register();
  else window.addEventListener("load", register, { once: true });
}
