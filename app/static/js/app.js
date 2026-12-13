/* CareerPulse front-end behaviour. No inline scripts: the CSP only allows files from /static. */
(function () {
  "use strict";

  // Mobile navigation
  var toggle = document.querySelector("[data-nav-toggle]");
  if (toggle) {
    toggle.addEventListener("click", function () {
      var open = document.body.classList.toggle("nav-open");
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  // Dismissible flash messages
  document.querySelectorAll("[data-dismiss]").forEach(function (btn) {
    btn.addEventListener("click", function () { btn.closest(".flash").remove(); });
  });

  // Bar widths (set via CSSOM because the CSP forbids inline style attributes)
  document.querySelectorAll("[data-width]").forEach(function (el) {
    var w = parseFloat(el.getAttribute("data-width")) || 0;
    el.style.width = Math.max(0, Math.min(100, w)) + "%";
  });

  // Confirm destructive actions
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      if (!window.confirm(form.getAttribute("data-confirm"))) { e.preventDefault(); }
    });
  });

  // Loading state on submit buttons
  document.querySelectorAll("form").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      if (e.defaultPrevented) { return; }
      var btn = form.querySelector("button[data-loading]");
      if (btn) {
        btn.classList.add("is-loading");
        btn.setAttribute("aria-busy", "true");
        btn.textContent = btn.getAttribute("data-loading");
        window.setTimeout(function () { btn.disabled = true; }, 0);
      }
    });
  });

  // Auto-submit filter selects
  document.querySelectorAll("[data-autosubmit]").forEach(function (el) {
    el.addEventListener("change", function () { el.form.submit(); });
  });

  // Charts
  var PALETTE = { signal: "#1d5fd0", wash: "rgba(29,95,208,0.14)", grid: "#e6ebf1", text: "#455567" };
  var SERIES = ["#1d5fd0", "#11745a", "#b8741a", "#7a4fc2", "#c0392b", "#2a8aa8"];
  function build(canvas, cfg) {
    var horizontal = cfg.type === "hbar";
    var type = horizontal ? "bar" : cfg.type;
    var isDoughnut = type === "doughnut";
    var dataset = {
      label: cfg.label || "Postings", data: cfg.values,
      backgroundColor: isDoughnut ? SERIES.concat(["#8b9bb0", "#d0a23f", "#4c9a86", "#a0508c"]) : (type === "line" ? PALETTE.wash : PALETTE.signal),
      borderColor: PALETTE.signal, borderWidth: type === "line" ? 2 : 0, borderRadius: type === "bar" ? 3 : 0,
      fill: type === "line", tension: .25, pointRadius: type === "line" ? 3 : 0, maxBarThickness: 28
    };
    var options = {
      responsive: true, maintainAspectRatio: false, indexAxis: horizontal ? "y" : "x",
      plugins: { legend: { display: isDoughnut, position: "bottom", labels: { color: PALETTE.text, boxWidth: 12 } } },
      scales: isDoughnut ? {} : {
        x: { grid: { color: horizontal ? PALETTE.grid : "transparent" }, ticks: { color: PALETTE.text, precision: 0 }, beginAtZero: true },
        y: { grid: { color: horizontal ? "transparent" : PALETTE.grid }, ticks: { color: PALETTE.text, precision: 0 }, beginAtZero: true }
      }
    };
    if (!isDoughnut) {
      var cat = horizontal ? "y" : "x", val = horizontal ? "x" : "y";
      options.scales[cat].beginAtZero = false; options.scales[cat].ticks.precision = undefined;
      options.scales[val].beginAtZero = true;
    }
    // Click a bar/slice to open the filtered posting list (cfg.href + cfg.param are set by the server).
    if (cfg.href && cfg.param) {
      options.onClick = function (evt, elements) {
        if (!elements.length) { return; }
        window.location.href = cfg.href + "?" + encodeURIComponent(cfg.param) + "=" + encodeURIComponent(cfg.labels[elements[0].index]);
      };
      options.onHover = function (evt, elements) { evt.native.target.style.cursor = elements.length ? "pointer" : "default"; };
    }
    new window.Chart(canvas.getContext("2d"), { type: type, data: { labels: cfg.labels, datasets: [dataset] }, options: options });
  }
  if (window.Chart) {
    document.querySelectorAll("canvas[data-chart]").forEach(function (canvas) {
      try { build(canvas, JSON.parse(canvas.getAttribute("data-chart"))); } catch (err) { console.error("Chart failed", err); }
    });
  }
})();
