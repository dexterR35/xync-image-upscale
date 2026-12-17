const byId = (id) => document.getElementById(id);
const picker = byId("media-file");
const form = byId("settings");
const dropzone = byId("dropzone");
const stage = byId("stage");
const original = byId("original");
const result = byId("result");
const divider = byId("divider");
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
const exportMenu = byId("export-menu");
const exportMode = byId("export-mode");
const exportStatus = byId("export-status");
const exportButtons = [...exportMenu.querySelectorAll("[data-export]")];
let exportSource;
let exportSizes;
let exporting = false;
const run = byId("run");
const statusText = byId("status");
const cancelRun = byId("cancel-run");
const preview = dropzone.closest(".preview");
let file;
let uploadedImage;
let selection = 0;
let sourceUrl;
let ready = false;
let busy;
let previewLoading = false;
let upscaleProgress;
let lastEngineMessage;
let editingMask = false;
let erasing = false;
let maskHasPaint = false;
// The upscale on the canvas, for background removal: {name, url, cutoutUrl, target, cut}.
// target is the <img> showing it ("result", "original" when there is no source, or null when too large to preview).
let shown;
let tool = "upscale";
const toolTabs = [...document.querySelectorAll(".tool-tabs [data-tool]")];
const blurResult = byId("deblur-use-result");
const blurModes = {
  auto: ["Auto", "Let DeMoE choose the blur type."],
  defocus: ["Defocus", "For missed focus or soft lens blur."],
  low_light: ["Low-Light", "For blur in dim or night photos."],
  global_motion: ["Global-Motion", "For camera shake across the photo."],
  synth_global_motion: ["Synth-Global-Motion", "Use the expert trained on simulated camera shake."],
  local_motion: ["Local-Motion", "For movement in part of the frame."],
};
const selectedBlur = () => form.querySelector('input[name="blur"]:checked').value;
const deblurAsset = () => shown && (blurResult.checked || !file) ? shown : null;
const upscaleDeblur = byId("upscale-deblur");
const upscaleBlurMode = byId("upscale-deblur-mode");
const upscaleBlurOrder = () => form.querySelector('input[name="upscale-deblur-order"]:checked').value;

const selectedFactor = () => form.querySelector('input[name="factor"]:checked').value;
const uploadFormats = "PNG, JPEG, WebP, BMP or AVIF";
const edgeLimit = 25000;
const outputTooLarge = () => file && Math.max(originalPixels?.width || original.naturalWidth,
  originalPixels?.height || original.naturalHeight) * Number(selectedFactor()) >= edgeLimit;

const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
let view;
let originalPixels;
let resultPixels;

// Keep only the visible native-resolution crop over each lightweight overview.
// The crop stays anchored to the image while a new pan/zoom request is pending.
function detailLayer(id) {
  const layer = byId(id);
  let key = "", pending, timer, loading = false;
  async function load() {
    if (loading || !pending) return;
    loading = true;
    const request = pending;
    pending = null;
    try {
      const image = await decodeImage(request.url);
      if (key !== request.url) return;
      image.alt = "";
      Object.assign(image.style, request.style);
      layer.replaceChildren(image);
    } catch {
      // The overview remains usable if the file disappears during a detail request.
      if (key === request.url) key = "";
    } finally {
      loading = false;
      if (pending) load();
    }
  }
  return (pixels, overview) => {
    const scaled = pixels?.url && view && !stage.hidden && !overview.hidden && !editingMask && !busy &&
      overview.naturalWidth && pixels.width > overview.naturalWidth &&
      view.width * devicePixelRatio > overview.naturalWidth;
    if (!scaled) {
      clearTimeout(timer);
      key = ""; pending = null;
      layer.replaceChildren();
      delete layer.dataset.source;
      return;
    }
    if (layer.dataset.source !== pixels.url) layer.replaceChildren();
    layer.dataset.source = pixels.url;
    const {left, top, width, height, canvasWidth, canvasHeight} = view;
    const x = Math.max(0, Math.floor(-left * pixels.width / width));
    const y = Math.max(0, Math.floor(-top * pixels.height / height));
    const w = Math.min(pixels.width, Math.ceil((canvasWidth - left) * pixels.width / width)) - x;
    const h = Math.min(pixels.height, Math.ceil((canvasHeight - top) * pixels.height / height)) - y;
    // Ask only for as many pixels as the screen shows: real upscale pixels at 100% and above.
    const screenWidth = Math.ceil(w * width / pixels.width * devicePixelRatio);
    const url = pixels.url + "?region=" + [x, y, w, h].join(",") + "&width=" + Math.max(1, Math.min(w, screenWidth));
    if (key === url || w <= 0 || h <= 0) return;
    key = url;
    pending = {url, style: {left: 100*x/pixels.width+"%", top: 100*y/pixels.height+"%",
      width: 100*w/pixels.width+"%", height: 100*h/pixels.height+"%"}};
    clearTimeout(timer);
    timer = setTimeout(load, 60);
  };
}
const originalDetail = detailLayer("original-detail");
const resultDetail = detailLayer("result-detail");

const canvas = UI.previewCanvas({
  dimensions: () => ({width: original.naturalWidth, height: original.naturalHeight,
    nativeWidth: (result.hidden ? originalPixels?.width || original.naturalWidth
      : resultPixels?.width || result.naturalWidth) || original.naturalWidth}),
  onDraw: current => {
    view = current;
    originalDetail(originalPixels, original);
    resultDetail(resultPixels, result);
  },
  canDrag: () => !busy && !previewLoading,
  paint: {
    active: () => editingMask, stroke: strokeMask,
    finish: () => { maskHasPaint = hasMaskPaint(); updateControls(); },
  },
  altWheel: event => {
    if (!loupeOn || !event.altKey) return false;
    loupePower = clamp(loupePower * (event.deltaY < 0 ? 1.25 : 0.8), 1.5, 24);
    savePrefs();
    updateLoupe(event);
    return true;
  },
});
const {draw: drawPreview, resetZoom, resetSplit: resetComparison} = canvas;
const loading = UI.canvasLoading();

function updateControls() {
  const processing = Boolean(busy);
  const factor = selectedFactor();
  byId("scale-note").textContent = {
    "1": "Enhance at the original size.",
    "2": "Double the image dimensions.",
    "4": "Quadruple the image dimensions."
  }[factor];
  if (tool === "upscale" && outputTooLarge()) {
    byId("scale-note").textContent = "The result would reach 25,000 pixels. Lower the scale or reduce the source dimensions.";
  }
  const masked = protect.checked;
  byId("standard-creativity").hidden = masked;
  byId("masked-creativity").hidden = !masked;
  byId("mask-settings").hidden = !masked;
  for (const slider of [creativity, baseCreativity, protectCreativity]) {
    form.querySelector('output[for="' + slider.id + '"]').value = slider.value;
  }
  creativity.disabled = processing || masked;
  baseCreativity.disabled = processing || !masked;
  protectCreativity.disabled = processing || !masked;
  feather.disabled = processing || !masked || tool !== "upscale";
  editMask.disabled = processing || previewLoading || !file || !masked;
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
  const deblurring = tool === "deblur";
  const removing = tool === "background";
  byId("upscale-deblur-options").hidden = !upscaleDeblur.checked;
  byId("upscale-deblur-hint").textContent = upscaleBlurOrder() === "before"
    ? "Recommended for a blurry source. Processes fewer pixels."
    : "Deblurs the finished upscale. This can take longer.";
  byId("deblur-input").hidden = !deblurring || !shown || !file;
  byId("deblur-hint").textContent = blurModes[selectedBlur()][1];
  if (removing) run.textContent = busy === "background" ? "Removing background…" : shown?.cutoutUrl ? "Show cutout" : "Remove background";
  else if (deblurring) run.textContent = busy === "deblur" ? "Deblurring…" : "Deblur " + (deblurAsset() ? "result" : "image");
  else run.textContent = busy === "upscale" ? upscaleDeblur.checked ? "Upscale + deblur…" : "Upscaling…"
    : (upscaleDeblur.checked ? "Upscale + deblur · " : "Upscale image · ") + factor + "×";
  run.disabled = processing || previewLoading || (removing ? (!file && !shown) || shown?.cut : deblurring ? (!file && !deblurAsset())
    : !ready || !file || outputTooLarge() || (masked && !maskHasPaint));
  updateBgTools();
  for (const tab of toolTabs) tab.disabled = processing && !canLeaveCanvas();
}

