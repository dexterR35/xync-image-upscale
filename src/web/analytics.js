/*
  Xync-image-upscale analytics panel. Reads GET /analytics (built from analytics.jsonl on the server PC)
  and renders it with the shared UI components. Opened from the header button or the #analytics URL hash.
*/
(() => {
  const {el, stat, modal} = UI;

  const fmtSeconds = (s) => s == null ? "—" : s < 60 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
  const fmtBytes = (b) => b >= 2 ** 30 ? (b / 2 ** 30).toFixed(1) + " GB" : (b / 2 ** 20).toFixed(0) + " MB";
  const fmtMp = (mp) => mp == null ? "—" : mp >= 1000 ? (mp / 1000).toFixed(1) + " GP" : mp.toFixed(mp < 10 ? 1 : 0) + " MP";

  // Single series (completed upscales per day): one hue, thin bars, value on hover. No legend needed.
  function dayChart(days) {
    const max = Math.max(1, ...days.map((d) => d.upscale));
    const tip = el("div", {class: "chart-tip", role: "status", hidden: true});
    const bars = days.map((d) => {
      const label = `${d.day}: ${d.upscale} upscale${d.upscale === 1 ? "" : "s"}, ${d.cutout} background removal${d.cutout === 1 ? "" : "s"}`;
      const show = (e) => {
        tip.textContent = label;
        tip.hidden = false;
        const box = e.currentTarget.getBoundingClientRect();
        const host = e.currentTarget.closest(".chart").getBoundingClientRect();
        tip.style.left = `${box.left - host.left + box.width / 2}px`;
      };
      return el("div", {class: "chart-col", tabindex: "0", "aria-label": label,
        onPointerenter: show, onFocus: show, onPointerleave: () => { tip.hidden = true; }, onBlur: () => { tip.hidden = true; }},
        el("div", {class: "chart-bar", style: {height: `${(d.upscale / max) * 100}%`}}),
        el("span", {class: "chart-x", text: d.day.slice(5)}));
    });
    return el("div", {class: "chart"},
      el("div", {class: "chart-y", "aria-hidden": "true"}, el("span", {text: String(max)}), el("span", {text: "0"})),
      el("div", {class: "chart-plot"}, ...bars), tip);
  }

  function factorTable(byFactor) {
    const rows = ["1", "2", "4"].map((f) => {
      const r = byFactor[f];
      return el("tr", {}, el("td", {text: f + "×"}), el("td", {text: String(r.count)}),
        el("td", {text: fmtSeconds(r.avg_run_s)}), el("td", {text: fmtMp(r.avg_out_mp)}),
        el("td", {text: r.mp_per_s == null ? "—" : r.mp_per_s.toFixed(2)}));
    });
    return el("table", {class: "data-table"},
      el("thead", {}, el("tr", {}, ...["Scale", "Done", "Avg time", "Avg output", "MP / s"].map((h) => el("th", {text: h})))),
      el("tbody", {}, ...rows));
  }

  function recentTable(recent) {
    const rows = recent.map((r) => el("tr", {class: "status-" + r.status},
      el("td", {text: r.time.replace("T", " ").slice(5, 16)}),
      el("td", {text: r.kind === "cutout" ? "Background" : `Upscale ${r.factor}×`}),
      el("td", {text: r.out_w ? `${r.out_w} × ${r.out_h}` : r.in_w ? `${r.in_w} × ${r.in_h} in` : "—"}),
      el("td", {text: fmtSeconds(r.run_s)}),
      el("td", {}, el("span", {class: "pill-status", text: r.status === "failed" && r.error === "out_of_memory" ? "out of memory" : r.status}))));
    return el("table", {class: "data-table"},
      el("thead", {}, el("tr", {}, ...["When", "Job", "Size", "Run time", "Result"].map((h) => el("th", {text: h})))),
      el("tbody", {}, ...rows));
  }

  async function openAnalytics() {
    const {body, close} = modal({title: "Analytics", wide: true,
      onClose: () => { if (location.hash === "#analytics") history.replaceState(null, "", location.pathname); }});
    body.append(el("p", {class: "muted", text: "Loading…"}));
    let data;
    try {
      const response = await fetch("/analytics");
      if (!response.ok) throw new Error(response.status === 404 ? "Restart the server to enable analytics." : await response.text());
      data = await response.json();
    } catch (error) {
      body.replaceChildren(el("p", {class: "muted", text: error.message || "Could not load analytics."}));
      return;
    }
    const t = data.totals;
    const empty = !t.upscales && !t.failed && !t.cancelled && !t.cutouts;
    body.replaceChildren(
      el("div", {class: "stats"},
        stat("Upscales", String(t.upscales), t.failed || t.cancelled ? `${t.failed} failed · ${t.cancelled} cancelled` : null),
        stat("Success rate", t.success_rate == null ? null : t.success_rate + "%"),
        stat("Pixels created", fmtMp(t.output_mp)),
        stat("GPU time", t.gpu_minutes == null ? null : t.gpu_minutes + " min"),
        stat("Backgrounds removed", String(t.cutouts), data.cutout.avg_run_s ? `avg ${fmtSeconds(data.cutout.avg_run_s)}` : null),
        stat("Avg queue wait", fmtSeconds(t.avg_queue_s))),
      empty ? el("p", {class: "muted", text: "No jobs recorded yet. Analytics start with the next upscale."}) : el("div", {class: "analytics-grid"},
        el("section", {}, el("h3", {text: "Completed upscales per day"}), data.by_day.length ? dayChart(data.by_day) : el("p", {class: "muted", text: "—"})),
        el("section", {}, el("h3", {text: "Speed by scale"}), factorTable(data.by_factor))),
      empty ? null : el("section", {}, el("h3", {text: "Recent jobs"}), recentTable(data.recent)),
      el("footer", {class: "analytics-foot"},
        el("span", {text: data.gpu ? `${data.gpu.name} · ${data.gpu.vram_gb} GB` : "GPU unknown"}),
        el("span", {text: `Library: ${data.storage.files} files · ${fmtBytes(data.storage.bytes)}`}),
        el("span", {text: data.since ? `Since ${data.since.slice(0, 10)} · stored only on this PC` : "Stored only on this PC"})));
  }

  document.getElementById("analytics-open").addEventListener("click", () => {
    history.replaceState(null, "", "#analytics");
    openAnalytics();
  });
  if (location.hash === "#analytics") openAnalytics();
})();
