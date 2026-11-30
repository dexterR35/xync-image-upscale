const byId = (id) => document.getElementById(id);
const picker = byId("image-file");
const form = byId("settings");
const dropzone = byId("dropzone");
const stage = byId("stage");
const original = byId("original");
const result = byId("result");
const divider = byId("divider");
const zoomIn = byId("zoom-in");
const zoomOut = byId("zoom-out");
const creativity = byId("creativity");
const baseCreativity = byId("creativity-base");
const protectCreativity = byId("creativity-protect");
const protect = byId("protect");
const maskCanvas = byId("mask-canvas");
const maskContext = maskCanvas.getContext("2d", {willReadFrequently: true});
const editMask = byId("edit-mask");
const feather = byId("feather");
const presets = [...form.querySelectorAll("[data-creativity]")];
const notes = byId("notes");
const split = byId("split");
const download = byId("download");
const run = byId("run");
const statusText = byId("status");
const canvasProgress = byId("canvas-progress");
const renderStage = byId("render-stage");
const preview = dropzone.closest(".preview");
let file;
let uploadedImage;
let selection = 0;
let sourceUrl;
let ready = false;
let busy = false;
let lastEngineMessage;
let editingMask = false;
let erasing = false;
let maskHasPaint = false;
// The upscale on the canvas, for background removal: {name, url, cutoutUrl, target, cut}.
// target is the <img> showing it ("result", "original" when there is no source, or null when too large to preview).
let shown;
let bgBusy = false;

const selectedFactor = () => form.querySelector('input[name="factor"]:checked').value;

const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
let zoom = 1;
let panX = 0;
let panY = 0;
let view;
let drag;

function drawPreview() {
  if (!original.naturalWidth || stage.hidden) return;
  const canvasWidth = dropzone.clientWidth;
  const canvasHeight = dropzone.clientHeight;
  if (!canvasWidth || !canvasHeight) return;
  const fit = Math.min(canvasWidth / original.naturalWidth, canvasHeight / original.naturalHeight);
  const nativeWidth = result.hidden ? original.naturalWidth : result.naturalWidth;
  const nativeZoom = nativeWidth / (original.naturalWidth * fit);
  const minZoom = Math.min(1, nativeZoom);
  const maxZoom = Math.max(16, nativeZoom);
  zoom = clamp(zoom, minZoom, maxZoom);
  const width = original.naturalWidth * fit * zoom;
  const height = original.naturalHeight * fit * zoom;
  const limitX = Math.max(0, (width - canvasWidth) / 2);
  const limitY = Math.max(0, (height - canvasHeight) / 2);
  panX = clamp(panX, -limitX, limitX);
  panY = clamp(panY, -limitY, limitY);
  const left = (canvasWidth - width) / 2 + panX;
  const top = (canvasHeight - height) / 2 + panY;
  const visibleLeft = Math.max(0, left);
  const visibleWidth = Math.min(canvasWidth, left + width) - visibleLeft;
  view = {canvasWidth, canvasHeight, left, top, width, height, visibleLeft, visibleWidth, nativeZoom, minZoom, maxZoom};
  Object.assign(stage.style, {width: width + "px", height: height + "px", left: left + "px", top: top + "px"});
  dropzone.classList.toggle("can-pan", limitX > 0.5 || limitY > 0.5);
  zoomIn.disabled = zoom >= maxZoom;
  zoomOut.disabled = zoom <= minZoom;
  const percent = Math.round(width / nativeWidth * 100);
  byId("zoom-level").value = zoom === 1 ? "Fit" : percent + "%";
  if (result.hidden) return;
  const splitX = visibleLeft + visibleWidth * Number(split.value) / 100;
  stage.style.setProperty("--split", (splitX - left) + "px");
  const visibleTop = Math.max(0, top);
  const visibleHeight = Math.min(canvasHeight, top + height) - visibleTop;
  Object.assign(divider.style, {left: splitX + "px", top: visibleTop + "px", height: visibleHeight + "px"});
}

function zoomAt(nextZoom, x = view.canvasWidth / 2, y = view.canvasHeight / 2) {
  const next = clamp(nextZoom, view.minZoom, view.maxZoom);
  const ratio = next / zoom;
  panX = panX * ratio + (x - view.canvasWidth / 2) * (1 - ratio);
  panY = panY * ratio + (y - view.canvasHeight / 2) * (1 - ratio);
  zoom = next;
  drawPreview();
}

function resetZoom() {
  zoom = 1;
  panX = panY = 0;
  drawPreview();
}