function formatDimensions() {
  if (!original.naturalWidth || stage.hidden) {
    byId("target-size").textContent = "—";
    byId("run-estimate").textContent = "";
    return;
  }
  const width = originalPixels?.width || original.naturalWidth;
  const height = originalPixels?.height || original.naturalHeight;
  const rw = resultPixels?.width || result.naturalWidth;
  const rh = resultPixels?.height || result.naturalHeight;
  byId("source-detail").textContent = width + " × " + height + " px";
  const deblurring = tool === "deblur";
  const factor = tool === "upscale" ? Number(selectedFactor()) : 1;
  const target = result.hidden ? width * factor + " × " + height * factor
    : rw + " × " + rh;
  byId("dimensions").textContent = !file && result.hidden ? width + " × " + height + " px"
    : width + " × " + height + " → " + target + " px";
  // The sidebar estimates the next operation. The canvas describes the displayed result.
  const useOriginal = tool === "upscale" || result.hidden || (deblurring && !deblurAsset());
  const outW = useOriginal ? width * (file ? factor : 1) : rw;
  const outH = useOriginal ? height * (file ? factor : 1) : rh;
  byId("target-size").textContent = "Output " + outW + " × " + outH;
  byId("run-estimate").textContent = (outW * outH / 1e6).toFixed(1) + " MP";
}

function fillRange(range) {
  const min = Number(range.min), max = Number(range.max);
  range.style.setProperty("--fill", ((Number(range.value) - min) / (max - min) * 100) + "%");
}

function sizeLabel(bytes) {
  return bytes >= 100000 ? (bytes / 1e6).toFixed(2) + " MB" : Math.ceil(bytes / 1000) + " kB";
}

function updateExportButtons() {
  for (const button of exportButtons) {
    const format = button.dataset.export;
    const size = exportSizes?.[format];
    button.disabled = exporting || !size;
    const target = size && exportMode.value === "adaptive" ? " · ≤ " + sizeLabel(size.bytes) : "";
    button.textContent = format.toUpperCase() + (size ? ` · ${size.width} × ${size.height}${target}` : "");
  }
  exportMode.disabled = exporting;
}

function selectDownload(url) {
  exportSource = url;
  exportSizes = null;
  exportMenu.open = false;
  exportMenu.hidden = download.hidden = !url;
  exportStatus.textContent = "";
  if (url) download.href = url + "?download=1";
  updateExportButtons();
}

exportMenu.addEventListener("toggle", async () => {
  if (!exportMenu.open || !exportSource || exportSizes) return;
  const url = exportSource;
  try {
    const sizes = await json(url + "/export");
    if (url !== exportSource) return;
    exportSizes = sizes;
    updateExportButtons();
  } catch (error) {
    if (url === exportSource) exportStatus.textContent = error.message;
  }
});
exportMenu.addEventListener("pointerdown", event => event.stopPropagation());
exportMenu.addEventListener("wheel", event => event.stopPropagation());
exportMode.addEventListener("change", updateExportButtons);
for (const button of exportButtons) {
  button.addEventListener("click", async () => {
    if (exporting || !exportSource) return;
    const url = exportSource;
    const format = button.dataset.export;
    exporting = true;
    updateExportButtons();
    exportStatus.textContent = `Encoding ${format.toUpperCase()}…`;
    try {
      const {id} = await json(url + "/export/" + format + "?mode=" + exportMode.value, {method: "POST"});
      const path = "/exports/" + id;
      while (true) {
        await new Promise(resolve => setTimeout(resolve, 1200));
        const job = await json(path);
        if (job.state === "failed") throw new Error(job.message);
        if (job.state !== "ready") continue;
        const link = document.createElement("a");
        link.download = job.filename;
        link.href = path + "?download=1";
        link.textContent = "Save " + format.toUpperCase() + " · " + sizeLabel(job.size);
        if (url === exportSource) exportStatus.replaceChildren(link);
        link.click();
        break;
      }
    } catch (error) {
      if (url === exportSource) exportStatus.textContent = error.message;
    } finally {
      exporting = false;
      updateExportButtons();
    }
  });
}

function showResult(url, compare = true) {
  if (!url) resultPixels = null;
  const comparing = Boolean(url && compare);
  result.hidden = !comparing;
  selectDownload(url);
  if (!comparing) result.removeAttribute("src");
  canvas.compare(comparing);
  formatDimensions();
}

function showPreview(url) {
  original.src = url;
  stage.hidden = false;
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
  drawPreview();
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
  const canvas = maskCanvas;
  const context = maskContext;
  const rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const scaleX = canvas.width / rect.width;
  const scaleY = canvas.height / rect.height;
  const x = (event.clientX - rect.left) * scaleX;
  const y = (event.clientY - rect.top) * scaleY;
  if (!last && (x < 0 || y < 0 || x >= canvas.width || y >= canvas.height)) return;
  const diameter = Number(byId("brush-size").value) * scaleX;
  context.globalCompositeOperation = erasing ? "destination-out" : "source-over";
  context.fillStyle = context.strokeStyle = "#ff51b8";
  context.lineWidth = diameter;
  context.lineCap = "round";
  context.beginPath();
  if (last) {
    context.moveTo(last.x, last.y);
    context.lineTo(x, y);
    context.stroke();
  } else {
    context.arc(x, y, diameter / 2, 0, 2 * Math.PI);
    context.fill();
  }
  return {x, y};
}

function hasMaskPaint() {
  const pixels = maskContext.getImageData(0, 0, maskCanvas.width, maskCanvas.height).data;
  for (let alpha = 3; alpha < pixels.length; alpha += 4) {
    if (pixels[alpha] > 0) return true;
  }
  return false;
}

async function uploadMask() {
  const body = await new Promise(resolve => maskCanvas.toBlob(resolve, "image/png"));
  if (!body) throw new Error("Could not encode the protection mask.");
  const result = await json("/mask", {method: "POST", body});
  return result.mask;
}

function setSourceImage(selected, url, image, pixels = null) {
  if (sourceUrl) URL.revokeObjectURL(sourceUrl);
  sourceUrl = url;
  originalPixels = pixels || {width: image.naturalWidth, height: image.naturalHeight};
  file = selected;
  shown = undefined;
  original.classList.remove("cutout");
  result.classList.remove("cutout");
  uploadedImage = undefined;
  showResult();
  resetMask(image.naturalWidth, image.naturalHeight);
  showPreview(url);
  byId("file-name").textContent = file.name;
  byId("file-name").title = file.name;
}

async function decodeImage(url) {
  const image = new Image();
  image.src = url;
  await image.decode();
  return image;
}

// Older servers and recently written files can lack an overview. Use the actual
// asset when reasonably sized, or its thumbnail for a very large result.
async function loadAssetPreview(url, width, height, source = false) {
  const endpoint = url + (source ? "/source-preview" : "/preview");
  try {
    return {image: await decodeImage(endpoint), display: endpoint, endpoint};
  } catch {
    const raw = source ? url + "/source" : url;
    const display = !source && width * height > 64000000 ? url + "/thumbnail" : raw;
    return {image: await decodeImage(display), display, endpoint: null};
  }
}

async function ensureUploadedImage() {
  if (uploadedImage) return uploadedImage;
  let body = file;
  if (file.fullSource) {
    const response = await fetch(file.fullSource);
    if (!response.ok) throw new Error("The original source is unavailable.");
    body = await response.blob();
  }
  uploadedImage = (await json("/upload", {method: "POST", body})).image;
  return uploadedImage;
}

function beginPreview(message) {
  const current = ++selection;
  previewLoading = true;
  showCanvasLoading(message);
  updateControls();
  return current;
}

function finishPreview(current) {
  if (selection !== current) return;
  previewLoading = false;
  showCanvasLoading();
  updateControls();
}

