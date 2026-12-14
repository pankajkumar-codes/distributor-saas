// The landing page's one script (#685). It only moves the page: the three-step demo, the hero's tilt, and the two
// "Pause motion" boxes. No network calls, no storage, no cookies. Without it the page still reads in full: all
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
})();