function updateControls() {
  const factor = selectedFactor();
  byId("scale-note").textContent = {
    "1": "Enhance at the original size.",
    "2": "Double the image dimensions.",
    "4": "Quadruple the image dimensions."
  }[factor];
  const masked = protect.checked;
  byId("standard-creativity").hidden = masked;
  byId("masked-creativity").hidden = !masked;
  byId("mask-settings").hidden = !masked;
  for (const slider of [creativity, baseCreativity, protectCreativity]) {
    form.querySelector('output[for="' + slider.id + '"]').value = slider.value;
  }
  creativity.disabled = busy || masked;
  baseCreativity.disabled = busy || !masked;
  protectCreativity.disabled = busy || !masked;
  feather.disabled = busy || !masked;
  editMask.disabled = busy || !file || !masked;
  editMask.textContent = editingMask ? "Done painting" : "Paint mask";
  editMask.setAttribute("aria-pressed", String(editingMask));
  byId("mask-note").textContent = maskHasPaint
    ? "Masked areas use Inside mask settings."
    : "Paint areas such as faces, lettering or logos.";
  for (const button of presets) {
    button.setAttribute("aria-pressed", String(button.dataset.creativity ===
      (masked ? baseCreativity : creativity).value));
  }
  for (const range of form.querySelectorAll('input[type="range"]')) fillRange(range);
  formatDimensions();
  run.textContent = busy ? "Upscaling…" : "Upscale image · " + factor + "×";
  run.classList.toggle("busy", busy);
  run.disabled = busy || !ready || !file || (masked && !maskHasPaint);
  updateBgTools();
}

function formatDimensions() {
  if (!original.naturalWidth || stage.hidden) return;
  const width = original.naturalWidth;
  const height = original.naturalHeight;
  byId("source-detail").textContent = width + " × " + height + " px";
  const factor = Number(selectedFactor());
  const target = result.hidden ? width * factor + " × " + height * factor
    : result.naturalWidth + " × " + result.naturalHeight;
  byId("dimensions").textContent = width + " × " + height + " → " + target + " px";
  const outW = result.hidden ? width * factor : result.naturalWidth;
  const outH = result.hidden ? height * factor : result.naturalHeight;
  byId("target-size").textContent = "Output " + outW + " × " + outH;
  byId("run-estimate").textContent = (outW * outH / 1e6).toFixed(1) + " MP";
}

function fillRange(range) {
  const min = Number(range.min), max = Number(range.max);
  range.style.setProperty("--fill", ((Number(range.value) - min) / (max - min) * 100) + "%");
}

function showResult(url, compare = true) {
  const comparing = Boolean(url && compare);
  result.hidden = !comparing;
  download.hidden = !url;
  byId("comparison").hidden = !comparing;
  divider.hidden = !comparing;
  byId("compare-labels").hidden = !comparing;
  if (url) download.href = url + "?download=1";
  if (!comparing) result.removeAttribute("src");
  drawPreview();
  formatDimensions();
}

function showPreview(url) {
  original.src = url;
  stage.hidden = false;
  stage.style.animation = "none";
  void stage.offsetWidth;
  stage.style.animation = "";
  byId("zoom-tools").hidden = false;
  byId("hud-top").hidden = false;
  const thumb = byId("source-thumb");
  thumb.style.backgroundImage = `url("${url}")`;
  thumb.classList.add("has-image");
  dropzone.classList.add("has-image");
  byId("placeholder").hidden = true;
  resetZoom();
}

function setMaskEditing(value) {
  editingMask = value;
  maskCanvas.hidden = !value;
  byId("mask-tools").hidden = !value;
  preview.classList.toggle("editing-mask", value);
  dropzone.classList.toggle("painting-mask", value);
  if (value && matchMedia("(max-width: 700px)").matches) preview.scrollIntoView({block: "start"});
  updateControls();
}

function setEraser(value) {
  erasing = value;
  byId("mask-brush").setAttribute("aria-pressed", String(!value));
  byId("mask-eraser").setAttribute("aria-pressed", String(value));
}

function resetMask(width, height) {
  const scale = Math.min(1, 1536 / Math.max(width, height));
  maskCanvas.width = Math.max(1, Math.round(width * scale));
  maskCanvas.height = Math.max(1, Math.round(height * scale));
  maskHasPaint = false;
  setEraser(false);
}

function strokeMask(event, last) {
  const rect = dropzone.getBoundingClientRect();
  const scaleX = maskCanvas.width / view.width;
  const scaleY = maskCanvas.height / view.height;
  const x = (event.clientX - rect.left - view.left) * scaleX;
  const y = (event.clientY - rect.top - view.top) * scaleY;
  const diameter = Number(byId("brush-size").value) * scaleX;
  maskContext.globalCompositeOperation = erasing ? "destination-out" : "source-over";
  maskContext.fillStyle = maskContext.strokeStyle = "#ff51b8";
  maskContext.lineWidth = diameter;
  maskContext.lineCap = "round";
  maskContext.beginPath();
  if (last) {
    maskContext.moveTo(last.x, last.y);
    maskContext.lineTo(x, y);
    maskContext.stroke();
  } else {
    maskContext.arc(x, y, diameter / 2, 0, 2 * Math.PI);
    maskContext.fill();
  }
  return {x, y};
}

function checkMask() {
  const pixels = maskContext.getImageData(0, 0, maskCanvas.width, maskCanvas.height).data;
  maskHasPaint = false;
  for (let alpha = 3; alpha < pixels.length; alpha += 4) {
    if (pixels[alpha] === 0) continue;
    maskHasPaint = true;
    break;
  }
  updateControls();
}