async function chooseImage(selected) {
  if (!selected || busy) return;
  const allowed = selected.type ? ["image/png", "image/jpeg", "image/webp", "image/bmp", "image/x-bmp",
    "image/x-ms-bmp", "image/avif"].includes(selected.type) : /\.(png|jpe?g|webp|bmp|avif)$/i.test(selected.name);
  if (!allowed || selected.size >= 30000000) {
    byId("hud-top").hidden = false;
    statusText.textContent = allowed ? "Reduce the file to under 30 MB before uploading." : "Choose a " + uploadFormats + " image.";
    return;
  }
  const current = beginPreview("Loading image…");
  const url = URL.createObjectURL(selected);
  try {
    const image = await decodeImage(url);
    if (current !== selection) return;
    if (Math.max(image.naturalWidth, image.naturalHeight) >= edgeLimit) {
      byId("hud-top").hidden = false;
      statusText.textContent = "Reduce the image to under 25,000 pixels on each side before uploading.";
      return;
    }
    currentAsset = undefined;
    markCurrent();
    setSourceImage(selected, url, image);
    setMaskEditing(tool === "upscale" && protect.checked);
    statusText.textContent = tool === "background" ? "Ready to remove background"
      : tool === "deblur" ? "Ready to deblur" : ready ? "Ready to upscale" : "Waiting for the engine";
  } catch {
    if (current === selection) {
      byId("hud-top").hidden = false;
      statusText.textContent = "This image could not be opened. Check the file format and reduce large images to under 25,000 pixels per side.";
    }
  } finally {
    if (sourceUrl !== url) URL.revokeObjectURL(url);
    finishPreview(current);
  }
}

async function json(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error((await response.text()) || `Request failed (${response.status}).`);
  return response.json();
}

async function checkEngine() {
  try {
    const info = await json("/status");
    byId("int8-option").hidden = !info.int8;
    if (info.ready && !info.int8) byId("use-int8").checked = false;
    if (tool === "upscale" && ready !== info.ready && file && !busy && !previewLoading && download.hidden) {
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

const updateLoadingMessage = loading.message;
const updateUpscaleProgress = loading.progress;

function setUpscalePhase(phase, elapsedMs = 0) {
  if (upscaleProgress.phase === phase) return;
  upscaleProgress.phase = phase;
  const running = phase === "running";
  upscaleProgress.started = running ? performance.now() - elapsedMs : undefined;
  loading.scanning(running);
  updateUpscaleProgress({upload: 0.02, queue: 0.08, running: 0.12, complete: 1}[phase]);
}

function showCanvasLoading(message = "", elapsed = false, elapsedMs = 0) {
  loading.show(message, {elapsed, elapsedMs, determinate: busy === "upscale", onTick: now => {
    if (upscaleProgress?.started !== undefined) {
      const runningFor = (now - upscaleProgress.started) / 1000;
      updateUpscaleProgress(0.12 + 0.83 * (1 - Math.exp(-runningFor / upscaleProgress.timeConstant)));
    }
  }});
}

function setBusy(operation, message, elapsedMs = 0) {
  busy = operation;
  const upscaling = busy === "upscale";
  loading.animate(upscaling, view, original.currentSrc || original.src);
  if (upscaling) {
    const outputMegapixels = (originalPixels?.width || original.naturalWidth) *
      (originalPixels?.height || original.naturalHeight) * Number(selectedFactor()) ** 2 / 1e6;
    upscaleProgress = {timeConstant: 10 + outputMegapixels * 3};
    setUpscalePhase(uploadedImage ? "queue" : "upload");
  } else {
    upscaleProgress = undefined;
  }
  for (const element of form.elements) element.disabled = Boolean(busy);
  picker.disabled = Boolean(busy);
  showCanvasLoading(message, Boolean(busy), elapsedMs);
  if (!busy) drawPreview();
  updateControls();
}

// One selected job owns the canvas. Other jobs keep running in the shared queue.
const imageQueue = UI.imageQueue;
const newImage = byId("queue-new");
let activeJob;

class Cancelled extends Error {}

async function cancelJob() {
  if (!activeJob || activeJob.cancelled || cancelRun.disabled) return;
  activeJob.cancelled = true;
  cancelRun.disabled = true;
  cancelRun.lastChild.textContent = "Cancelling…";
  upscaleProgress.started = undefined;
  preview.classList.remove("scanning");
  updateLoadingMessage("Cancelling…");
  // If the job was not created yet, the submit flow cancels it right after it is.
  if (activeJob.id) await requestCancel(activeJob.id);
}

async function requestCancel(id) {
  try {
    await imageQueue.cancel(id);
  } catch (error) {
    if (activeJob?.id !== id || activeJob.completing) return;
    activeJob.cancelled = false;
    // The next poll should restart progress tracking even if the state is still running.
    upscaleProgress.phase = undefined;
    cancelRun.disabled = false;
    cancelRun.lastChild.textContent = "Cancel";
    statusText.textContent = error.message || "Cancellation failed. Try again.";
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (tool === "background") {
    await removeBackground();
    return;
  }
  if (tool === "deblur") {
    await runDeblur();
    return;
  }
  if (!file || busy || previewLoading || !ready || outputTooLarge() || (protect.checked && !maskHasPaint)) return;
  const masked = protect.checked;
  const options = {
    factor: selectedFactor(), notes: notes.value,
    checkpoint: byId("use-int8").checked ? "int8" : "bf16",
    creativity: Number((masked ? baseCreativity : creativity).value),
    // Engine settings (precision, decode, tiling, attention) are fixed server-side at best quality.
    source_name: file.name,
    chroma_denoise: byId("chroma-denoise").checked,
  };
  if (upscaleDeblur.checked) {
    options.deblur_order = upscaleBlurOrder();
    options.deblur_mode = upscaleBlurMode.value;
  }
  if (masked) {
    options.creativity_protect = Number(protectCreativity.value);
    options.feather_px = Number(feather.value);
  }
  setMaskEditing(false);
  const run = activeJob = {cancelled: false};
  cancelRun.disabled = false;
  cancelRun.lastChild.textContent = "Cancel";
  setBusy("upscale", uploadedImage ? "Queueing upscale…" : "Uploading image…");
  try {
    await ensureUploadedImage();
    if (run.cancelled) throw new Cancelled();
    if (masked) {
      updateLoadingMessage("Preparing protection mask…");
      options.mask = await uploadMask();
      if (run.cancelled) throw new Cancelled();
    }
    setUpscalePhase("queue");
    updateLoadingMessage("Queueing upscale…");
    imageQueue.remember({...options, image: uploadedImage});
    const {id} = await json("/jobs", {
      method: "POST", keepalive: true, headers: {"Content-Type": "application/json", ...imageQueue.headers},
      body: JSON.stringify({...options, image: uploadedImage})
    });
    run.id = id;
    imageQueue.submitted({...options, image: uploadedImage, id});
    if (run.cancelled) {
      await requestCancel(id);
    }
    if (run.navigate) location.assign(run.navigate);
  } catch (error) {
    statusText.textContent = error instanceof Cancelled
      ? "Upscale cancelled" : error.message;
    releaseCanvas();
    imageQueue.refresh();
  }
});

// Navigating away during a large upload would abort the file transfer. Continue
// to the requested workspace as soon as the server has accepted the image job.
document.querySelector('.top-actions a[href="/video"]').addEventListener("click", event => {
  if (!activeJob || activeJob.id || event.ctrlKey || event.metaKey || event.shiftKey) return;
  event.preventDefault();
  activeJob.navigate = event.currentTarget.href;
  updateLoadingMessage("Opening video after the image is queued…");
});

function canLeaveCanvas() {
  return Boolean(activeJob?.id && !activeJob.completing && !imageQueue.legacy);
}

function releaseCanvas(keepSelection = false) {
  if (!keepSelection) imageQueue.release(activeJob.id);
  activeJob = undefined;
  newImage.hidden = true;
  setBusy();
}

newImage.addEventListener("click", () => {
  const chooser = document.createElement("input");
  chooser.type = "file";
  chooser.accept = picker.accept;
  chooser.onchange = () => {
    if (!chooser.files[0]) return;
    if (activeJob?.id) releaseCanvas();
    chooseImage(chooser.files[0]);
  };
  chooser.click();
});

async function updateCanvasJob(job) {
  const run = activeJob;
  if (!run || run.completing) return;
  if (!job) {
    statusText.textContent = "Job no longer in the queue. Check History for the result.";
    releaseCanvas();
    loadHistory();
    return;
  }
  if (imageQueue.active(job)) {
    newImage.hidden = imageQueue.legacy;
    for (const tab of toolTabs) tab.disabled = !canLeaveCanvas();
    const cancelling = run.cancelled || job.cancel_requested || imageQueue.cancelling(job.id);
    cancelRun.disabled = cancelling;
    cancelRun.lastChild.textContent = cancelling ? "Cancelling…" : "Cancel";
    if (cancelling) {
      loading.scanning(false);
      updateLoadingMessage("Cancelling…");
    } else if (job.state === "queued") {
      setUpscalePhase("queue");
      updateLoadingMessage(job.ahead ? `Waiting in queue · ${job.ahead} ahead` : "Waiting in queue…");
    } else {
      setUpscalePhase("running", Math.max(0, Date.now() - (job.started || job.created)));
      updateLoadingMessage(job.deblur_order
        ? `Upscale + deblur · ${job.deblur_order === "before" ? "before" : "after"}`
        : `Upscaling at ${job.factor}×…`);
    }
    return;
  }
  if (job.state !== "complete") {
    statusText.textContent = job.message || (job.state === "cancelled" ? "Upscale cancelled" : "Upscale failed.");
    releaseCanvas();
    return;
  }
  run.completing = true;
  cancelRun.disabled = true;
  newImage.hidden = true;
  for (const tab of toolTabs) tab.disabled = true;
  setUpscalePhase("complete");
  updateLoadingMessage("Loading result preview…");
  const message = job.deblur_order ? "Upscale and deblur complete" : "Upscale complete";
  if (!file) {
    // On an old server, only a finished result has a source preview.
    releaseCanvas();
    await openAsset({...job, kind: "upscale", source: job.image}, message);
  } else {
    const asset = await loadAssetPreview(job.url, job.width, job.height).catch(() => null);
    if (run !== activeJob) return;
    if (asset) {
      resultPixels = {width: job.width || asset.image.naturalWidth, height: job.height || asset.image.naturalHeight, url: asset.endpoint};
      result.src = asset.display;
    }
    showResult(job.url, Boolean(asset));
    setShown(job.name, job.url, null, asset ? "result" : null);
    if (asset) resetComparison();
    statusText.textContent = asset ? message : "PNG saved. Preview unavailable.";
    releaseCanvas();
  }
  loadHistory(true, job.name);
}

async function restoreJob(job) {
  if (activeJob?.id === job.id || (busy && !activeJob?.id)) return;
  if (activeJob) releaseCanvas();
  selectTool("upscale", false);
  imageQueue.remember(job);
  if (imageQueue.legacy && job.state === "complete") {
    imageQueue.release(job.id);
    await openAsset({...job, kind: "upscale", source: job.image}, "Upscale complete");
    return;
  }
  const current = beginPreview("Restoring upscale…");
  let url;
  try {
    if (imageQueue.legacy) {
      byId("file-name").textContent = job.source_name || "Image";
    } else {
      if (job.image === uploadedImage && file) {
        shown = undefined;
        showResult();
      } else {
        const source = await imageQueue.source(job.id);
        url = URL.createObjectURL(source);
        const image = await decodeImage(url);
        if (current !== selection) return;
        const selected = new File([source], job.source_name || job.image, {type: source.type});
        setSourceImage(selected, url, image);
        await original.decode();
        if (current !== selection) return;
      }
      uploadedImage = job.image;
      currentAsset = undefined;
      markCurrent();
    }
    if (["1", "2", "4"].includes(job.factor)) form.elements.factor.value = job.factor;
    if (job.creativity != null) creativity.value = job.creativity;
    byId("chroma-denoise").checked = Boolean(job.chroma_denoise);
    byId("use-int8").checked = job.checkpoint === "int8";
    upscaleDeblur.checked = Boolean(job.deblur_order);
    form.elements["upscale-deblur-order"].value = job.deblur_order || "before";
    upscaleBlurMode.value = job.deblur_mode || "auto";
    notes.value = job.notes || "";
    protect.checked = false;
    setMaskEditing(false);
  } catch {
    if (current !== selection) return;
    if (job.state === "complete") {
      imageQueue.release(job.id);
      await openAsset({...job, kind: "upscale", source: job.image}, "Upscale complete");
      return;
    }
    byId("hud-top").hidden = false;
    statusText.textContent = "Source unavailable. Select the job in the queue to retry.";
    return;
  } finally {
    if (url && url !== sourceUrl) URL.revokeObjectURL(url);
    finishPreview(current);
  }
  // A slow source download can finish after the user has switched to another tool.
  if (current !== selection || tool !== "upscale") return;
  activeJob = {id: job.id, cancelled: false};
  setBusy("upscale", "Checking upscale…", Math.max(0, Date.now() - job.created));
  updateCanvasJob(job);
  // The job may have finished while its original was downloading.
  if (imageQueue.active(job)) imageQueue.refresh();
}

let previouslyActive = new Set();
imageQueue.connect({
  open: restoreJob,
  update(jobs, chosen) {
    if (jobs.some(job => previouslyActive.has(job.id) && job.state === "complete" && job.id !== activeJob?.id)) {
      loadHistory();
    }
    previouslyActive = new Set(jobs.filter(imageQueue.active).map(job => job.id));
    if (activeJob?.id) updateCanvasJob(jobs.find(job => job.id === activeJob.id));
    else if (chosen && !selection && !busy) restoreJob(chosen);
  },
  offline(failures) {
    if (!activeJob?.id || activeJob.completing) return;
    updateLoadingMessage("Reconnecting to the queue…");
    if (failures >= 8) {
      statusText.textContent = "Connection lost. Select the job in the queue to resume.";
      releaseCanvas();
    }
  },
});

cancelRun.addEventListener("click", cancelJob);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !event.repeat && busy && activeJob) cancelJob();
});

