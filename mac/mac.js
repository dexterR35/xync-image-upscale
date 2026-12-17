/* Xync for Mac. Loaded between the shared queue and the shared image studio. */
(() => {
  const get = id => document.getElementById(id);
  const el = UI.el;

  // Keep the shared studio controls and queue. Deblur is a stage of the same job.
  for (const id of ["tool-deblur", "tool-background"]) get(id).remove();
  get("tool-workspace").removeAttribute("aria-labelledby");
  get("tool-workspace").removeAttribute("role");
  get("tool-workspace").setAttribute("aria-label", "Image upscaling");
  document.querySelector(".brand").append(el("span", {class: "mac-beta", text: "Mac beta"}));

  const engineDetail = el("p", {class: "hint", id: "mac-engine-detail", text: "Checking Metal support…"});
  const device = el("section", {class: "card mac-device"},
    el("div", {class: "mac-model"}, el("strong", {text: "Kandinsky ImageSR 2.0"}), el("span", {text: "BF16 weights"})),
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

  let maskUnavailable = false;
  UI.restoreMacProtection = async (item, current, fromQueue) => {
    protect.checked = Boolean(item.mask);
    maskUnavailable = false;
    maskHasPaint = false;
    maskContext.clearRect(0, 0, maskCanvas.width, maskCanvas.height);
    if (!item.mask) {
      // The shared history view checks the previous selection's Protect state.
      if (item.creativity != null) creativity.value = item.creativity;
      return;
    }
    baseCreativity.value = item.creativity;
    protectCreativity.value = item.creativity_protect;
    feather.value = item.feather_px;
    const url = fromQueue ? "/queue/" + item.id : "/library/" + encodeURIComponent(item.name);
    let objectURL;
    try {
      const response = await fetch(url + "/mask", {
        headers: UI.imageQueue.headers, signal: AbortSignal.timeout(10000)
      });
      if (!response.ok) throw new Error("Missing mask");
      objectURL = URL.createObjectURL(await response.blob());
      const mask = await decodeImage(objectURL);
      if (current !== selection) return;
      maskCanvas.width = mask.naturalWidth;
      maskCanvas.height = mask.naturalHeight;
      maskContext.drawImage(mask, 0, 0);
      maskHasPaint = hasMaskPaint();
      maskUnavailable = !maskHasPaint;
    } catch {
      // Keep Protect on, so a failed load cannot silently submit an unprotected upscale.
      if (current === selection) maskUnavailable = true;
    } finally {
      if (objectURL) URL.revokeObjectURL(objectURL);
    }
  };

  const consent = get("mac-deblur-terms");
  const install = get("mac-deblur-download");
  const deblurStatus = get("mac-deblur-status");
  let deblurAvailable = false;
  let deblurPending = false;

  async function checkDeblur(download = false) {
    if (deblurPending || deblurAvailable || !upscaleDeblur.checked) return;
    if (download && !consent.checked) return;
    deblurPending = true;
    install.disabled = true;
    try {
      const state = download
        ? await json("/deblur-model/download", {method: "POST", headers: {"X-Xync-DeMoE-Use": "noncommercial"}})
        : await json("/deblur-model");
      const loading = state.state === "downloading";
      const progress = state.total ? " " + Math.min(99, Math.floor(100 * state.done / state.total)) + "%" : "…";
      const size = state.missing_bytes ? " · " + Math.ceil(state.missing_bytes / 1e6) + " MB" : "";
      install.textContent = loading ? "Downloading" + progress
        : state.state === "error" ? "Retry DeMoE download" : "Download DeMoE" + size;
      deblurStatus.textContent = state.message || "";
      consent.disabled = loading;
    } catch (error) {
      consent.disabled = false;
      deblurStatus.textContent = error.message || "Could not check the DeMoE download.";
    } finally {
      deblurPending = false;
      install.disabled = consent.disabled || !consent.checked;
    }
  }
  consent.addEventListener("change", () => { install.disabled = deblurPending || !consent.checked; });
  install.addEventListener("click", () => checkDeblur(true));
  get("upscale-deblur").addEventListener("change", () => checkDeblur());

  function updateMacControls() {
    link.textContent = "Save PNG";
    get("mac-deblur-install").hidden = deblurAvailable;
    if (upscaleDeblur.checked && !deblurAvailable) run.disabled = true;
    if (maskHasPaint || !protect.checked || !file) maskUnavailable = false;
    if (maskUnavailable) get("mask-note").textContent = "Saved mask unavailable. Paint it again or turn off protection.";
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
    deblurAvailable = Boolean(info.deblur_available);
    get("engine-light").classList.toggle("ready", ready);
    get("engine").textContent = ready ? "Engine ready" : "Check engine";
    engineDetail.textContent = info.message || (ready ? "Engine ready" : "Checking local engine…");
    device.classList.toggle("mac-warning", !ready);
    get("engine").title = engineDetail.textContent;
    updateControls();
    const waitingForDeblur = upscaleDeblur.checked && !deblurAvailable;
    if (waitingForDeblur) checkDeblur();
    setTimeout(checkMetal, ready && !waitingForDeblur ? 5000 : 2000);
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