async function uploadMask() {
  const body = await new Promise(resolve => maskCanvas.toBlob(resolve, "image/png"));
  if (!body) throw new Error("Could not encode the protection mask.");
  const result = await json("/mask", {method: "POST", body});
  return result.mask;
}

async function chooseImage(selected) {
  if (!selected || busy) return;
  if (!["image/png", "image/jpeg", "image/webp"].includes(selected.type) || selected.size >= 100 * 1024 * 1024) {
    statusText.textContent = "Choose a PNG, JPEG or WebP image under 100 MB.";
    return;
  }
  const current = ++selection;
  const url = URL.createObjectURL(selected);
  const preview = new Image();
  preview.src = url;
  try {
    await preview.decode();
  } catch {
    URL.revokeObjectURL(url);
    if (current === selection) statusText.textContent = "This image could not be opened.";
    return;
  }
  if (busy || current !== selection) {
    URL.revokeObjectURL(url);
    return;
  }
  if (sourceUrl) URL.revokeObjectURL(sourceUrl);
  sourceUrl = url;
  file = selected;
  shown = undefined;
  original.classList.remove("cutout");
  result.classList.remove("cutout");
  uploadedImage = undefined;
  showResult();
  resetMask(preview.naturalWidth, preview.naturalHeight);
  showPreview(url);
  setMaskEditing(protect.checked);
  byId("file-name").textContent = file.name;
  byId("file-name").title = file.name;
  statusText.textContent = ready ? "Ready to upscale" : "Waiting for the engine";
  updateControls();
}

async function json(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error((await response.text()) || `Request failed (${response.status}).`);
  return response.json();
}

async function checkEngine() {
  try {
    const info = await json("/status");
    if (ready !== info.ready && file && !busy && download.hidden) {
      statusText.textContent = info.ready ? "Ready to upscale" : "Waiting for the engine";
    }
    ready = info.ready;
    lastEngineMessage = info.ready ? "Engine ready" : info.message;
  } catch {
    ready = false;
    lastEngineMessage = "Xync-image-upscale disconnected.";
  }
  byId("engine").textContent = lastEngineMessage;
  byId("engine-light").classList.toggle("ready", ready);
  updateControls();
  setTimeout(checkEngine, ready ? 5000 : 1200);
}

const RING = 276.5;
let render;

let tiles = [];

function buildTiles() {
  const grid = byId("tile-grid");
  // Small square cells (~36px on screen), capped so very large canvases stay light.
  const width = view?.width || original.naturalWidth;
  const height = view?.height || original.naturalHeight;
  const cell = Math.max(36, Math.sqrt(width * height / 900));
  const cols = clamp(Math.round(width / cell), 4, 48);
  const rows = clamp(Math.round(height / cell), 4, 48);
  grid.style.gridTemplateColumns = `repeat(${cols}, 1fr)`;
  grid.style.gridTemplateRows = `repeat(${rows}, 1fr)`;
  const image = `url("${original.currentSrc || original.src}")`;
  tiles = [];
  // Each tile carries its own slice of the sharp source; tiles turn on in reading order, like tiled processing.
  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
    const tile = document.createElement("i");
    tile.style.setProperty("--img", image);
    tile.style.setProperty("--bs", `${cols * 100}% ${rows * 100}%`);
    tile.style.setProperty("--bp", `${cols > 1 ? c / (cols - 1) * 100 : 0}% ${rows > 1 ? r / (rows - 1) * 100 : 0}%`);
    tiles.push(tile);
  }
  grid.replaceChildren(...tiles);
}

function buildTilesTo(fraction) {
  if (!tiles.length) return;
  const built = Math.floor(clamp(fraction, 0, 1) * tiles.length);
  tiles.forEach((tile, i) => {
    tile.classList.toggle("built", i < built);
    tile.classList.toggle("active", i === built && fraction > 0);
  });
}

function setRenderProgress(value) {
  const pct = clamp(value, 0, 1);
  byId("ring-fg").style.strokeDashoffset = String(RING * (1 - pct));
  byId("render-percent").textContent = Math.round(pct * 100) + "%";
  // Tiles map to the upscale phase (12% → 97%).
  buildTilesTo((pct - 0.12) / 0.85);
}

function tickRender() {
  if (!render) return;
  const elapsed = (performance.now() - render.start) / 1000;
  const m = Math.floor(elapsed / 60), s = Math.floor(elapsed % 60);
  byId("render-time").textContent = `${m}:${String(s).padStart(2, "0")} elapsed`;
  if (render.step === "upscale") {
    const t = (performance.now() - render.upscaleStart) / 1000;
    // Estimated curve: approaches 95% asymptotically; ComfyUI doesn't report percent here.
    setRenderProgress(0.12 + 0.83 * (1 - Math.exp(-t / render.tau)));
  }
}