picker.addEventListener("change", () => {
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
  chooseImage(event.dataTransfer.files[0]);
});
original.addEventListener("load", () => {
  drawPreview();
  formatDimensions();
});
result.addEventListener("load", () => { drawPreview(); formatDimensions(); });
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
  if (!loupeOn || !view || stage.hidden || busy || previewLoading || editingMask || canvas.dragging) {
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
  const detail = byId(image === result ? "result-detail" : "original-detail").firstElementChild;
  if (detail) {
    const crop = detail.getBoundingClientRect();
    const dx = event.clientX - crop.left, dy = event.clientY - crop.top;
    const margin = size / (2 * loupePower);
    if (dx >= margin && dy >= margin && dx < crop.width - margin && dy < crop.height - margin) {
      loupe.dataset.src = "";
      loupe.style.backgroundImage = `url("${detail.src}")`;
      loupe.style.backgroundSize = `${crop.width * loupePower}px ${crop.height * loupePower}px`;
      loupe.style.backgroundPosition = `${size / 2 - dx * loupePower}px ${size / 2 - dy * loupePower}px`;
    }
  }
  const pixels = image === result ? resultPixels : originalPixels;
  const native = Math.round(view.width * loupePower / (pixels?.width || image.naturalWidth) * 100);
  byId("loupe-label").textContent = (image === result ? result.alt : original.alt) + " · " + native + "%";
}

loupeToggle.addEventListener("click", () => setLoupe(!loupeOn));
dropzone.addEventListener("pointermove", updateLoupe);
dropzone.addEventListener("pointerleave", () => { loupe.hidden = true; });
document.addEventListener("keydown", (event) => {
  if (event.target.closest("input, textarea, select, dialog") || event.ctrlKey || event.metaKey) return;
  if (event.key === "l" || event.key === "L") setLoupe(!loupeOn);
  if (event.key === "f" || event.key === "F") resetZoom();
  if (event.key === "Escape" && loupeOn) setLoupe(false);
});
split.addEventListener("input", () => fillRange(split));
byId("brush-size").addEventListener("input", (event) => fillRange(event.target));
fillRange(split);
fillRange(byId("brush-size"));

