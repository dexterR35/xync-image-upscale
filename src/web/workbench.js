(() => {
  const byId = id => document.getElementById(id);
  const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
  const clock = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

  function previewCanvas({dimensions, onDraw, canDrag = () => true, paint, altWheel}) {
    const surface = byId("dropzone"), stage = byId("stage"), divider = byId("divider"), split = byId("split");
    const zoomIn = byId("zoom-in"), zoomOut = byId("zoom-out");
    let view, drag, comparing = false, zoom = 1, panX = 0, panY = 0;

    function draw() {
      const {width: mediaWidth, height: mediaHeight, nativeWidth = mediaWidth} = dimensions();
      const canvasWidth = surface.clientWidth, canvasHeight = surface.clientHeight;
      if (!mediaWidth || !mediaHeight || !canvasWidth || !canvasHeight || stage.hidden) {
        view = undefined;
        return;
      }
      const fit = Math.min(canvasWidth / mediaWidth, canvasHeight / mediaHeight);
      const nativeZoom = nativeWidth / (mediaWidth * fit);
      const minZoom = Math.min(1, nativeZoom), maxZoom = Math.max(16, nativeZoom);
      zoom = clamp(zoom, minZoom, maxZoom);
      const width = mediaWidth * fit * zoom, height = mediaHeight * fit * zoom;
      const limitX = Math.max(0, (width - canvasWidth) / 2), limitY = Math.max(0, (height - canvasHeight) / 2);
      panX = clamp(panX, -limitX, limitX);
      panY = clamp(panY, -limitY, limitY);
      const left = (canvasWidth - width) / 2 + panX, top = (canvasHeight - height) / 2 + panY;
      const visibleLeft = Math.max(0, left), visibleTop = Math.max(0, top);
      const visibleWidth = Math.min(canvasWidth, left + width) - visibleLeft;
      view = {canvasWidth, canvasHeight, left, top, width, height, visibleLeft, visibleWidth, minZoom, maxZoom, nativeZoom};
      Object.assign(stage.style, {width: width + "px", height: height + "px", left: left + "px", top: top + "px"});
      surface.classList.toggle("can-pan", limitX > 0.5 || limitY > 0.5);
      zoomIn.disabled = zoom >= maxZoom;
      zoomOut.disabled = zoom <= minZoom;
      byId("zoom-level").value = zoom === 1 ? "Fit" : Math.round(width / nativeWidth * 100) + "%";
      if (comparing) {
        const splitX = visibleLeft + visibleWidth * Number(split.value) / 100;
        split.style.setProperty("--fill", split.value + "%");
        stage.style.setProperty("--split", (splitX - left) + "px");
        Object.assign(divider.style, {left: splitX + "px", top: visibleTop + "px",
          height: Math.min(canvasHeight, top + height) - visibleTop + "px"});
      }
      onDraw?.(view);
    }

    function zoomAt(nextZoom, x = view?.canvasWidth / 2, y = view?.canvasHeight / 2) {
      if (!view) return;
      const next = clamp(nextZoom, view.minZoom, view.maxZoom), ratio = next / zoom;
      panX = panX * ratio + (x - view.canvasWidth / 2) * (1 - ratio);
      panY = panY * ratio + (y - view.canvasHeight / 2) * (1 - ratio);
      zoom = next;
      draw();
    }

    function resetZoom() {
      zoom = 1;
      panX = panY = 0;
      draw();
    }

    function compare(enabled) {
      comparing = enabled;
      divider.hidden = byId("comparison").hidden = byId("compare-labels").hidden = !enabled;
      draw();
    }

    function moveSplit(event) {
      const x = event.clientX - surface.getBoundingClientRect().left;
      split.value = clamp((x - view.visibleLeft) / view.visibleWidth * 100, 0, 100);
      draw();
    }

    new ResizeObserver(draw).observe(surface);
    split.addEventListener("input", draw);
    zoomIn.addEventListener("click", () => zoomAt(zoom * 1.25));
    zoomOut.addEventListener("click", () => zoomAt(zoom / 1.25));
    byId("zoom-fit").addEventListener("click", resetZoom);
    byId("zoom-native").addEventListener("click", () => zoomAt(view?.nativeZoom));

    surface.addEventListener("wheel", event => {
      if (!view || stage.hidden || event.target.closest("input, select, button")) return;
      event.preventDefault();
      if (altWheel?.(event)) return;
      const rect = surface.getBoundingClientRect();
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? view.canvasHeight : 1;
      zoomAt(zoom * Math.exp(clamp(-event.deltaY * unit * 0.002, -1, 1)), event.clientX - rect.left, event.clientY - rect.top);
    }, {passive: false});

    surface.addEventListener("pointerdown", event => {
      if (!view || stage.hidden || drag || event.button !== 0 || !canDrag() ||
          event.target.closest(".hud, button, input, select, a, label")) return;
      const painting = paint?.active() && !event.shiftKey;
      const canPan = surface.classList.contains("can-pan");
      const movingDivider = comparing && !paint?.active() && (divider.contains(event.target) || !canPan);
      if (!painting && !movingDivider && !canPan) return;
      if (painting) {
        const rect = surface.getBoundingClientRect();
        const x = event.clientX - rect.left - view.left, y = event.clientY - rect.top - view.top;
        if (x < 0 || y < 0 || x >= view.width || y >= view.height) return;
      }
      event.preventDefault();
      drag = {id: event.pointerId, x: event.clientX, y: event.clientY, painting, movingDivider};
      if (painting) drag.point = paint.stroke(event);
      surface.classList.toggle("panning", !painting && !movingDivider);
      surface.setPointerCapture(event.pointerId);
      if (movingDivider) moveSplit(event);
    });

    surface.addEventListener("pointermove", event => {
      if (!view || drag?.id !== event.pointerId) return;
      if (drag.painting) {
        drag.point = paint.stroke(event, drag.point);
      } else if (drag.movingDivider) {
        moveSplit(event);
      } else {
        panX += event.clientX - drag.x;
        panY += event.clientY - drag.y;
        drag.x = event.clientX;
        drag.y = event.clientY;
        draw();
      }
    });

    surface.addEventListener("lostpointercapture", event => {
      if (drag?.id !== event.pointerId) return;
      if (drag.painting) paint.finish();
      drag = undefined;
      surface.classList.remove("panning");
    });

    return {
      draw, compare, resetZoom, resetSplit: () => { split.value = "50"; draw(); },
      get view() { return view; }, get dragging() { return Boolean(drag); },
    };
  }

  function canvasLoading() {
    const preview = byId("dropzone").closest(".preview"), overlay = byId("canvas-progress");
    const ring = byId("render-ring"), stage = byId("render-stage"), time = byId("render-time");
    const grid = byId("tile-grid");
    let timer, tiles = [];

    function build(view, image) {
      const {width, height} = view || {};
      if (!width || !height || !image) return;
      const cell = Math.max(36, Math.sqrt(width * height / 900));
      const columns = clamp(Math.round(width / cell), 4, 48), rows = clamp(Math.round(height / cell), 4, 48);
      grid.style.gridTemplateColumns = `repeat(${columns}, 1fr)`;
      grid.style.gridTemplateRows = `repeat(${rows}, 1fr)`;
      tiles = [];
      for (let row = 0; row < rows; row++) {
        for (let column = 0; column < columns; column++) {
          tiles.push(UI.el("i", {style: {
            "--img": `url("${image}")`, "--bs": `${columns * 100}% ${rows * 100}%`,
            "--bp": `${column / (columns - 1) * 100}% ${row / (rows - 1) * 100}%`,
          }}));
        }
      }
      grid.replaceChildren(...tiles);
    }

    function progress(value) {
      const percentage = Math.round(value * 100);
      byId("ring-fg").style.strokeDashoffset = String(100 - value * 100);
      ring.setAttribute("aria-valuenow", percentage);
      byId("render-percent").textContent = percentage + "%";
      const fraction = clamp((value - 0.12) / 0.85, 0, 1), built = Math.floor(fraction * tiles.length);
      tiles.forEach((tile, index) => {
        tile.classList.toggle("built", index < built);
        tile.classList.toggle("active", index === built && fraction > 0);
      });
    }

    function message(text) {
      if (stage.textContent !== text) stage.textContent = text;
    }

    function show(text = "", {elapsed = false, elapsedMs = 0, determinate = false, onTick} = {}) {
      clearInterval(timer);
      overlay.hidden = !text;
      byId("canvas-spinner").hidden = determinate;
      ring.hidden = byId("render-progress-bar").hidden = !determinate;
      time.hidden = !elapsed;
      byId("cancel-run").hidden = !determinate;
      byId("status").classList.toggle("visually-hidden", Boolean(text));
      message(text);
      if (elapsed) {
        const start = performance.now() - elapsedMs;
        const tick = () => {
          const now = performance.now();
          time.textContent = clock((now - start) / 1000) + " elapsed";
          onTick?.(now);
        };
        tick();
        timer = setInterval(tick, determinate ? 250 : 1000);
      }
    }

    function animate(active, view, image) {
      preview.classList.toggle("is-rendering", active);
      scanning(false);
      if (active) build(view, image);
      else {
        tiles = [];
        grid.replaceChildren();
      }
    }

    function scanning(active) {
      preview.classList.toggle("scanning", active);
    }

    return {show, message, progress, animate, scanning};
  }

  function historyPanel({fetchPage, onOpen, onDelete, cacheKey, empty, open = true, onToggle}) {
    const panel = byId("history"), list = byId("history-list"), scroll = byId("history-scroll");
    const sentinel = byId("history-sentinel"), status = byId("history-status"), toggle = byId("history-toggle");
    let next = null, loading = false, generation = 0, current;

    function select(name) {
      current = name;
      for (const tile of list.querySelectorAll(".history-item")) tile.classList.toggle("current", tile.dataset.name === name);
    }

    function render(items, append = false, fresh) {
      const existing = new Set(append ? [...list.querySelectorAll("[data-name]")].map(el => el.dataset.name) : []);
      const tiles = items.filter(item => !existing.has(item.name)).map((item, index) =>
        UI.historyTile(item, {index, fresh: item.name === fresh, current: item.name === current, onOpen, onDelete}));
      if (tiles.length) list.querySelector(".history-empty")?.remove();
      if (append) list.append(...tiles);
      else list.replaceChildren(...tiles);
      if (!append && !items.length) list.append(UI.el("li", {class: "history-empty", text: empty}));
    }

    async function load(reset = true, fresh) {
      if (reset) generation++;
      else if (loading || next == null) return;
      const request = generation;
      loading = true;
      // A user selection made while this page is loading must win.
      if (fresh) select(fresh);
      status.textContent = "Loading…";
      try {
        const page = await fetchPage(reset ? 0 : next);
        if (request !== generation) return;
        render(page.items, !reset, fresh);
        if (reset && cacheKey) UI.store.set(cacheKey, page.items);
        next = page.next;
        status.textContent = "";
      } catch {
        if (request === generation) status.textContent = "Could not load history.";
        return;
      } finally {
        if (request === generation) loading = false;
      }
      requestAnimationFrame(fill);
    }

    function fill() {
      if (next == null || loading || panel.hidden) return;
      const nearEnd = matchMedia("(max-width: 760px)").matches
        ? list.scrollWidth - list.clientWidth - list.scrollLeft < 400
        : sentinel.getBoundingClientRect().top < scroll.getBoundingClientRect().bottom + 400;
      if (nearEnd) load(false);
    }

    function setOpen(value) {
      panel.hidden = !value;
      panel.closest(".workbench").classList.toggle("no-history", !value);
      toggle.setAttribute("aria-pressed", String(value));
      if (value) requestAnimationFrame(fill);
    }

    toggle.addEventListener("click", () => {
      setOpen(panel.hidden);
      onToggle?.(!panel.hidden);
    });
    byId("history-refresh").addEventListener("click", () => {
      scroll.scrollTop = list.scrollLeft = 0;
      load();
    });
    new IntersectionObserver(fill, {root: scroll, rootMargin: "0px 0px 400px 0px"}).observe(sentinel);
    scroll.addEventListener("scroll", fill, {passive: true});
    list.addEventListener("scroll", fill, {passive: true});
    window.addEventListener("resize", fill);
    setOpen(open);
    if (cacheKey) render(UI.store.get(cacheKey, []).filter(item => typeof item?.name === "string"));
    return {load, select, status};
  }

  Object.assign(UI, {previewCanvas, canvasLoading, historyPanel, clock});
})();
