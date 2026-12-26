// How the web app is running, sent with each refresh as `?via=` for the monthly usage counts (#808, D-184):
// "android_app" inside the Android app (Capacitor, D-132), "installed" when opened from an icon installed from the
// browser (#805; display-mode standalone, or Safari's navigator.standalone on iPhone), otherwise "browser". The server
// adds the kind of device from the User-Agent and keeps only those groups, once per person per month.
export type Via = "browser" | "installed" | "android_app";

type Env = { inAndroidApp: boolean; standalone: boolean };

export function viaFor(env: Env): Via {
  if (env.inAndroidApp) return "android_app";
  return env.standalone ? "installed" : "browser";
}

export function currentVia(): Via {
  if (typeof window === "undefined") return "browser";
  const standalone =
    (typeof window.matchMedia === "function" &&
      (window.matchMedia("(display-mode: standalone)").matches || window.matchMedia("(display-mode: fullscreen)").matches)) ||
    (navigator as Navigator & { standalone?: boolean }).standalone === true;
  return viaFor({ inAndroidApp: "Capacitor" in window, standalone });
}
