/* First-run model download. Opens over the startup screen until every model file is present. */
(() => {
  const {el, button, modal} = UI;
  const ABOUT = {
    "kandinsky-imagesr-2.0-bf16.safetensors": ["Kandinsky ImageSR 2.0", "Upscales and enhances images"],
    "ae.safetensors": ["FLUX.1 VAE", "Converts the result to pixels"],
    "birefnet.safetensors": ["BiRefNet", "Removes backgrounds"],
    "ddcolor_paper_tiny.onnx": ["DDColor Tiny", "Colorizes black and white photos"],
    "face_detection_yunet_2023mar.onnx": ["YuNet", "Finds faces for skin tone correction"],
  };
  const size = bytes => bytes >= 1e9 ? (bytes / 1e9).toFixed(1) + " GB" : bytes >= 1e6 ? Math.round(bytes / 1e6) + " MB" : Math.ceil(bytes / 1e3) + " KB";
  const left = seconds => seconds < 60 ? "less than a minute left" : seconds < 3600 ? `about ${Math.round(seconds / 60)} min left`
    : `about ${Math.floor(seconds / 3600)} h ${Math.round(seconds % 3600 / 60)} min left`;
  let open = null, dismissed = false;

  async function call(path, method = "GET") {
    const response = await fetch(path, {method, cache: "no-store"});
    if (!response.ok) throw new Error(await response.text() || "Xync could not reach the download service.");
    return response.json();
  }

  function show() {
    if (open) return;
    dismissed = false;
    let timer, closed = false, samples = [];
    const rows = el("ul", {class: "model-list"});
    const fill = el("span");
    const track = el("div", {class: "model-track", role: "progressbar", "aria-label": "Model download", "aria-valuemin": 0, "aria-valuemax": 100}, fill);
    const amount = el("strong"), detail = el("span", {role: "status"});
    const action = button({label: "Download models", icon: "download", variant: "accent", onClick: act});
    let running = false;
    open = modal({title: "Download image models", wide: true, onClose: () => {
      closed = true; clearTimeout(timer); open = null; dismissed = true;
    }});
    open.body.classList.add("model-setup");
    open.body.append(
      el("p", {text: "Xync runs these models on your own graphics card. They are downloaded once from Hugging Face, free and without an account. After that, image processing works offline."}),
      rows, el("div", {class: "model-progress"}, el("div", {}, amount, detail), track), el("div", {class: "model-actions"}, action));

    function render(s) {
      running = s.state === "downloading";
      rows.replaceChildren(...s.models.map(m => {
        const [name, use] = ABOUT[m.name] || [m.name, ""];
        const active = running && s.file === m.name;
        return el("li", {class: m.present ? "ready" : active ? "active" : ""},
          el("div", {}, el("strong", {text: name}), el("span", {text: use})),
          el("span", {text: m.present ? "Ready" : active ? (s.message ? "Verifying" : "Downloading") : size(m.size)}));
      }));
      const total = s.models.reduce((sum, m) => sum + m.size, 0);
      const done = total - s.missing_bytes;
      const percent = Math.min(100, Math.floor(done / total * 100));
      fill.style.width = percent + "%";
      track.setAttribute("aria-valuenow", percent);
      amount.textContent = `${size(done)} of ${size(total)}`;
      samples = running ? [...samples, [performance.now(), done]].slice(-15) : [];
      const [first, last] = [samples[0], samples.at(-1)];
      const speed = samples.length > 3 ? (last[1] - first[1]) / (last[0] - first[0]) * 1000 : 0;
      detail.classList.toggle("failed", s.state === "error");
      detail.textContent = s.state === "error" ? s.message : !running ? (done ? "Paused. Your progress is saved." : "")
        : speed > 0 ? `${size(speed)}/s, ${left(s.missing_bytes / speed)}` : "";
      action.lastChild.textContent = running ? "Pause" : s.state === "error" ? "Try again" : done ? "Resume download" : "Download models";
      action.classList.toggle("btn--accent", !running);
      action.firstChild.style.display = running ? "none" : "";
      action.disabled = false;
    }

    async function refresh() {
      clearTimeout(timer);
      try {
        const s = await call("/models");
        if (closed) return;
        if (!s.missing) return open.close();  // The startup screen sees the files and opens the workspace.
        render(s);
      } catch (error) {
        if (closed) return;
        detail.textContent = error.message;
      }
      timer = setTimeout(refresh, 1000);
    }

    async function act() {
      action.disabled = true;
      try { await call(running ? "/models/pause" : "/models/download", "POST"); }
      catch (error) { detail.textContent = error.message; }
      refresh();
    }
    refresh();
  }

  // Called by each startup check. Closing the dialog leaves a button to open it again.
  function required() {
    const panel = document.getElementById("startup");
    if (!panel.querySelector(".btn")) panel.append(button({label: "Download models", icon: "download", variant: "accent", onClick: show}));
    if (!dismissed) show();
  }
  window.Models = {required};
})();