function setStep(step) {
  if (!render) return;
  render.step = step;
  const order = ["upload", "queue", "upscale", "finish"];
  const index = order.indexOf(step);
  for (const li of document.querySelectorAll(".render-steps li")) {
    const i = order.indexOf(li.dataset.step);
    li.classList.toggle("done", i < index);
    li.classList.toggle("active", i === index);
  }
  if (step === "upload") setRenderProgress(0.02);
  if (step === "queue") setRenderProgress(0.08);
  if (step === "upscale") render.upscaleStart = performance.now();
  if (step === "finish") setRenderProgress(0.97);
}

function setBusy(value) {
  busy = value;
  for (const element of form.elements) element.disabled = value;
  picker.disabled = value;
  canvasProgress.hidden = !value;
  preview.classList.toggle("is-rendering", value);
  statusText.classList.toggle("visually-hidden", value);
  if (value) {
    buildTiles();
    const outMP = original.naturalWidth * original.naturalHeight * Number(selectedFactor()) ** 2 / 1e6;
    render = {start: performance.now(), upscaleStart: performance.now(), tau: 10 + outMP * 3, step: "upload"};
    setRenderProgress(0);
    render.timer = setInterval(tickRender, 250);
    tickRender();
  } else if (render) {
    clearInterval(render.timer);
    render = undefined;
  }
  updateControls();
}

function showRenderStage(message, step) {
  statusText.textContent = message;
  renderStage.textContent = message;
  if (step) setStep(step);
}

function revealResult() {
  split.value = "0";
  const start = performance.now();
  const duration = matchMedia("(prefers-reduced-motion: reduce)").matches ? 1 : 1100;
  dropzone.classList.remove("revealed");
  void dropzone.offsetWidth;
  dropzone.classList.add("revealed");
  const ease = (t) => 1 - Math.pow(1 - t, 3);
  const step = (now) => {
    const t = clamp((now - start) / duration, 0, 1);
    // Wipe all the way across, then settle on the 50% comparison.
    split.value = String(t < .6 ? ease(t / .6) * 100 : 100 - ease((t - .6) / .4) * 50);
    fillRange(split);
    drawPreview();
    if (t < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
  setTimeout(() => dropzone.classList.remove("revealed"), 1300);
}

// The job in flight, so Cancel can find it. cancelled is set as soon as the user asks.
let activeJob;
const cancelRun = byId("cancel-run");

class Cancelled extends Error {}

async function cancelJob() {
  if (!activeJob || activeJob.cancelled) return;
  activeJob.cancelled = true;
  cancelRun.disabled = true;
  cancelRun.lastChild.textContent = "Cancelling…";
  showRenderStage("Cancelling…");
  // If the job was not created yet, the submit flow cancels it right after it is.
  if (activeJob.id) await requestCancel(activeJob.id);
}

async function requestCancel(id) {
  try {
    await json("/jobs/" + id + "/cancel", {method: "POST"});
  } catch {
    // The poll below still reports how the job ended.
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!file || busy || !ready || (protect.checked && !maskHasPaint)) return;
  const masked = protect.checked;
  const options = {
    factor: selectedFactor(), notes: notes.value,
    creativity: Number((masked ? baseCreativity : creativity).value),
    // Engine settings (precision, decode, tiling, attention) are fixed server-side at best quality.
    source_name: file.name,
  };
  if (masked) {
    options.creativity_protect = Number(protectCreativity.value);
    options.feather_px = Number(feather.value);
  }
  setMaskEditing(false);
  const run = activeJob = {cancelled: false};
  cancelRun.disabled = false;
  cancelRun.lastChild.textContent = "Cancel";
  setBusy(true);
  showRenderStage(uploadedImage ? "Queueing upscale…" : "Uploading image…", uploadedImage ? "queue" : "upload");
  try {
    uploadedImage ??= (await json("/upload", {method: "POST", body: file})).image;
    if (run.cancelled) throw new Cancelled();
    if (masked) {
      showRenderStage("Preparing protection mask…", "queue");
      options.mask = await uploadMask();
    }
    showRenderStage("Queueing upscale…", "queue");
    const {id} = await json("/jobs", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({...options, image: uploadedImage})
    });
    run.id = id;
    if (run.cancelled) {
      await requestCancel(id);
      throw new Cancelled();
    }
    showRenderStage("Waiting for the engine…", "queue");
    for (let polls = 0; ; polls++) {
      const job = await json("/jobs/" + id);
      if (job.state === "cancelled") throw new Cancelled();
      if (!run.cancelled) {
        if (job.state === "queued") {
          // Progress and tiles stay paused until this job actually reaches the GPU.
          const ahead = job.ahead === 1 ? "1 upscale" : job.ahead + " upscales";
          showRenderStage(`Waiting in queue · ${ahead} ahead`, render.step === "queue" ? undefined : "queue");
          canvasProgress.classList.add("waiting");
        } else if (job.state === "running" && render.step !== "upscale") {
          canvasProgress.classList.remove("waiting");
          showRenderStage(`Upscaling at ${options.factor}×…`, "upscale");
        }
      }
      if (job.state === "failed") throw new Error(job.message);
      // A job removed from the queue before it started never reaches history.
      if (run.cancelled && job.state === "running" && polls > 6) throw new Cancelled();
      if (job.state === "complete") {
        showRenderStage("Preparing preview…", "finish");
        result.src = job.url;
        try {
          await result.decode();
        } catch {
          showResult(job.url, false);
          setShown(job.name, job.url, null, null);
          statusText.textContent = "PNG saved. Preview unavailable.";
          loadHistory(true, job.name);
          break;
        }
        setRenderProgress(1);
        await new Promise((resolve) => setTimeout(resolve, 250));
        split.value = "0";
        showResult(job.url);
        setShown(job.name, job.url, null, "result");
        revealResult();
        statusText.textContent = "Upscale complete";
        loadHistory(true, job.name);
        break;
      }
      await new Promise((resolve) => setTimeout(resolve, 850));
    }
  } catch (error) {
    statusText.textContent = error instanceof Cancelled || run.cancelled
      ? "Upscale cancelled" : error.message;
  } finally {
    activeJob = undefined;
    canvasProgress.classList.remove("waiting");
    setBusy(false);
  }
});