/* ---------- History: infinite scroll, lazy thumbnails, cached first page ---------- */
const HISTORY_CACHE = "history.firstPage.v2";
const historyStatus = byId("history-status");
let currentAsset;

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
  UI.store.set(HISTORY_CACHE, UI.store.get(HISTORY_CACHE, []).filter((cached) => cached?.name !== item.name));
  imageQueue.refresh();
  tile.classList.add("removing");
  setTimeout(() => tile.remove(), 300);
  if (shown?.name === item.name) {
    // The canvas showed the deleted upscale: keep the local source image, drop the result.
    if (shown.target !== "result" || file?.fullSource) {
      // No source was loaded, so the deleted image itself was on the canvas: clear it.
      file = undefined;
      originalPixels = null;
      sourceUrl = null;
      original.removeAttribute("src");
      stage.hidden = true;
      byId("placeholder").hidden = false;
      byId("zoom-tools").hidden = true;
      byId("hud-top").hidden = true;
      dropzone.classList.remove("has-image", "can-pan");
      byId("file-name").textContent = "Choose image";
      byId("source-detail").textContent = uploadFormats;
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
  await loadHistory(true);
}

function loadHistory(reset = true, freshName) {
  if (freshName) currentAsset = freshName;
  return assetHistory.load(reset, freshName);
}

function markCurrent() {
  assetHistory.select(currentAsset);
}

async function openAsset(item, message, preferCut) {
  if (busy) return;
  const current = beginPreview("Loading History preview…");
  const url = "/library/" + encodeURIComponent(item.name);
  const cut = Boolean(item.cutout && (preferCut ?? UI.store.get("cut." + item.name, true)));
  const selected = cut ? "/library/" + encodeURIComponent(item.cutout) : url;
  const resultReady = loadAssetPreview(selected, item.width, item.height).catch(() => null);
  try {
    let source;
    if (item.source || item.source_asset) {
      try {
        const name = item.source_name || item.name.replace(/_\.png$/, "") + " · source";
        const {image, display, endpoint} = await loadAssetPreview(url, ...(item.source_size || [0, 0]), true);
        source = {file: {name, fullSource: url + "/source"}, image, display, pixels: {
          width: item.source_size?.[0] || image.naturalWidth,
          height: item.source_size?.[1] || image.naturalHeight, url: endpoint}};
      } catch {
        // A saved result is still viewable if its source was moved or deleted.
      }
    }
    const decoded = await resultReady;
    const display = decoded?.display;
    if (current !== selection) return;
    currentAsset = item.name;
    markCurrent();
    if (item.kind === "upscale") {
      byId("chroma-denoise").checked = Boolean(item.chroma_denoise);
      upscaleDeblur.checked = Boolean(item.deblur_order);
      const order = item.deblur_order === "after" ? "after" : "before";
      form.querySelector(`input[name="upscale-deblur-order"][value="${order}"]`).checked = true;
      upscaleBlurMode.value = Object.hasOwn(blurModes, item.deblur_mode) ? item.deblur_mode : "auto";
    }
    if (source) {
      setSourceImage(source.file, source.display, source.image, source.pixels);
      uploadedImage = item.source;
      if (item.factor) form.querySelector(`input[name="factor"][value="${item.factor}"]`).checked = true;
      if (item.creativity != null && !protect.checked) creativity.value = String(item.creativity);
      notes.value = item.notes || "";
    } else {
      if (sourceUrl) URL.revokeObjectURL(sourceUrl);
      sourceUrl = file = uploadedImage = undefined;
      originalPixels = {width: item.width, height: item.height, url: decoded?.endpoint};
      byId("file-name").textContent = byId("file-name").title = item.name;
      if (decoded) {
        showPreview(display);
      } else {
        original.removeAttribute("src");
        stage.hidden = true;
        view = undefined;
        dropzone.classList.remove("has-image", "can-pan");
        const thumb = byId("source-thumb");
        thumb.style.backgroundImage = "";
        thumb.classList.remove("has-image");
        byId("placeholder").hidden = false;
        byId("hud-top").hidden = false;
        byId("zoom-tools").hidden = true;
      }
    }
    setMaskEditing(false);
    const compare = Boolean(source && decoded);
    resultPixels = {width: item.width, height: item.height, url: decoded?.endpoint};
    if (compare) result.src = display;
    showResult(selected, compare);
    setShown(item.name, url, item.cutout, decoded ? (compare ? "result" : "original") : null, item.kind);
    shown.cut = cut;
    if (cut) byId("compare-labels").lastElementChild.textContent = "Removed";
    if (compare) resetComparison();
    else if (decoded) original.decode().then(() => recommendRestoration(original, url)).catch(() => {});
    statusText.textContent = !decoded ? "PNG saved. Preview unavailable."
      : message || (source ? item.name : "Original unavailable · showing saved result");
  } finally {
    finishPreview(current);
  }
}

/* ---------- Stop server ---------- */
byId("server-stop").addEventListener("click", async (event) => {
  const anchor = event.currentTarget.parentElement;
  const message = busy ? "Image processing is running. Stop the server anyway?" : "Stop the server?";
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

const assetHistory = UI.historyPanel({fetchPage: offset => json("/library?offset=" + offset),
  onOpen: openAsset, onDelete: deleteAsset, cacheKey: HISTORY_CACHE, empty: "No saved images yet",
  open: prefs.history !== false, onToggle: savePrefs});
form.addEventListener("change", savePrefs);
for (const button of presets) button.addEventListener("click", savePrefs);

if (["1", "2", "4"].includes(prefs.factor)) form.querySelector(`input[name="factor"][value="${prefs.factor}"]`).checked = true;
if (/^[0-8]$/.test(prefs.creativity ?? "")) creativity.value = prefs.creativity;
if (prefs.loupePower >= 1.5 && prefs.loupePower <= 24) loupePower = prefs.loupePower;
updateControls();

loadHistory();
checkEngine();

/* ---------- Background removal (BiRefNet) ---------- */
function setShown(name, url, cutoutName, target, kind = "upscale") {
  shown = {name, url, target, cut: false,
    cutoutUrl: cutoutName ? "/library/" + encodeURIComponent(cutoutName) : null};
  original.classList.remove("cutout");
  result.classList.remove("cutout");
  const label = {background: "Keep", retouched: "Retouched", restored: "Restored", colorized: "Colorized", deblurred: "Deblurred", repaired: "Repaired"}[kind] || "Upscaled";
  shown.label = label;
  byId("compare-labels").lastElementChild.textContent = label;
  result.alt = label + " image";
  if (target === "result") recommendRestoration(kind === "upscale" ? original : result, url);
  updateControls();
}

// Looks elements up each time: updateControls() can run before this part of the script has.
function updateBgTools() {
  const bgTools = byId("bg-tools");
  const bgRemove = byId("bg-remove");
  byId("export-version-label").hidden = byId("export-version").hidden = !shown?.cutoutUrl;
  byId("export-version").value = shown?.cut ? "removed" : "keep";
  byId("export-version").disabled = Boolean(busy) || previewLoading;
  download.textContent = shown?.cut ? "Download cutout PNG" : "Original PNG";
  bgTools.hidden = !shown || Boolean(busy) || previewLoading || editingMask;
  byId("photo-tools").hidden = bgTools.hidden;
  if (bgTools.hidden) return;
  const restore = byId("photo-restore");
  const pixels = shown.target === "original" ? originalPixels : resultPixels;
  const tooLarge = pixels && pixels.width * pixels.height > 64000000;
  restore.disabled = byId("photo-retouch").disabled = Boolean(tooLarge);
  byId("photo-retouch").title = tooLarge ? "Photo editing supports up to 64 megapixels." : "";
  restore.classList.toggle("recommended", Boolean(shown.monochrome));
  restore.title = tooLarge ? "Photo editing supports up to 64 megapixels."
    : shown.monochrome ? "Recommended for this black-and-white photo" : "";
  byId("bg-toggle").hidden = !shown.cutoutUrl;
  bgRemove.hidden = Boolean(shown.cutoutUrl) || tool === "background";
  bgTools.hidden = bgRemove.hidden && !shown.cutoutUrl;
  bgRemove.disabled = Boolean(busy);
  byId("bg-keep").setAttribute("aria-pressed", String(!shown.cut));
  byId("bg-cut").setAttribute("aria-pressed", String(shown.cut));
}

async function applyCutout(current, on, token) {
  const url = on ? current.cutoutUrl : current.url;
  const image = current.target === "result" ? result : current.target === "original" ? original : null;
  const pixels = current.target === "result" ? resultPixels : originalPixels;
  let asset;
  if (image) {
    try {
      asset = await loadAssetPreview(url, pixels?.width, pixels?.height);
    } catch {
      // The saved result can become visible in History before its preview is ready.
      if (token !== selection) return;
      const thumbnail = url + "/thumbnail";
      try {
        await decodeImage(thumbnail);
        asset = {display: thumbnail, endpoint: url + "/preview"};
      } catch {
        throw new Error("Could not display this background version. Reopen the result from History to reload it.");
      }
    }
  }
  if (selection !== token) return;
  current.cut = on;
  UI.store.set("cut." + current.name, on);
  byId("compare-labels").lastElementChild.textContent = on ? "Removed" : current.label;
  selectDownload(url);
  if (image) {
    if (pixels) pixels.url = asset.endpoint;
    image.src = asset.display;
    image.classList.toggle("cutout", on);
  }
  loupe.dataset.src = "";
  drawPreview();
}

async function showCutout(on) {
  if (!shown || busy || (on && !shown.cutoutUrl)) return;
  const current = beginPreview("Loading background preview…");
  try {
    await applyCutout(shown, on, current);
    if (selection === current) statusText.textContent = on ? "Background removed" : "Background kept";
  } catch (error) {
    if (selection === current) statusText.textContent = error.message;
  } finally {
    finishPreview(current);
  }
}

async function removeBackground() {
  if ((!shown && !file) || busy || previewLoading) return;
  if (shown?.cutoutUrl) { await showCutout(true); return; }
  const current = shown;
  let parent;
  setBusy("background", "Queueing background removal…");
  try {
    const reply = current ? await json(current.url + "/cutout", {method: "POST"})
      : await json("/cutout", {method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({image: await ensureUploadedImage(), source_name: file.name})});
    let cutoutUrl = reply.url;
    while (!cutoutUrl) {
      const job = await json("/jobs/" + reply.id);
      if (job.state === "failed" || job.state === "cancelled") throw new Error(job.message || "Background removal failed.");
      if (job.state === "queued") updateLoadingMessage(job.ahead ? `Waiting in queue · ${job.ahead} ahead` : "Waiting in queue…");
      if (job.state === "running") updateLoadingMessage("Removing background…");
      if (job.state === "complete") {
        cutoutUrl = job.url;
        break;
      }
      await new Promise((resolve) => setTimeout(resolve, 700));
    }
    updateLoadingMessage("Loading background preview…");
    if (current) {
      current.cutoutUrl = cutoutUrl;
      await applyCutout(current, true, selection);
    } else {
      parent = {...reply.item, cutout: decodeURIComponent(cutoutUrl.split("/").pop())};
      UI.store.set("cut." + parent.name, true);
    }
    loadHistory(true, current?.name || parent.name);
    statusText.textContent = "Background removed";
  } catch (error) {
    statusText.textContent = error.message;
  } finally {
    setBusy();
  }
  if (parent) await openAsset(parent, "Background removed", true);
}

byId("bg-remove").addEventListener("click", removeBackground);
byId("bg-keep").addEventListener("click", () => showCutout(false));
byId("bg-cut").addEventListener("click", () => showCutout(true));
byId("export-version").addEventListener("change", async event => {
  const current = shown;
  await showCutout(event.target.value === "removed");
  if (shown === current) exportMenu.open = true;
});

function selectTool(next, resume = true) {
  if (canLeaveCanvas() && next !== "upscale") {
    releaseCanvas(true);
    statusText.textContent = "Upscale continues in the image queue.";
  }
  if (busy) return;
  tool = next;
  for (const tab of toolTabs) {
    const active = tab.dataset.tool === next;
    tab.setAttribute("aria-selected", String(active));
    tab.tabIndex = active ? 0 : -1;
    if (active) byId("tool-workspace").setAttribute("aria-labelledby", tab.id);
  }
  for (const card of form.querySelectorAll("[data-tool-panel]")) card.hidden = card.dataset.toolPanel !== next;
  if (next !== "upscale") setMaskEditing(false);
  updateControls();
  const selected = imageQueue.focused;
  if (resume && next === "upscale" && selected && selected.image === uploadedImage) restoreJob(selected);
}

async function runDeblur() {
  if (busy || previewLoading) return;
  const asset = deblurAsset();
  if (!asset && !file) return;
  const mode = selectedBlur();
  setBusy("deblur", asset || uploadedImage ? "Deblurring with DeMoE…" : "Uploading image…");
  let item;
  try {
    let input;
    if (asset) {
      const base = asset.cut ? asset.cutoutUrl : asset.url;
      input = {asset: decodeURIComponent(base.split("/").pop()), source_name: asset.name};
    } else {
      await ensureUploadedImage();
      input = {image: uploadedImage, source_name: file.name};
    }
    updateLoadingMessage("Deblurring with DeMoE…");
    item = await json("/deblur", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({...input, mode}),
    });
  } catch (error) {
    statusText.textContent = error.message;
  } finally {
    setBusy();
  }
  if (!item) return;
  const expert = blurModes[item.deblur_expert]?.[0];
  await openAsset(item, mode === "auto" && expert ? "Deblurred · Auto chose " + expert : "Deblurred photo saved");
  loadHistory(true, item.name);
}

for (const [index, tab] of toolTabs.entries()) {
  tab.addEventListener("click", () => selectTool(tab.dataset.tool));
  tab.addEventListener("keydown", event => {
    const offsets = {ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: toolTabs.length - 1};
    if (!(event.key in offsets)) return;
    event.preventDefault();
    const next = toolTabs[(offsets[event.key] + toolTabs.length) % toolTabs.length];
    next.focus();
    selectTool(next.dataset.tool);
  });
}
upscaleDeblur.addEventListener("change", updateControls);
for (const order of form.querySelectorAll('input[name="upscale-deblur-order"]')) {
  order.addEventListener("change", updateControls);
}
blurResult.addEventListener("change", updateControls);
for (const mode of form.querySelectorAll('input[name="blur"]')) mode.addEventListener("change", updateControls);
byId("deblur-example").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const mode = selectedBlur();
  if (busy) return;
  const current = beginPreview("Loading example…");
  button.disabled = true;
  try {
    const response = await fetch("/deblur/examples/" + mode);
    if (!response.ok) throw new Error(await response.text());
    const image = await response.blob();
    if (tool !== "deblur" || busy || selection !== current || selectedBlur() !== mode) return;
    await chooseImage(new File([image], blurModes[mode][0] + " example.png", {type: "image/png"}));
  } catch (error) {
    if (selection === current) {
      byId("hud-top").hidden = false;
      statusText.textContent = error.message || "Could not load the example.";
    }
  } finally {
    finishPreview(current);
    button.disabled = Boolean(busy);
  }
});

