/* Xync for Intel Mac. Loaded between the shared queue and the shared image studio. */
(() => {
  const get = id => document.getElementById(id);
  const el = UI.el;

  // Keep the shared studio's form bindings intact while exposing only the local tools.
  for (const id of ["creativity", "protect", "chroma-denoise", "upscale-deblur"]) {
    get(id).closest(".card").classList.add("mac-omitted");
  }
  for (const id of ["tool-deblur", "tool-background"]) get(id).remove();
  get("tool-workspace").removeAttribute("aria-labelledby");
  get("tool-workspace").removeAttribute("role");
  get("tool-workspace").setAttribute("aria-label", "Image upscaling");
  document.querySelector(".brand").append(el("span", {class: "mac-beta", text: "Mac beta"}));

  const engineDetail = el("p", {class: "hint", id: "mac-engine-detail", text: "Checking Metal support…"});
  const device = el("section", {class: "card mac-device"},
    el("div", {class: "card-title"}, el("span", {class: "step", text: "3"}), "Processing"),
    el("div", {class: "mac-model"}, el("strong", {text: "Real-ESRGAN"}), el("span", {text: "Local"})),
    engineDetail);
  get("notes").closest(".card").before(device);
  get("notes").previousElementSibling.firstChild.textContent = "Notes ";
  get("notes-help").textContent = "Saved with this result in History.";
  get("placeholder").querySelector("small").textContent = "Click to browse · Up to 16 MP and under 30 MB";
  get("placeholder").append(el("small", {class: "mac-formats", text: "PNG, JPEG, WebP, BMP or AVIF"}));

  // WKWebView and ordinary browsers both understand a single direct PNG download.
  const link = get("download");
  link.download = "";
  link.title = "Save PNG (⌘S)";
  link.setAttribute("aria-label", "Save full-resolution PNG");
  get("export-menu").before(link);

  // The shared studio estimates progress for diffusion models. On Mac only display
  // a percentage from actual tiles. Keep cancellation available during setup too.
  const createLoading = UI.canvasLoading;
  UI.canvasLoading = () => {
    const shared = createLoading();
    const progress = () => {
      const job = UI.imageQueue.focused;
      const measured = job && activeJob?.id === job.id && job.state === "running" &&
        Number.isFinite(job.progress);
      get("render-ring").hidden = !measured;
      get("canvas-spinner").hidden = Boolean(measured);
      if (measured) shared.progress(Math.max(0, Math.min(100, job.progress)) / 100);
    };
    return {
      ...shared,
      progress,
      show(text, {elapsed, elapsedMs, determinate} = {}) {
        shared.show(text, {elapsed, elapsedMs});
        get("cancel-run").hidden = !determinate;
        if (determinate) progress();
      },
    };
  };

  const connectQueue = UI.imageQueue.connect;
  UI.imageQueue.connect = callbacks => connectQueue({
    ...callbacks,
    update(jobs, chosen) {
      callbacks.update(jobs, chosen);
      if (activeJob?.id && !activeJob.completing) loading.progress();
      const indexed = new Map(jobs.map(job => [job.id, job]));
      for (const row of get("queue-list").children) {
        const job = indexed.get(row.dataset.id);
        const running = job?.state === "running" && Number.isFinite(job.progress);
        row.classList.toggle("mac-progress", running);
        if (running) row.style.setProperty("--progress", Math.max(0, Math.min(100, job.progress)) + "%");
      }
    },
  });

  // History can be browsed without cancelling an active upscale.
  const createHistory = UI.historyPanel;
  UI.historyPanel = options => createHistory({...options, onOpen(item) {
    if (canLeaveCanvas()) releaseCanvas();
    return options.onOpen(item);
  }});

  function updateMacControls() {
    link.textContent = "Save PNG";
    if (!file || !originalPixels || busy) return;
    const pixels = originalPixels.width * originalPixels.height;
    const message = pixels > 16000000 ? "Reduce the source to 16 MP or less."
      : pixels * Number(selectedFactor()) ** 2 > 64000000 ? "Choose a lower scale to stay within 64 MP." : "";
    if (message) {
      get("scale-note").textContent = message;
      run.disabled = true;
    }
  }

  async function checkMetal() {
    let info;
    try {
      info = await json("/status");
    } catch {
      info = {ready: false, message: "Local engine disconnected. Reopen Xync to reconnect."};
    }
    if (ready !== info.ready && file && !busy && !previewLoading && link.hidden) {
      statusText.textContent = info.ready ? "Ready to upscale" : "Waiting for the engine";
    }
    ready = Boolean(info.ready);
    get("engine-light").classList.toggle("ready", ready);
    get("engine").textContent = ready ? "Engine ready" : "Check engine";
    engineDetail.textContent = info.message || (ready ? "Engine ready" : "Checking local engine…");
    device.classList.toggle("mac-warning", !ready);
    get("engine").title = engineDetail.textContent;
    updateControls();
    setTimeout(checkMetal, ready ? 5000 : 2000);
  }

  UI.startMacStudio = () => {
    const sharedControls = updateControls;
    updateControls = () => {
      sharedControls();
      updateMacControls();
    };
    // The existing form listener captured the original function at registration.
    form.addEventListener("input", updateMacControls);
    original.addEventListener("load", updateMacControls);
    form.addEventListener("submit", event => {
      if (run.disabled) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    }, true);
    // Allow a second file to be dropped while another job is processing.
    dropzone.addEventListener("drop", event => {
      if (canLeaveCanvas() && event.dataTransfer?.files.length) releaseCanvas();
    }, true);
    checkMetal();
  };
})();