cancelRun.addEventListener("click", cancelJob);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && busy && activeJob) cancelJob();
});

picker.addEventListener("change", () => {
  currentAsset = undefined;
  markCurrent();
  chooseImage(picker.files[0]);
  picker.value = "";
});
dropzone.addEventListener("dragover", (event) => {
  event.preventDefault();
  if (!busy) dropzone.classList.add("dragging");
});
dropzone.addEventListener("dragleave", (event) => {
  if (!dropzone.contains(event.relatedTarget)) dropzone.classList.remove("dragging");
});
dropzone.addEventListener("drop", (event) => {
  event.preventDefault();
  dropzone.classList.remove("dragging");
  currentAsset = undefined;
  markCurrent();
  chooseImage(event.dataTransfer.files[0]);
});
original.addEventListener("load", () => {
  drawPreview();
  formatDimensions();
});
new ResizeObserver(drawPreview).observe(dropzone);
form.addEventListener("input", updateControls);
protect.addEventListener("change", () => setMaskEditing(protect.checked && Boolean(file)));
editMask.addEventListener("click", () => setMaskEditing(!editingMask));
byId("finish-mask").addEventListener("click", () => {
  setMaskEditing(false);
  editMask.focus({preventScroll: true});
});
byId("mask-brush").addEventListener("click", () => setEraser(false));
byId("mask-eraser").addEventListener("click", () => setEraser(true));
byId("clear-mask").addEventListener("click", () => {
  maskContext.clearRect(0, 0, maskCanvas.width, maskCanvas.height);
  maskHasPaint = false;
  updateControls();
});
for (const button of presets) {
  button.addEventListener("click", () => {
    (protect.checked ? baseCreativity : creativity).value = button.dataset.creativity;
    updateControls();
  });
}
split.addEventListener("input", drawPreview);
zoomIn.addEventListener("click", () => zoomAt(zoom * 1.25));
zoomOut.addEventListener("click", () => zoomAt(zoom / 1.25));
byId("zoom-fit").addEventListener("click", resetZoom);
byId("zoom-native").addEventListener("click", () => zoomAt(view.nativeZoom));

dropzone.addEventListener("wheel", (event) => {
  if (!view || stage.hidden) return;
  event.preventDefault();
  if (loupeOn && event.altKey) {
    loupePower = clamp(loupePower * (event.deltaY < 0 ? 1.25 : 0.8), 1.5, 24);
    savePrefs();
    updateLoupe(event);
    return;
  }
  const rect = dropzone.getBoundingClientRect();
  const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? view.canvasHeight : 1;
  zoomAt(zoom * Math.exp(clamp(-event.deltaY * unit * 0.002, -1, 1)),
    event.clientX - rect.left, event.clientY - rect.top);
}, {passive: false});

dropzone.addEventListener("pointerdown", (event) => {
  if (!view || drag || event.button !== 0) return;
  const painting = editingMask && !event.shiftKey;
  const movingDivider = !editingMask && divider.contains(event.target);
  if (!painting && !movingDivider && !dropzone.classList.contains("can-pan")) return;
  if (painting) {
    const rect = dropzone.getBoundingClientRect();
    const x = event.clientX - rect.left - view.left;
    const y = event.clientY - rect.top - view.top;
    if (x < 0 || y < 0 || x >= view.width || y >= view.height) return;
  }
  event.preventDefault();
  drag = {id: event.pointerId, x: event.clientX, y: event.clientY, movingDivider, painting};
  if (painting) drag.point = strokeMask(event);
  dropzone.classList.toggle("panning", !painting && !movingDivider);
  dropzone.setPointerCapture(event.pointerId);
});