function recommendRestoration(image, url) {
  if (shown?.url !== url || !image.naturalWidth) return;
  const sample = document.createElement("canvas");
  sample.width = sample.height = 96;
  const context = sample.getContext("2d");
  context.drawImage(image, 0, 0, 96, 96);
  const pixels = context.getImageData(0, 0, 96, 96).data;
  let visible = 0;
  let grey = 0;
  for (let i = 0; i < pixels.length; i += 4) {
    if (pixels[i + 3] <= 32) continue;
    visible++;
    const [r, g, b] = [pixels[i], pixels[i + 1], pixels[i + 2]];
    if (Math.max(r, g, b) - Math.min(r, g, b) <= 16) grey++;
  }
  shown.monochrome = visible > 0 && grey / visible >= 0.97;
  updateBgTools();
}

/* ---------- Photo editor ---------- */
const photoEditor = byId("photo-editor");
const photoBefore = byId("photo-before");
const photoAfter = byId("photo-after");
const photoFrame = byId("photo-frame");
const photoStage = byId("photo-stage");
const photoDivider = byId("photo-divider");
const photoZoomIn = byId("photo-zoom-in");
const photoZoomOut = byId("photo-zoom-out");
const photoNative = byId("photo-zoom-native");
const photoStatus = byId("photo-status");
const photoSave = byId("photo-save");
const photoAuto = byId("photo-auto");
const photoClose = byId("photo-close");
const photoRegions = byId("photo-regions");
const photoProgress = byId("photo-progress");
const photoProgressText = byId("photo-progress-text");
const restoreModes = [...photoEditor.querySelectorAll('[name="restore-mode"]')];
let photoEdit;
let photoTimer;
let photoRequest;
let photoUrl;
let photoLocked = false;
let photoView;
let photoDrag;

