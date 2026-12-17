const byId = id => document.getElementById(id);
const picker = byId("media-file"), form = byId("settings"), dropzone = byId("dropzone");
const original = byId("original"), result = byId("result"), stage = byId("stage");
const run = byId("run"), cancel = byId("cancel-run"), download = byId("download");
const timeline = byId("video-time"), play = byId("play-video"), mute = byId("mute-video");
const sourceDetail = byId("source-detail"), sourceFormats = sourceDetail.textContent;
const modeList = byId("video-modes"), modeDetail = byId("video-mode-detail"), status = byId("status");
const chooseOriginal = byId("compare-source");
const loading = UI.canvasLoading();
let presets, ready = {}, modeReasons = {}, source, asset, sourceName, sourceBlob, poster, compareUpload = false;
let generation = 0, uploading = false, muted = false, playing = false, frame;
let jobId;
try { jobId = sessionStorage.getItem("xyncVideoJob"); } catch { /* Storage is optional. */ }
let busy = Boolean(jobId);

function rememberJob(id) {
  jobId = id;
  try {
    if (id) sessionStorage.setItem("xyncVideoJob", id);
    else sessionStorage.removeItem("xyncVideoJob");
  } catch { /* Keep following the job in this page when storage is disabled. */ }
}

const activeVideo = () => !result.hidden ? result : !original.hidden ? original : null;
const atSource = name => "/video/sources/" + encodeURIComponent(name);
const modeId = () => modeList.querySelector("input:checked")?.value;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const fps = value => Number(value.toFixed(2));

async function api(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const error = new Error(await response.text() || "The local server did not respond.");
    error.status = response.status;
    throw error;
  }
  return response.status === 204 ? null : response.json();
}

const canvas = UI.previewCanvas({
  dimensions: () => {
    const base = original.hidden ? result : original;
    return {width: base.videoWidth, height: base.videoHeight, nativeWidth: activeVideo()?.videoWidth};
  },
  canDrag: () => !busy,
});

function showStatus(text = "") {
  status.textContent = text;
  syncCanvas();
}

function updateControls() {
  const id = modeId(), preset = presets?.[id];
  picker.disabled = busy || uploading;
  for (const input of modeList.querySelectorAll("input")) input.disabled = busy;
  modeDetail.textContent = [preset && preset.detail + ".", modeReasons[id]].filter(Boolean).join(" ");
  run.disabled = busy || uploading || !source || source.hdr || !ready[id];
  chooseOriginal.disabled = busy || uploading;
  byId("target-size").textContent = source && preset
    ? `Output ${source.width * preset.scale} × ${source.height * preset.scale}` : "—";
  byId("run-estimate").textContent = source && preset ? `${fps(source.fps * preset.fps_factor)} fps` : "";
}

function syncCanvas() {
  const showing = Boolean(activeVideo()), comparing = !original.hidden && !result.hidden;
  stage.hidden = !showing;
  stage.classList.toggle("result-only", original.hidden);
  byId("placeholder").hidden = showing;
  byId("zoom-tools").hidden = !showing;
  byId("hud-top").hidden = !(showing || status.textContent || asset);
  dropzone.classList.toggle("has-image", showing);
  chooseOriginal.hidden = !asset || !original.hidden;
  const before = !original.hidden ? `${original.videoWidth} × ${original.videoHeight}` : "";
  const after = !result.hidden ? `${result.videoWidth} × ${result.videoHeight}` : "";
  byId("dimensions").textContent = comparing ? before + " → " + after + " px"
    : before || after ? (before || after) + " px" : "No video selected";
  canvas.compare(comparing);
  updateTransport();
}

function updateTransport() {
  const video = activeVideo();
  const duration = Number.isFinite(video?.duration) ? video.duration : 0;
  const position = video?.currentTime || 0;
  timeline.max = duration;
  timeline.value = position;
  timeline.style.setProperty("--fill", (duration ? position / duration * 100 : 0) + "%");
  byId("video-clock").value = UI.clock(position) + " / " + UI.clock(duration);
  play.textContent = playing ? "Pause" : "Play";
  play.setAttribute("aria-label", playing ? "Pause video" : "Play video");
  play.disabled = timeline.disabled = !video || busy;
  mute.setAttribute("aria-pressed", String(muted));
  mute.textContent = muted ? "Unmute" : "Mute";
  if (video) {
    original.muted = muted || original !== video;
    result.muted = muted || result !== video;
  }
}

function pause() {
  playing = false;
  cancelAnimationFrame(frame);
  original.pause();
  result.pause();
  updateTransport();
}

function synchronize(force = false) {
  const video = activeVideo();
  const other = video === result ? original : result;
  if (video && !other.hidden && Number.isFinite(other.duration)) {
    const target = Math.min(video.currentTime, other.duration);
    if (force || (!other.seeking && Math.abs(other.currentTime - target) > 0.1)) other.currentTime = target;
  }
}