dropzone.addEventListener("pointermove", (event) => {
  if (drag?.id !== event.pointerId) return;
  if (drag.painting) {
    drag.point = strokeMask(event, drag.point);
    return;
  }
  if (drag.movingDivider) {
    const x = event.clientX - dropzone.getBoundingClientRect().left;
    split.value = String(clamp((x - view.visibleLeft) / view.visibleWidth * 100, 0, 100));
  } else {
    panX += event.clientX - drag.x;
    panY += event.clientY - drag.y;
  }
  drag.x = event.clientX;
  drag.y = event.clientY;
  drawPreview();
});

dropzone.addEventListener("lostpointercapture", (event) => {
  if (drag?.id !== event.pointerId) return;
  if (drag.painting) checkMask();
  drag = undefined;
  dropzone.classList.remove("panning");
});

/* ---------- Magnifier loupe ---------- */
const loupe = byId("loupe");
const loupeToggle = byId("loupe-toggle");
let loupeOn = false;
let loupePower = 4;

function setLoupe(value) {
  loupeOn = value;
  loupeToggle.setAttribute("aria-pressed", String(value));
  dropzone.classList.toggle("loupe-on", value);
  if (!value) loupe.hidden = true;
}

function updateLoupe(event) {
  if (!loupeOn || !view || stage.hidden || busy || editingMask || drag) {
    loupe.hidden = true;
    return;
  }
  const rect = dropzone.getBoundingClientRect();
  const x = event.clientX - rect.left;
  const y = event.clientY - rect.top;
  const ix = x - view.left;
  const iy = y - view.top;
  if (ix < 0 || iy < 0 || ix > view.width || iy > view.height || divider.contains(event.target)) {
    loupe.hidden = true;
    return;
  }
  const splitX = view.visibleLeft + view.visibleWidth * Number(split.value) / 100;
  const image = !result.hidden && x >= splitX ? result : original;
  const size = loupe.offsetWidth || 200;
  loupe.hidden = false;
  const url = `url("${image.currentSrc || image.src}")`;
  if (loupe.dataset.src !== url) {
    loupe.style.backgroundImage = url;
    loupe.dataset.src = url;
  }
  loupe.style.left = x + "px";
  loupe.style.top = y + "px";
  loupe.style.backgroundSize = `${view.width * loupePower}px ${view.height * loupePower}px`;
  loupe.style.backgroundPosition = `${size / 2 - ix * loupePower}px ${size / 2 - iy * loupePower}px`;
  const native = Math.round(view.width * loupePower / image.naturalWidth * 100);
  byId("loupe-label").textContent = (image === result ? "Upscaled" : "Original") + " · " + native + "%";
}

loupeToggle.addEventListener("click", () => setLoupe(!loupeOn));
dropzone.addEventListener("pointermove", updateLoupe);
dropzone.addEventListener("pointerleave", () => { loupe.hidden = true; });
document.addEventListener("keydown", (event) => {
  if (event.target.closest("input, textarea, select") || event.ctrlKey || event.metaKey) return;
  if (event.key === "l" || event.key === "L") setLoupe(!loupeOn);
  if (event.key === "f" || event.key === "F") resetZoom();
  if (event.key === "Escape" && loupeOn) setLoupe(false);
});
split.addEventListener("input", () => fillRange(split));
byId("brush-size").addEventListener("input", (event) => fillRange(event.target));
fillRange(split);
fillRange(byId("brush-size"));

/* ---------- History: infinite scroll, lazy thumbnails, cached first page ---------- */
const historyList = byId("history-list");
const historyScroll = byId("history-scroll");
const historySentinel = byId("history-sentinel");
const historyStatus = byId("history-status");
const HISTORY_CACHE = "history.firstPage";
let historyNext = 0;       // offset of the next page, or null when everything is loaded
let historyLoading = false;
let historyGeneration = 0; // bumps on reset so a slow "load more" cannot append to a fresh list
let currentAsset;

function historyTile(item, index, fresh) {
  return UI.historyTile(item, {index, fresh, current: item.name === currentAsset,
    onOpen: openAsset, onDelete: deleteAsset});
}

async function deleteAsset(item, tile) {
  const frame = tile.querySelector(".history-frame");
  const yes = await UI.confirm(frame, {message: "Delete permanently?", confirmLabel: "Yes", cancelLabel: "No", danger: true});
  if (!yes) return;
  const response = await fetch("/library/" + encodeURIComponent(item.name), {method: "DELETE"}).catch(() => null);
  if (!response?.ok) {
    // Show the failure on the card itself: the canvas status chip is hidden when no image is open.
    const message = !response ? "Server not reachable."
      : response.status === 405 ? "Restart the server to enable deleting."
      : (await response.text()) || `Delete failed (${response.status}).`;
    historyStatus.textContent = message;
    statusText.textContent = message;
    frame.append(UI.el("div", {class: "confirm", role: "alert"}, UI.el("p", {text: message})));
    setTimeout(() => frame.querySelector(":scope > .confirm")?.remove(), 3500);
    return;
  }
  UI.store.set(HISTORY_CACHE, UI.store.get(HISTORY_CACHE, []).filter((cached) => cached.name !== item.name));
  tile.classList.add("removing");
  setTimeout(() => tile.remove(), 300);
  if (shown?.name === item.name) {
    // The canvas showed the deleted upscale: keep the local source image, drop the result.
    if (shown.target === "original") {
      // No source was loaded, so the deleted image itself was on the canvas: clear it.
      file = undefined;
      stage.hidden = true;
      byId("placeholder").hidden = false;
      byId("zoom-tools").hidden = true;
      byId("hud-top").hidden = true;
      dropzone.classList.remove("has-image", "can-pan");
      byId("file-name").textContent = "Choose image";
      byId("source-detail").textContent = "PNG, JPEG or WebP";
      byId("source-thumb").classList.remove("has-image");
      byId("source-thumb").style.backgroundImage = "";
    }
    shown = undefined;
    uploadedImage = undefined;
    currentAsset = undefined;
    original.classList.remove("cutout");
    result.classList.remove("cutout");
    showResult();
    updateControls();
  }
  statusText.textContent = "Deleted " + (item.source_name || item.name);
}

