// The landing page's one script (#685). It moves the page: the three-step demo, the hero's tilt, and the two
// "Pause motion" boxes. Its one other job is to register the app's service worker, /sw.js (#805), so phone
// browsers offer to install Kartaa from this page too; the worker stores no business data. It also passes the
// campaign tags of the link that brought the visitor here (utm_source, utm_medium, utm_campaign) and the site that
// sent them (ref, its host name only) on to the Sign up links, so the sign-up can say where it came from
// (web/src/auth/cameFrom.ts). Its one network call counts the visit for the team's visit numbers (D-194): the page,
// the sending site's host name and nothing else, sent without cookies; the server adds the date and phone or computer.
// No storage, no cookies. Without it the page still reads in full: all
// three demo panels show one under the other, and the CSS-only pause still stops the animations.
(function () {
  "use strict";
  var root = document.documentElement;
  var still = window.matchMedia("(prefers-reduced-motion: reduce)");
  var pauses = Array.prototype.slice.call(document.querySelectorAll("[data-pause]"));
  var tabs = Array.prototype.slice.call(document.querySelectorAll(".demo-tab"));
  var panels = tabs.map(function (tab) { return document.getElementById(tab.getAttribute("aria-controls")); });
  var current = 0;
  var timer = null;
  var chosen = false; // the visitor picked a step: stop changing it for them

  function paused() { return pauses.some(function (box) { return box.checked; }); }

  function show(index) {
    current = index;
    tabs.forEach(function (tab, i) { tab.setAttribute("aria-pressed", i === index ? "true" : "false"); });
    panels.forEach(function (panel, i) { panel.hidden = i !== index; });
  }

  // The demo moves to the next step every 6 seconds until the visitor picks a step, pauses motion,
  // or has asked their device for less motion.
  function play() {
    window.clearInterval(timer);
    timer = null;
    var on = !chosen && !paused() && !still.matches && tabs.length > 0;
    root.classList.toggle("playing", on);
    if (on) timer = window.setInterval(function () { show((current + 1) % tabs.length); }, 6000);
  }

  if (tabs.length) {
    root.classList.add("js");
    tabs.forEach(function (tab, i) {
      tab.addEventListener("click", function () { chosen = true; show(i); play(); });
    });
    show(0);
  }

  pauses.forEach(function (box) {
    box.addEventListener("change", function () {
      pauses.forEach(function (other) { other.checked = box.checked; });
      root.classList.toggle("paused", box.checked);
      play();
    });
  });
  if (still.addEventListener) still.addEventListener("change", play);
  play();

  // The hero scene leans a few degrees toward the pointer. Mouse only, and not when motion is reduced or paused.
  var hero = document.getElementById("top");
  var scene = document.getElementById("scene");
  if (hero && scene) {
    hero.addEventListener("pointermove", function (event) {
      if (event.pointerType !== "mouse" || still.matches || paused()) return;
      var box = hero.getBoundingClientRect();
      var x = (event.clientX - box.left) / box.width - 0.5;
      var y = (event.clientY - box.top) / box.height - 0.5;
      scene.style.transform = "perspective(1400px) rotateX(" + (-y * 4).toFixed(1) + "deg) rotateY(" + (x * 6).toFixed(1) + "deg)";
    });
    hero.addEventListener("pointerleave", function () { scene.style.transform = ""; });
  }

  // Where the visitor came from, carried on the Sign up links' own query (never stored here).
  var keep = [];
  var here = new URLSearchParams(location.search);
  ["utm_source", "utm_medium", "utm_campaign"].forEach(function (key) {
    var value = here.get(key);
    if (value) keep.push([key, value.slice(0, 200)]);
  });
  var from = "";
  try { from = document.referrer ? new URL(document.referrer).hostname : ""; } catch (e) { from = ""; }
  if (from && from !== location.hostname) keep.push(["ref", from]);
  if (keep.length) {
    Array.prototype.slice.call(document.querySelectorAll("a[href]")).forEach(function (link) {
      if (link.pathname !== "/signup" || link.host !== location.host) return;
      var query = new URLSearchParams(link.search);
      keep.forEach(function (pair) { query.set(pair[0], pair[1]); });
      link.search = "?" + query.toString();
    });
  }

  // One count per page load (D-194). On www.<domain> the API is api.<domain>; elsewhere (the demo) it is this host.
  try {
    var api = /^www\./.test(location.hostname) ? location.protocol + "//api." + location.hostname.slice(4) : "";
    fetch(api + "/api/v1/auth/visit", {
      method: "POST", credentials: "omit", keepalive: true, headers: { "content-type": "text/plain" },
      body: JSON.stringify({ page: "/", referrer: from && from !== location.hostname ? from : "" })
    }).catch(function () {});
  } catch (e) { /* statistics only */ }

  // #805: the same worker the app registers (web/src/pwa.ts). Without it the page works the same.
  if ("serviceWorker" in navigator && location.protocol === "https:") {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js", { scope: "/", updateViaCache: "none" }).catch(function () {});
    });
  }
})();