async function togglePlayback() {
  const video = activeVideo();
  if (!video || busy) return;
  if (playing) {
    pause();
    return;
  }
  if (video.ended) video.currentTime = 0;
  playing = true;
  synchronize(true);
  updateTransport();
  try {
    const other = video === result ? original : result;
    const companion = other.hidden ? null : other.play().catch(() => undefined);
    await video.play();
    await companion;
    const tick = () => {
      if (!playing || video !== activeVideo() || video.ended) {
        pause();
        return;
      }
      synchronize();
      updateTransport();
      frame = requestAnimationFrame(tick);
    };
    if (playing) tick();
  } catch {
    pause();
    showStatus("The browser could not play this video.");
  }
}

function releasePoster() {
  if (poster) URL.revokeObjectURL(poster);
  poster = null;
  const thumb = byId("source-thumb");
  thumb.style.backgroundImage = "";
  thumb.classList.remove("has-image");
}

function capturePoster() {
  const url = original.currentSrc;
  if (!original.videoWidth || !url) return;
  const picture = document.createElement("canvas");
  const scale = Math.min(1, 480 / Math.max(original.videoWidth, original.videoHeight));
  picture.width = Math.max(1, Math.round(original.videoWidth * scale));
  picture.height = Math.max(1, Math.round(original.videoHeight * scale));
  picture.getContext("2d").drawImage(original, 0, 0, picture.width, picture.height);
  picture.toBlob(blob => {
    if (!blob || url !== original.currentSrc) return;
    releasePoster();
    poster = URL.createObjectURL(blob);
    const thumb = byId("source-thumb");
    thumb.style.backgroundImage = `url("${poster}")`;
    thumb.classList.add("has-image");
  }, "image/jpeg");
}

function clearSource() {
  pause();
  source = sourceName = null;
  original.hidden = true;
  original.removeAttribute("src");
  original.load();
  if (sourceBlob) URL.revokeObjectURL(sourceBlob);
  sourceBlob = null;
  releasePoster();
  byId("file-name").textContent = "Choose video";
  sourceDetail.textContent = sourceFormats;
}

function showSource(info, name, url) {
  source = info;
  sourceName = name;
  byId("file-name").textContent = name;
  sourceDetail.textContent = `${info.duration.toFixed(2)} s · ${fps(info.fps)} fps · ${info.hdr ? "HDR" : "SDR"}`;
  if (original.getAttribute("src") !== url) original.src = url;
  updateControls();
}

function clearResult() {
  pause();
  asset = null;
  result.hidden = true;
  result.removeAttribute("src");
  result.load();
  download.hidden = true;
  historyPanel.select(null);
  syncCanvas();
}

async function openAsset(item, message = "") {
  const token = ++generation;
  pause();
  const sameSource = item.source && item.source === source?.source;
  if (!sameSource) clearSource();
  asset = item;
  result.hidden = true;
  result.src = item.url;
  download.href = item.url + "?download=1";
  download.hidden = false;
  historyPanel.select(item.name);
  canvas.resetSplit();
  canvas.resetZoom();
  updateControls();
  showStatus(message);
  if (item.source && !sameSource) {
    try {
      const url = atSource(item.source), info = await api(url + "?info=1");
      if (token === generation) showSource(info, item.source_name || "Original video", url);
    } catch {
      if (token === generation) showStatus("Choose the original clip to compare.");
    }
  }
}

async function deleteAsset(item, tile) {
  if (!await UI.confirm(tile.querySelector(".history-frame"), {message: "Delete permanently?", danger: true})) return;
  try {
    await api(item.url, {method: "DELETE"});
    if (asset?.name === item.name) clearResult();
    historyPanel.load();
  } catch (error) {
    historyPanel.status.textContent = error.message;
  }
}

const historyPanel = UI.historyPanel({
  fetchPage: async offset => {
    const page = await api("/video/history?offset=" + offset);
    return {...page, items: page.items.map(item => ({
      ...item, source_name: item.source_name || item.mode,
      caption: `${item.width} × ${item.height} · ${item.duration.toFixed(1)} s`,
      notes: new Date(item.date).toLocaleString(),
    }))};
  },
  onOpen: item => { if (!busy && !uploading) openAsset(item); },
  onDelete: deleteAsset, empty: "No saved videos yet",
  open: UI.store.get("videoHistoryOpen", true), onToggle: open => UI.store.set("videoHistoryOpen", open),
});

async function chooseFile(file, compare = false) {
  if (!file || busy || uploading) return;
  const token = ++generation;
  if (!compare) clearResult();
  clearSource();
  canvas.resetZoom();
  canvas.resetSplit();
  uploading = true;
  sourceBlob = URL.createObjectURL(file);
  original.src = sourceBlob;
  byId("file-name").textContent = file.name;
  sourceDetail.textContent = "Reading video…";
  showStatus("Uploading to the local engine…");
  updateControls();
  try {
    const info = await api("/video/upload?name=" + encodeURIComponent(file.name), {method: "POST", body: file});
    if (generation !== token) return;
    showSource(info, file.name, sourceBlob);
    showStatus(info.hdr ? "Choose an SDR source for these modes." : "");
  } catch (error) {
    if (generation === token) {
      clearSource();
      showStatus(error.message);
    }
  } finally {
    uploading = false;
    updateControls();
  }
}

