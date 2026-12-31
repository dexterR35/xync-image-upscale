/* App updates. Optional ones show a button, recommended ones also open this dialog once per start,
   and required ones keep it open until the update is installed. */
(() => {
  const {el, button, modal} = UI;
  const startup = document.getElementById("startup");
  const opener = document.getElementById("update-open");
  const version = document.getElementById("version");
  const size = bytes => (bytes / 1e6).toFixed(1) + " MB";
  const LEVELS = {
    required: "Required update. Install it to keep using Xync Upscale.",
    recommended: "Recommended update",
    optional: "Optional update",
  };
  let open, offered = false, installing = false, welcomed = false, timer;

  async function call(path = "", method = "GET") {
    const response = await fetch("/updates" + path, {method, cache: "no-store"});
    if (!response.ok) throw new Error(await response.text() || "The update service is unavailable.");
    return response.json();
  }

  const list = items => el("ul", {}, ...items.map(text => el("li", {text})));

  function show(state) {
    if (open) return;
    const update = state.available;
    const locked = update?.level === "required";
    let failure = "", latest = state;
    const fill = el("span");
    const track = el("div", {class: "model-track", role: "progressbar", "aria-label": "Update download",
      "aria-valuemin": 0, "aria-valuemax": 100}, fill);
    const detail = el("p", {class: "muted", role: "status"});
    const later = button({label: "Later", variant: "ghost", onClick: () => open.close()});
    const action = button({label: "Update now", variant: "accent", onClick: act});
    const dialog = modal({title: update ? "Xync Upscale " + update.version : "Updates", locked,
      onClose: () => { open = null; }});
    open = {...dialog, render, version: update?.version, level: update?.level};
    if (update) {
      const sections = update.notes.filter(note => note.items.length);
      dialog.body.append(el("span", {class: "update-level " + update.level, text: LEVELS[update.level]}),
        el("div", {class: "update-notes"}, ...sections.map(note => el("section", {},
          el("h3", {text: "New in " + note.version}), list(note.items)))), track);
    }
    dialog.body.append(detail, el("div", {class: "update-actions"}, locked ? null : later, action));

    function render(next) {
      latest = next;
      const now = next.available;
      if (!now) {
        later.hidden = true;
        action.lastChild.textContent = "Check again";
        detail.textContent = failure || next.error || (next.checked ? `Version ${next.current} is the latest.` : "Checking for updates…");
        return;
      }
      const loading = now.state === "downloading";
      const percent = Math.floor(now.done / now.size * 100);
      track.hidden = !loading && !now.done;
      fill.style.width = percent + "%";
      track.setAttribute("aria-valuenow", percent);
      const waiting = now.ready && next.active > 0;
      action.disabled = installing || waiting;
      action.lastChild.textContent = installing ? "Installing…" : loading ? "Pause" : now.ready ? "Install and restart"
        : now.done ? "Resume" : "Update now";
      detail.textContent = failure || (now.state === "error" ? now.message
        : installing ? "Xync closes, updates and opens again."
        : waiting ? "The update installs after your images finish."
        : loading ? now.message || `${size(now.done)} of ${size(now.size)}`
        : now.ready ? "Ready to install. Your images, models and settings stay."
        : `You have version ${next.current}. Download: ${size(now.size)}.`);
      // Continue on its own after a download the user started here.
      if (now.ready && open.started && !waiting && !installing) install();
    }

    async function install() {
      open.started = false;
      installing = true;
      failure = "";
      render(latest);
      try {
        const ready = await call("/install", "POST");
        if (!window.chrome?.webview) throw new Error("Open the Xync Upscale app to install this update.");
        window.chrome.webview.postMessage("update " + ready.version);
        setTimeout(() => { installing = false; if (open) refresh(); }, 15000);
      } catch (error) {
        installing = false;
        failure = error.message;
        refresh();
      }
    }

    async function act() {
      const now = latest.available;
      failure = "";
      if (now?.ready) return install();
      action.disabled = true;
      const loading = now?.state === "downloading";
      if (open) open.started = Boolean(now) && !loading;
      try { await call(!now ? "/check" : loading ? "/pause" : "/download", "POST"); }
      catch (error) { failure = error.message; }
      action.disabled = false;
      refresh();
    }
    render(state);
  }

  function apply(state) {
    const update = state.available;
    version.textContent = "v" + state.current;
    opener.hidden = !update;
    if (update) opener.lastElementChild.textContent = update.ready ? "Install update" : "Update to " + update.version;
    // A newer release or a changed level needs a new dialog.
    if (open && (open.version !== update?.version || open.level !== update?.level) && !installing) open.close();
    if (open) return open.render(state);
    const usable = startup.hidden, broken = startup.classList.contains("error");
    if (update?.level === "required" ? !state.active : update && !offered &&
        (broken || (usable && update.level === "recommended" && !document.querySelector("dialog[open]")))) {
      offered = true;
      show(state);
    } else if (state.whats_new?.length && usable && !welcomed && !document.querySelector("dialog[open]")) {
      welcomed = true;
      const {body} = modal({title: "Updated to " + state.current});
      body.append(el("div", {class: "update-notes"}, list(state.whats_new)));
    }
  }

  async function refresh() {
    clearTimeout(timer);
    let state;
    try { apply(state = await call()); } catch { /* The startup screen reports a lost connection. */ }
    timer = setTimeout(refresh, open ? 700 : !state?.checked || startup.hidden === false ? 2000 : 20000);
  }

  async function view() {
    try { show(await call()); refresh(); } catch { refresh(); }
  }
  opener.addEventListener("click", view);
  version.addEventListener("click", view);
  refresh();
})();