function renderHistory(items, {append = false, freshName} = {}) {
  const tiles = items.map((item, i) => historyTile(item, i, item.name === freshName));
  if (append) historyList.append(...tiles);
  else historyList.replaceChildren(...tiles);
  if (!append && !items.length) historyList.append(UI.el("li", {class: "history-empty", text: "No upscales yet"}));
}

async function loadHistory(reset = true, freshName) {
  if (reset) {
    historyGeneration++;
    historyLoading = false;
  } else if (historyLoading || historyNext == null) {
    return;
  }
  const generation = historyGeneration;
  historyLoading = true;
  if (!reset) historyStatus.textContent = "Loading…";
  try {
    const page = await json("/library?offset=" + (reset ? 0 : historyNext));
    if (generation !== historyGeneration) return;
    if (freshName) currentAsset = freshName;
    renderHistory(page.items, {append: !reset, freshName});
    if (reset) UI.store.set(HISTORY_CACHE, page.items);
    historyNext = page.next;
    historyStatus.textContent = "";
  } catch {
    if (generation === historyGeneration) historyStatus.textContent = "Could not load history.";
    return;
  } finally {
    if (generation === historyGeneration) historyLoading = false;
  }
  // Keep loading pages while the end of the list is still on screen (tall panels, short pages).
  requestAnimationFrame(fillHistory);
}

function fillHistory() {
  if (historyNext == null || historyLoading) return;
  const view = historyScroll.getBoundingClientRect();
  if (historySentinel.getBoundingClientRect().top < view.bottom + 400) loadHistory(false);
}

new IntersectionObserver((entries) => {
  if (entries.some((entry) => entry.isIntersecting)) loadHistory(false);
}, {root: historyScroll, rootMargin: "0px 0px 400px 0px"}).observe(historySentinel);
// Backup trigger: a cheap position check on scroll and resize.
historyScroll.addEventListener("scroll", fillHistory, {passive: true});
window.addEventListener("resize", fillHistory);

function markCurrent() {
  for (const button of historyList.querySelectorAll(".history-item")) {
    button.classList.toggle("current", button.dataset.name === currentAsset);
  }
}

async function openAsset(item) {
  if (busy) return;
  const url = "/library/" + encodeURIComponent(item.name);
  currentAsset = item.name;
  markCurrent();
  statusText.textContent = "Opening " + item.name + "…";
  if (item.source) {
    try {
      const response = await fetch(url + "/source");
      if (!response.ok) throw new Error();
      const blob = await response.blob();
      // Older upscales did not record the original filename; name them after the upscale instead.
      const name = item.source_name || item.name.replace(/_\.png$/, "") + " · source";
      await chooseImage(new File([blob], name, {type: blob.type}));
      uploadedImage = item.source;
    } catch {
      item = {...item, source: null};
    }
  }
  if (!item.source) {
    file = undefined;
    uploadedImage = undefined;
    showResult();
    showPreview(url);
    byId("file-name").textContent = item.name;
    download.hidden = false;
    download.href = url + "?download=1";
    setShown(item.name, url, item.cutout, "original");
    statusText.textContent = "Source image unavailable";
    updateControls();
    return;
  }
  if (item.factor) form.querySelector(`input[name="factor"][value="${item.factor}"]`).checked = true;
  if (item.creativity != null && !protect.checked) creativity.value = String(item.creativity);
  if (item.notes) notes.value = item.notes;
  result.src = url;
  try {
    await result.decode();
    showResult(url);
    setShown(item.name, url, item.cutout, "result");
    revealResult();
    statusText.textContent = item.name;
  } catch {
    showResult(url, false);
    setShown(item.name, url, item.cutout, null);
    statusText.textContent = "Too large to preview. Download it instead.";
  }
  updateControls();
}

byId("history-refresh").addEventListener("click", () => {
  historyScroll.scrollTop = 0;
  loadHistory(true);
});

