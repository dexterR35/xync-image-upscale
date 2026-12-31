/* A single queue poll feeds the image canvas and the sidebar in the workspace.
   Only a random browser key and the current tab's selection survive navigation. */
(() => {
  const panel = document.getElementById("image-queue");
  const list = document.getElementById("queue-list");
  const notice = document.getElementById("queue-notice");
  const count = document.getElementById("queue-count");
  const clientKey = "imageQueue.client", focusKey = "xync.imageQueue.focus";
  const changedKey = "imageQueue.changed";
  let client = UI.store.get(clientKey);
  if (!/^[a-f0-9]{32}$/.test(client)) {
    client = [...crypto.getRandomValues(new Uint8Array(16))].map(n => n.toString(16).padStart(2, "0")).join("");
    UI.store.set(clientKey, client);
  }
  const headers = {"X-Xync-Client": client};
  const rows = new Map(), cancelling = new Set();
  let focus, jobs = [], timer, polling = false, dirty = false, failures = 0;
  let workspace;
  const active = job => job.state === "running" || job.state === "queued";

  // A second tab may be working on a different image, so do not share its selection.
  function readFocus() {
    try { return JSON.parse(sessionStorage.getItem(focusKey)); } catch { return null; }
  }

  function remember(job) {
    focus = job && {id: job.id, image: job.image, source_name: job.source_name,
      factor: job.factor, created: job.created || Date.now()};
    try {
      if (focus) sessionStorage.setItem(focusKey, JSON.stringify(focus));
      else sessionStorage.removeItem(focusKey);
    } catch { /* An active page still follows its job when storage is disabled. */ }
  }

  function changed() {
    UI.store.set(changedKey, Date.now());
    refresh();
  }

  async function request(url, method = "GET") {
    const response = await fetch(url, {method, headers, cache: "no-store", signal: AbortSignal.timeout(20000)});
    if (!response.ok) {
      const error = new Error(await response.text() || "The queue is unavailable.");
      error.status = response.status;
      throw error;
    }
    return response;
  }

  async function load() {
    return (await (await request("/queue")).json()).jobs;
  }

  function open(job) {
    workspace.open(job);
  }

  async function cancel(id) {
    if (cancelling.has(id)) return;
    cancelling.add(id);
    render();
    try {
      await request("/jobs/" + id + "/cancel", "POST");
      changed();
    } catch (error) {
      cancelling.delete(id);
      render();
      notice.textContent = error.message || "Cancellation failed. Try again.";
      throw error;
    }
  }

  async function dismiss(job) {
    try {
      await request("/queue/" + job.id, "DELETE");
    } catch (error) {
      if (error.status !== 404) { notice.textContent = error.message; return; }
    }
    if (focus?.id === job.id) remember(null);
    changed();
  }

  const thumbnails = new IntersectionObserver(entries => {
    for (const {target, isIntersecting} of entries) {
      if (!isIntersecting) continue;
      thumbnails.unobserve(target);
      const id = target.dataset.id;
      const row = rows.get(id);
      if (!row) continue;
      request("/queue/" + id + "/thumbnail").then(response => response.blob()).then(blob => {
        if (!target.isConnected) return;
        row.url = URL.createObjectURL(blob);
        row.thumb.replaceChildren(UI.el("img", {src: row.url, alt: "", decoding: "async"}));
      }).catch(() => { /* Keep the fallback icon. */ });
    }
  }, {root: list, rootMargin: "120px"});

  function makeRow(job) {
    const id = job.id;
    const label = job.source_name || "Image";
    const thumb = UI.el("span", {class: "queue-thumb", "aria-hidden": true}, UI.icon("grid"));
    const status = UI.el("span", {class: "queue-status"});
    const button = UI.el("button", {type: "button", class: "queue-open", title: "Open " + label,
      onClick: () => open(row.job)}, thumb, UI.el("span", {class: "queue-caption"},
      UI.el("strong", {text: label}), status));
    const action = UI.button({onClick: () => {
      if (active(row.job)) cancel(id).catch(() => {});
      else dismiss(row.job);
    }});
    const node = UI.el("li", {class: "queue-job", dataset: {id}}, button, action);
    const row = {node, status, action, thumb, job};
    thumbnails.observe(node);
    return row;
  }

  function render() {
    const position = job => job.state === "running" ? -1 : (job.ahead || 0);
    const running = jobs.filter(active).sort((a, b) => position(a) - position(b));
    panel.hidden = !jobs.length && !notice.textContent;
    count.textContent = running.length ? running.length + " active" : "";
    const groups = new Map();
    for (const job of jobs) {
      if (!job.batch) continue;
      if (!groups.has(job.batch)) groups.set(job.batch, []);
      groups.get(job.batch).unshift(job);
    }
    const exports = document.getElementById("batch-exports");
    const signature = JSON.stringify([...groups.values()].map(group => group.map(job => [job.id,job.state])));
    if (signature !== exports.dataset.signature) {
      exports.dataset.signature = signature;
      exports.replaceChildren();
      for (const group of groups.values()) {
        const ready = group.filter(job => job.state === "complete");
        const button = UI.button({label: "Export batch ZIP · " + ready.length + "/" + group.length,
          title: group[0].source_name, onClick: () => UI.downloadZip(ready.map(job => job.name))});
        button.disabled = !ready.length || group.some(active);
        exports.append(button);
      }
    }
    const visible = [...running, ...jobs.filter(job => !active(job))];
    for (const [id, row] of rows) {
      if (visible.some(job => job.id === id)) continue;
      if (row.url) URL.revokeObjectURL(row.url);
      thumbnails.unobserve(row.node);
      row.node.remove();
      rows.delete(id);
      cancelling.delete(id);
    }
    visible.forEach((job, index) => {
      const row = rows.get(job.id) || makeRow(job);
      rows.set(job.id, row);
      row.job = job;
      const {node, status, action} = row;
      if (list.children[index] !== node) list.insertBefore(node, list.children[index] || null);
      const live = active(job);
      if (!live) cancelling.delete(job.id);
      const pending = live && (job.cancel_requested || cancelling.has(job.id));
      const elapsed = UI.clock(Math.max(0, Date.now() - job.created) / 1000);
      const state = {
        queued: job.ahead ? "Queued · " + job.ahead + " ahead" : "Queued",
        running: "Running · " + elapsed,
        failed: "Failed · " + (job.message || "Try again"),
        cancelled: "Cancelled",
        complete: "Complete · Open",
      };
      status.textContent = job.factor + "× · " + (pending ? "Cancelling…" : state[job.state]);
      status.title = status.textContent;
      action.disabled = Boolean(pending);
      if (node.dataset.state !== job.state) {
        node.dataset.state = job.state;
        action.className = live ? "queue-cancel" : "btn btn--ghost btn--icon queue-dismiss";
        action.replaceChildren(live ? "Cancel" : UI.icon("x"));
        action.title = live ? "Cancel upscale" : "Remove job from queue";
        action.setAttribute("aria-label", action.title + " · " + (job.source_name || "Image"));
      }
    });
  }

  async function refresh() {
    clearTimeout(timer);
    if (polling) { dirty = true; return; }
    polling = true;
    try {
      const next = await load();
      // A submit/cancel/dismiss may just have superseded the in-flight response.
      if (dirty) return;
      jobs = next;
      failures = 0;
      notice.textContent = "";
      if (focus && !focus.id) {
        // A reload between POST and response may have lost the prompt id.
        const match = jobs.find(job => job.image === focus.image && job.created >= focus.created - 1000);
        if (match) remember(match);
        else if (Date.now() - focus.created > 30000) remember(null);
      }
      if (focus?.id && !jobs.some(job => job.id === focus.id)) remember(null);
      render();
      const chosen = jobs.find(job => job.id === focus?.id) || jobs.find(active);
      workspace?.update(jobs, chosen);
    } catch {
      failures++;
      if (jobs.length || focus) {
        notice.textContent = "Reconnecting to the queue…";
        panel.hidden = false;
        workspace?.offline(failures);
      }
    } finally {
      polling = false;
      if (dirty) { dirty = false; refresh(); }
      else if (!document.hidden && (jobs.some(active) || (focus && !focus.id) ||
        (failures && (focus || jobs.length || failures < 3)))) {
        timer = setTimeout(refresh, failures ? Math.min(8000, failures * 1500) : 1000);
      }
    }
  }

  focus = readFocus();
  UI.imageQueue = {
    headers, active, remember, cancel, refresh,
    connect(callbacks) { workspace = callbacks; },
    submitted(job) { remember(job); changed(); },
    release(id) { if (focus?.id === id) remember(null); },
    cancelling(id) { return cancelling.has(id); },
    get focused() { return jobs.find(job => job.id === focus?.id); },
    async source(id) { return (await request("/queue/" + id + "/source")).blob(); },
  };
  document.getElementById("queue-refresh").addEventListener("click", refresh);
  document.getElementById("history-refresh").addEventListener("click", refresh);
  window.addEventListener("storage", event => { if (event.key === "xync." + changedKey) refresh(); });
  window.addEventListener("pageshow", () => { focus = readFocus() || focus; refresh(); });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
})();