async function refreshEngine() {
  try {
    const data = await api("/video/status");
    presets = data.presets;
    if (!modeList.childElementCount) {
      modeList.append(...Object.entries(presets).map(([id, preset], index) => UI.el("label", {},
        UI.el("input", {type: "radio", name: "video-mode", value: id, checked: index === 0, "aria-label": preset.label}),
        UI.el("span", {}, UI.el("b", {text: preset.badge})))));
    }
    ready = data.modes;
    modeReasons = data.reasons || {};
    byId("engine").textContent = data.message;
  } catch {
    ready = {};
    modeReasons = {};
    byId("engine").textContent = "Local engine disconnected";
  }
  byId("engine-light").classList.toggle("ready", Object.values(ready).some(Boolean));
  updateControls();
  setTimeout(refreshEngine, 4000);
}

function setBusy(active, text = "") {
  busy = active;
  loading.animate(active, canvas.view, poster);
  loading.show(text, {elapsed: active, determinate: active});
  if (active) loading.progress(0);
  updateControls();
  updateTransport();
}

async function followJob(id) {
  let failures = 0, completion, finalMessage;
  while (jobId === id) {
    try {
      const state = await api("/video/jobs/" + id);
      failures = 0;
      if (state.state === "complete") {
        completion = state.asset || {url: state.url, name: state.url.split("/").at(-1), source: source?.source};
        finalMessage = "Full video ready.";
        break;
      }
      if (state.state === "failed" || state.state === "cancelled") {
        finalMessage = state.message || "Video processing cancelled.";
        break;
      }
      const captions = {queued: "Waiting for the video engine…", preparing: "Reading the full clip…",
        processing: `Processing segment ${Math.min(state.done + 1, state.total)} of ${state.total}…`,
        saving: "Joining segments and adding the source audio…"};
      loading.message(state.cancel_requested ? "Cancelling…" : captions[state.state]);
      loading.scanning(state.state === "processing");
      loading.progress(state.total ? state.done / state.total : 0);
    } catch (error) {
      if (error.status === 404 || ++failures >= 10) {
        finalMessage = error.message;
        break;
      }
      loading.message("Waiting for the local server…");
    }
    await sleep(1200);
  }
  rememberJob(null);
  cancel.disabled = false;
  setBusy(false);
  if (completion) {
    await openAsset(completion, finalMessage);
    historyPanel.load(true, asset === completion ? completion.name : undefined);
  } else {
    showStatus(finalMessage);
  }
}

for (const video of [original, result]) {
  video.addEventListener("loadedmetadata", () => {
    video.hidden = false;
    synchronize(true);
    syncCanvas();
  });
  video.addEventListener("error", () => {
    if (!video.getAttribute("src")) return;
    video.hidden = true;
    showStatus(video === result ? "Preview unavailable. Use Download MP4." : "This browser cannot preview the original.");
  });
}
original.addEventListener("loadeddata", capturePoster);
play.addEventListener("click", togglePlayback);
mute.addEventListener("click", () => { muted = !muted; updateTransport(); });
timeline.addEventListener("input", () => {
  const video = activeVideo();
  if (!video) return;
  video.currentTime = Number(timeline.value);
  synchronize(true);
  updateTransport();
});
chooseOriginal.addEventListener("click", () => { compareUpload = true; picker.click(); });
picker.addEventListener("cancel", () => { compareUpload = false; });
picker.addEventListener("change", () => {
  chooseFile(picker.files[0], compareUpload);
  compareUpload = false;
  picker.value = "";
});
dropzone.addEventListener("dragover", event => {
  event.preventDefault();
  if (!busy && !uploading) dropzone.classList.add("dragging");
});
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragging"));
dropzone.addEventListener("drop", event => {
  event.preventDefault();
  dropzone.classList.remove("dragging");
  chooseFile(event.dataTransfer.files[0]);
});
modeList.addEventListener("change", updateControls);
form.addEventListener("submit", async event => {
  event.preventDefault();
  if (run.disabled) return;
  pause();
  clearResult();
  setBusy(true, "Submitting full clip…");
  cancel.disabled = true;
  try {
    const job = await api("/video/jobs", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({source: source.source, source_name: sourceName, mode: modeId()})});
    rememberJob(job.id);
    cancel.disabled = false;
    followJob(jobId);
  } catch (error) {
    setBusy(false);
    showStatus(error.message);
  }
});
cancel.addEventListener("click", async () => {
  if (!jobId) return;
  cancel.disabled = true;
  try {
    await api(`/video/jobs/${jobId}/cancel`, {method: "POST"});
    loading.message("Cancelling…");
  } catch (error) {
    cancel.disabled = false;
    loading.message(error.message);
  }
});
historyPanel.load();
refreshEngine();
if (jobId) {
  setBusy(true, "Checking the current video job…");
  followJob(jobId);
}