function photoSetting(id, label, min, max, parent, colorOnly = false) {
  const attributes = {min, max, step: 1, value: 0};
  const range = UI.el("input", {...attributes, id, type: "range"});
  const number = UI.el("input", {...attributes, type: "number", "aria-label": label + " value"});
  const row = UI.el("div", {class: "photo-setting"}, UI.el("label", {for: id, text: label}), number, range);
  if (colorOnly) row.dataset.colorOnly = "";
  parent.prepend(row);
  const set = (value) => {
    range.value = clamp(Math.round(value), min, max);
    number.value = range.value;
    fillRange(range);
  };
  const change = (value, clampValue) => {
    if (!Number.isFinite(value) || (!clampValue && (value < min || value > max))) return;
    set(value);
    photoRegions.checked = false;
    updatePhotoSettings();
    schedulePhotoPreview();
  };
  range.addEventListener("input", () => change(range.valueAsNumber, true));
  number.addEventListener("input", () => change(number.valueAsNumber, false));
  number.addEventListener("change", () => {
    const value = Number.isFinite(number.valueAsNumber) ? number.valueAsNumber : range.valueAsNumber;
    if (value !== range.valueAsNumber) change(value, true);
    else number.value = range.value;
  });
  number.addEventListener("keydown", (event) => {
    if (event.key === "Enter") number.blur();
  });
  return {set, value: () => range.valueAsNumber};
}

const strength = photoSetting("photo-strength", "Auto retouch strength", 0, 100, byId("photo-auto-settings"));
const restoreInputs = byId("photo-restoration-inputs");
const color = photoSetting("photo-color", "Color intensity", 0, 150, restoreInputs, true);
const cleanup = photoSetting("photo-cleanup", "Scan cleanup", 0, 100, restoreInputs);
const adjustments = byId("photo-sliders");
const sliders = new Map(
  ["Warmth", "Saturation", "Highlights", "Shadows", "Contrast", "Exposure"].map((label) => {
    const key = label.toLowerCase();
    return [key, photoSetting("photo-" + key, label, -100, 100, adjustments, ["warmth", "saturation"].includes(key))];
  })
);
const faceColor = photoSetting("photo-face-color", "Face color", 0, 100, adjustments, true);

function resetPhotoSettings() {
  for (const slider of sliders.values()) slider.set(0);
  strength.set(0);
  byId("photo-auto-settings").hidden = true;
  photoRegions.checked = false;
  cleanup.set(45);
  color.set(100);
  faceColor.set(photoEdit.restoring ? 65 : 0);
  updatePhotoSettings();
}

function updatePhotoSettings() {
  const monochrome = photoEdit.restoring && !restoreModes[0].checked;
  byId("photo-color").closest(".photo-setting").hidden = monochrome;
  for (const row of adjustments.querySelectorAll("[data-color-only]")) {
    row.hidden = monochrome || (photoEdit.restoring && color.value() === 0);
  }
  byId("photo-after-label").textContent = photoEdit.restoring
    ? monochrome ? "Restored" : "Colorized"
    : photoRegions.checked ? "Adjustment regions" : "Retouched";
}

function drawPhotoCanvas() {
  if (!photoEdit || !photoEditor.open || !photoBefore.naturalWidth) return;
  const canvasWidth = photoFrame.clientWidth;
  const canvasHeight = photoFrame.clientHeight;
  if (!canvasWidth || !canvasHeight) return;
  const fit = Math.min(canvasWidth / photoBefore.naturalWidth, canvasHeight / photoBefore.naturalHeight);
  const fitWidth = photoBefore.naturalWidth * fit;
  const nativeWidth = photoUrl ? photoAfter.naturalWidth || photoBefore.naturalWidth : photoBefore.naturalWidth;
  const nativeZoom = nativeWidth / fitWidth;
  const minZoom = Math.min(nativeZoom, 1);
  const maxZoom = Math.max(nativeZoom, 16);
  photoEdit.zoom = clamp(photoEdit.zoom, minZoom, maxZoom);
  const width = fitWidth * photoEdit.zoom;
  const height = photoBefore.naturalHeight * fit * photoEdit.zoom;
  const limitX = Math.max(0, (width - canvasWidth) / 2);
  const limitY = Math.max(0, (height - canvasHeight) / 2);
  photoEdit.panX = clamp(photoEdit.panX, -limitX, limitX);
  photoEdit.panY = clamp(photoEdit.panY, -limitY, limitY);
  const left = (canvasWidth - width) / 2 + photoEdit.panX;
  const top = (canvasHeight - height) / 2 + photoEdit.panY;
  const visibleLeft = Math.max(0, left);
  const visibleTop = Math.max(0, top);
  const visibleWidth = Math.min(canvasWidth, left + width) - visibleLeft;
  const visibleHeight = Math.min(canvasHeight, top + height) - visibleTop;
  photoView = {canvasWidth, canvasHeight, visibleLeft, visibleWidth, minZoom, maxZoom, nativeZoom};
  Object.assign(photoStage.style, {width: width + "px", height: height + "px", left: left + "px", top: top + "px"});
  photoFrame.classList.toggle("can-pan", limitX > 0.5 || limitY > 0.5);
  byId("photo-zoom-level").value = photoEdit.zoom === 1 ? "Fit" : Math.round(width / nativeWidth * 100) + "%";
  photoZoomIn.disabled = photoLocked || photoEdit.zoom >= maxZoom;
  photoZoomOut.disabled = photoLocked || photoEdit.zoom <= minZoom;
  photoNative.disabled = photoLocked;
  const splitX = visibleLeft + visibleWidth * photoEdit.split / 100;
  photoStage.style.setProperty("--split", splitX - left + "px");
  Object.assign(photoDivider.style, {left: splitX + "px", top: visibleTop + "px", height: visibleHeight + "px"});
  photoDivider.setAttribute("aria-valuenow", Math.round(photoEdit.split));
}

function zoomPhoto(value, x = photoView.canvasWidth / 2, y = photoView.canvasHeight / 2) {
  const next = clamp(value, photoView.minZoom, photoView.maxZoom);
  const ratio = next / photoEdit.zoom;
  photoEdit.panX = photoEdit.panX * ratio + (x - photoView.canvasWidth / 2) * (1 - ratio);
  photoEdit.panY = photoEdit.panY * ratio + (y - photoView.canvasHeight / 2) * (1 - ratio);
  photoEdit.zoom = next;
  drawPhotoCanvas();
}

function openPhotoEditor(restoring) {
  if (!shown || busy || previewLoading || photoEditor.open) return;
  const cut = !restoring && shown.cut;
  photoEdit = {asset: shown, restoring, base: cut ? shown.cutoutUrl : shown.url, split: 50, zoom: 1, panX: 0, panY: 0};
  byId("photo-title").textContent = restoring ? "Restore old photo" : "Retouch photo";
  byId("photo-before-label").textContent = shown.name.startsWith("Upscale_") && !cut ? "Upscaled" : "Before";
  byId("retouch-settings").hidden = restoring;
  byId("restore-settings").hidden = !restoring;
  restoreModes[0].checked = true;
  resetPhotoSettings();
  photoStage.classList.toggle("transparent", cut);
  photoBefore.src = photoEdit.base;
  clearPhotoComparison();
  photoEditor.showModal();
  drawPhotoCanvas();
  schedulePhotoPreview(0);
}

