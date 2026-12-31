// Two small behaviours. The page reads in full without them.

// 1. Filter the judge-failure schedule by the stage of the eval pipeline.
(function () {
  var bar = document.querySelector("[data-filter-for]");
  if (!bar) return;
  var table = document.getElementById(bar.getAttribute("data-filter-for"));
  var rows = Array.prototype.slice.call(table.querySelectorAll("tbody tr[data-stage]"));
  var status = document.getElementById(bar.getAttribute("data-status"));
  var buttons = Array.prototype.slice.call(bar.querySelectorAll("button"));
  bar.hidden = false;

  function apply(stage) {
    var shown = 0;
    rows.forEach(function (r) {
      var on = stage === "all" || r.getAttribute("data-stage") === stage;
      r.hidden = !on;
      if (on) shown++;
    });
    buttons.forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.getAttribute("data-stage") === stage));
    });
    if (status) {
      status.textContent = stage === "all"
        ? "Showing all " + rows.length + " failure modes."
        : "Showing " + shown + " of " + rows.length + " failure modes.";
    }
  }
  buttons.forEach(function (b) {
    b.addEventListener("click", function () { apply(b.getAttribute("data-stage")); });
  });
  apply("all");
})();

// 2. Mark the workpaper in view in the top bar.
(function () {
  if (!("IntersectionObserver" in window)) return;
  var links = {};
  document.querySelectorAll(".bar nav a[href^='#']").forEach(function (a) {
    links[a.getAttribute("href").slice(1)] = a;
  });
  var io = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) {
      if (!e.isIntersecting) return;
      Object.keys(links).forEach(function (id) { links[id].removeAttribute("aria-current"); });
      var a = links[e.target.id];
      if (a) a.setAttribute("aria-current", "true");
    });
  }, { rootMargin: "-40% 0px -55% 0px" });
  Object.keys(links).forEach(function (id) {
    var el = document.getElementById(id);
    if (el) io.observe(el);
  });
})();

// 3. A link to an experiment card opens the folded list it sits in.
(function () {
  function open() {
    var el = location.hash && document.getElementById(location.hash.slice(1));
    for (var p = el; p; p = p.parentElement) if (p.tagName === "DETAILS") p.open = true;
    if (el) el.scrollIntoView();
  }
  window.addEventListener("hashchange", open);
  if (location.hash) open();
})();