/* ---------- Stop server ---------- */
byId("server-stop").addEventListener("click", async (event) => {
  const anchor = event.currentTarget.parentElement;
  const message = busy ? "An upscale is running. Stop the server anyway?" : "Stop the server?";
  if (!await UI.confirm(anchor, {message, confirmLabel: "Stop", cancelLabel: "Cancel", danger: true, popover: true})) return;
  const response = await fetch("/shutdown", {method: "POST"}).catch(() => null);
  if (!response?.ok) {
    statusText.textContent = response?.status === 404
      ? "Restart the server once to enable this button." : (await response?.text()) || "Could not stop the server.";
    historyStatus.textContent = statusText.textContent;
    return;
  }
  byId("server-stopped").hidden = false;
});
byId("server-reload").addEventListener("click", () => location.reload());

/* ---------- Saved preferences (localStorage) ---------- */
const prefs = UI.store.get("prefs", {});

function savePrefs() {
  UI.store.set("prefs", {
    history: !document.querySelector(".workbench").classList.contains("no-history"),
    factor: selectedFactor(),
    creativity: creativity.value,
    loupePower,
  });
}

function setHistoryOpen(open) {
  document.querySelector(".workbench").classList.toggle("no-history", !open);
  byId("history-toggle").setAttribute("aria-pressed", String(open));
}

byId("history-toggle").addEventListener("click", () => {
  setHistoryOpen(document.querySelector(".workbench").classList.contains("no-history"));
  savePrefs();
});
form.addEventListener("change", savePrefs);
for (const button of presets) button.addEventListener("click", savePrefs);

if (prefs.history === false) setHistoryOpen(false);
if (["1", "2", "4"].includes(prefs.factor)) form.querySelector(`input[name="factor"][value="${prefs.factor}"]`).checked = true;
if (/^[0-8]$/.test(prefs.creativity ?? "")) creativity.value = prefs.creativity;
if (prefs.loupePower >= 1.5 && prefs.loupePower <= 24) loupePower = prefs.loupePower;
updateControls();

// Show the last known history instantly, then refresh it from the server.
renderHistory(UI.store.get(HISTORY_CACHE, []));
loadHistory();
checkEngine();

/* ---------- Background removal (BiRefNet) ---------- */
function setShown(name, url, cutoutName, target) {
  shown = {name, url, target, cut: false,
    cutoutUrl: cutoutName ? "/library/" + encodeURIComponent(cutoutName) : null};
  original.classList.remove("cutout");
  result.classList.remove("cutout");
  updateBgTools();
}

// Looks elements up each time: updateControls() can run before this part of the script has.
function updateBgTools() {
  const bgTools = byId("bg-tools");
  const bgRemove = byId("bg-remove");
  bgTools.hidden = !shown || busy || editingMask;
  if (bgTools.hidden) return;
  byId("bg-toggle").hidden = !shown.cutoutUrl;
  bgRemove.hidden = Boolean(shown.cutoutUrl);
  bgRemove.disabled = bgBusy || !ready;
  bgRemove.classList.toggle("working", bgBusy);
  bgRemove.lastElementChild.textContent = bgBusy ? "Removing background…" : "Remove background";
  byId("bg-keep").setAttribute("aria-pressed", String(!shown.cut));
  byId("bg-cut").setAttribute("aria-pressed", String(shown.cut));
}

async function showCutout(on) {
  if (!shown || (on && !shown.cutoutUrl)) return;
  const current = shown;
  const url = on ? current.cutoutUrl : current.url;
  current.cut = on;
  download.href = url + "?download=1";
  updateBgTools();
  const image = current.target === "result" ? result : current.target === "original" ? original : null;
  if (!image) return;
  image.src = url;
  try { await image.decode(); } catch { /* keep the previous frame */ }
  if (shown !== current) return;
  image.classList.toggle("cutout", on);
  loupe.dataset.src = "";
  drawPreview();
}

async function removeBackground() {
  if (!shown || bgBusy || busy) return;
  const current = shown;
  bgBusy = true;
  preview.classList.add("bg-working");
  updateBgTools();
  statusText.textContent = "Removing background…";
  try {
    const {id} = await json("/library/" + encodeURIComponent(current.name) + "/cutout", {method: "POST"});
    for (;;) {
      const job = await json("/jobs/" + id);
      if (job.state === "failed" || job.state === "cancelled") throw new Error(job.message || "Background removal failed.");
      if (job.state === "queued") statusText.textContent = `Waiting in queue · ${job.ahead} ahead`;
      if (job.state === "running") statusText.textContent = "Removing background…";
      if (job.state === "complete") {
        current.cutoutUrl = job.url;
        break;
      }
      await new Promise((resolve) => setTimeout(resolve, 700));
    }
    if (shown === current) {
      await showCutout(true);
      statusText.textContent = "Background removed";
    }
  } catch (error) {
    statusText.textContent = error.message;
  } finally {
    bgBusy = false;
    preview.classList.remove("bg-working");
    updateBgTools();
  }
}

byId("bg-remove").addEventListener("click", removeBackground);
byId("bg-keep").addEventListener("click", () => showCutout(false));
byId("bg-cut").addEventListener("click", () => showCutout(true));