function requestPhoto(edit, preview, signal) {
  const mode = edit.restoring ? restoreModes.find((radio) => radio.checked).value :
    preview && photoRegions.checked ? "regions" : "retouch";
  const settings = Object.fromEntries([...sliders].map(([key, slider]) => [key, slider.value()]));
  return fetch(edit.asset.url + "/photo", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({mode, preview, settings, strength: strength.value(),
      face_color: faceColor.value(), cleanup: cleanup.value(), color_intensity: color.value(),
      base: decodeURIComponent(edit.base.split("/").pop())}),
    signal,
  }).then(async (response) => {
    if (!response.ok) throw new Error((await response.text()) || "Could not edit this photo.");
    return preview ? response.blob() : response.json();
  });
}

function clearPhotoPreviewRequest() {
  clearTimeout(photoTimer);
  photoRequest?.abort();
}

function clearPhotoComparison() {
  photoAfter.hidden = photoDivider.hidden = byId("photo-labels").hidden = true;
  photoStage.classList.remove("comparing");
  photoAfter.removeAttribute("src");
  if (photoUrl) URL.revokeObjectURL(photoUrl);
  photoUrl = undefined;
}

async function displayPhotoPreview(blob, signal) {
  if (signal?.aborted) return;
  const next = URL.createObjectURL(blob);
  try {
    await decodeImage(next);
  } catch {
    URL.revokeObjectURL(next);
    throw new Error("The edited preview could not be displayed.");
  }
  if (signal?.aborted) {
    URL.revokeObjectURL(next);
    return;
  }
  if (photoUrl) URL.revokeObjectURL(photoUrl);
  photoUrl = next;
  photoAfter.src = next;
  photoAfter.hidden = photoDivider.hidden = byId("photo-labels").hidden = false;
  photoStage.classList.add("comparing");
  drawPhotoCanvas();
}

function setPhotoLoading(message = "") {
  photoProgress.hidden = !message;
  photoProgressText.textContent = message;
  photoSave.disabled = photoLocked || Boolean(message);
  if (message) photoStatus.textContent = "";
}

function schedulePhotoPreview(delay = 200) {
  clearPhotoPreviewRequest();
  const controller = photoRequest = new AbortController();
  const edit = photoEdit;
  const addingColor = edit.restoring && restoreModes[0].checked && color.value() > 0;
  setPhotoLoading(addingColor ? "Adding color…" : edit.restoring ? "Restoring photo…" : "Updating preview…");
  photoTimer = setTimeout(async () => {
    try {
      const [blob] = await Promise.all([requestPhoto(edit, true, controller.signal), photoBefore.decode()]);
      await displayPhotoPreview(blob, controller.signal);
    } catch (error) {
      if (!controller.signal.aborted) {
        clearPhotoComparison();
        photoStatus.textContent = error.message || "The preview could not be loaded.";
      }
    } finally {
      if (!controller.signal.aborted) setPhotoLoading();
    }
  }, delay);
}

function lockPhotoEditor(value) {
  photoLocked = value;
  for (const control of photoEditor.querySelectorAll("button, input")) control.disabled = value;
  drawPhotoCanvas();
}

photoAuto.addEventListener("click", () => {
  strength.set(100);
  byId("photo-auto-settings").hidden = false;
  photoRegions.checked = false;
  updatePhotoSettings();
  schedulePhotoPreview(0);
});

photoSave.addEventListener("click", async () => {
  clearPhotoPreviewRequest();
  lockPhotoEditor(true);
  setPhotoLoading("Saving full-size photo…");
  try {
    const item = await requestPhoto(photoEdit, false);
    photoEditor.close();
    await openAsset(item, {retouched: "Retouched photo saved", restored: "Restored photo saved",
      colorized: "Colorized photo saved"}[item.kind]);
    loadHistory(true, item.name);
  } catch (error) {
    photoStatus.textContent = error.message;
  } finally {
    lockPhotoEditor(false);
    setPhotoLoading();
  }
});

photoEditor.addEventListener("cancel", (event) => {
  if (photoLocked) event.preventDefault();
});
photoEditor.addEventListener("close", () => {
  clearPhotoPreviewRequest();
  photoEdit = undefined;
  photoBefore.removeAttribute("src");
  clearPhotoComparison();
  photoView = photoDrag = undefined;
  photoFrame.classList.remove("panning");
  setPhotoLoading();
});
photoClose.addEventListener("click", () => photoEditor.close());
byId("photo-reset").addEventListener("click", () => {
  resetPhotoSettings();
  schedulePhotoPreview(0);
});
photoRegions.addEventListener("change", () => {
  updatePhotoSettings();
  schedulePhotoPreview(0);
});
for (const mode of restoreModes) mode.addEventListener("change", () => {
  updatePhotoSettings();
  schedulePhotoPreview(0);
});
new ResizeObserver(drawPhotoCanvas).observe(photoFrame);
photoBefore.addEventListener("load", drawPhotoCanvas);
photoAfter.addEventListener("load", drawPhotoCanvas);
photoZoomIn.addEventListener("click", () => photoView && zoomPhoto(photoEdit.zoom * 1.25));
photoZoomOut.addEventListener("click", () => photoView && zoomPhoto(photoEdit.zoom / 1.25));
photoNative.addEventListener("click", () => photoView && zoomPhoto(photoView.nativeZoom));
byId("photo-zoom-fit").addEventListener("click", () => {
  Object.assign(photoEdit, {zoom: 1, panX: 0, panY: 0});
  drawPhotoCanvas();
});
photoFrame.addEventListener("wheel", (event) => {
  if (!photoView) return;
  event.preventDefault();
  const {left, top} = photoFrame.getBoundingClientRect();
  const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? photoView.canvasHeight : 1;
  zoomPhoto(photoEdit.zoom * Math.exp(clamp(-event.deltaY * unit * 0.002, -1, 1)),
    event.clientX - left - photoFrame.clientLeft, event.clientY - top - photoFrame.clientTop);
}, {passive: false});
photoFrame.addEventListener("pointerdown", (event) => {
  if (!photoView || !photoProgress.hidden || photoDrag || event.button !== 0) return;
  const movingDivider = photoDivider.contains(event.target);
  if (!movingDivider && !photoFrame.classList.contains("can-pan")) return;
  if (movingDivider) photoDivider.focus();
  event.preventDefault();
  photoDrag = {id: event.pointerId, x: event.clientX, y: event.clientY, movingDivider};
  photoFrame.classList.toggle("panning", !movingDivider);
  photoFrame.setPointerCapture(event.pointerId);
});
photoFrame.addEventListener("pointermove", (event) => {
  if (photoDrag?.id !== event.pointerId) return;
  if (photoDrag.movingDivider) {
    const x = event.clientX - photoFrame.getBoundingClientRect().left - photoFrame.clientLeft;
    photoEdit.split = clamp((x - photoView.visibleLeft) / photoView.visibleWidth * 100, 0, 100);
  } else {
    photoEdit.panX += event.clientX - photoDrag.x;
    photoEdit.panY += event.clientY - photoDrag.y;
  }
  photoDrag.x = event.clientX;
  photoDrag.y = event.clientY;
  drawPhotoCanvas();
});
photoFrame.addEventListener("lostpointercapture", (event) => {
  if (photoDrag?.id !== event.pointerId) return;
  photoDrag = undefined;
  photoFrame.classList.remove("panning");
});
photoDivider.addEventListener("keydown", (event) => {
  const delta = {ArrowLeft: -5, ArrowDown: -5, ArrowRight: 5, ArrowUp: 5, Home: -100, End: 100}[event.key];
  if (delta === undefined) return;
  event.preventDefault();
  photoEdit.split = clamp(photoEdit.split + delta, 0, 100);
  drawPhotoCanvas();
});
byId("photo-restore").addEventListener("click", () => openPhotoEditor(true));
byId("photo-retouch").addEventListener("click", () => openPhotoEditor(false));
