(() => {
  "use strict";

  const state = {
    summary: null,
    ws: null,
    activeLevel: 1,
    activeIdx: 0,
    cursorLabelIdx: 0,
    showBox: true,
    zoomPresets: [2.2, 3.2, 1.5],
    zoomPresetIdx: 0,
    saving: false,
    pendingUnlockLevel: null,
    currentImage: null,
    currentImageId: null,
    preloadCache: new Map(),
  };

  // DOM refs
  const startView = document.getElementById("start-view");
  const wsView = document.getElementById("workspace-view");
  const peopleGrid = document.getElementById("people-grid");
  const teamCount = document.getElementById("team-count");
  const teamPct = document.getElementById("team-pct");
  const teamBar = document.getElementById("team-progress-bar");
  const teamChips = document.getElementById("team-label-chips");
  const gitSyncBar = document.getElementById("git-sync-bar");

  const wsPersonBadge = document.getElementById("ws-person-badge");
  const levelTabs = document.getElementById("level-tabs");
  const wsPos = document.getElementById("ws-pos");
  const wsDone = document.getElementById("ws-done");
  const wsRemaining = document.getElementById("ws-remaining");
  const wsBar = document.getElementById("ws-progress-bar");

  const metaSource = document.getElementById("meta-source");
  const metaKind = document.getElementById("meta-kind");
  const metaConf = document.getElementById("meta-conf");
  const metaPx = document.getElementById("meta-px");
  const metaSibling = document.getElementById("meta-sibling");

  const btnToggleBox = document.getElementById("btn-toggle-box");
  const btnCycleZoom = document.getElementById("btn-cycle-zoom");
  const canvasCloseup = document.getElementById("canvas-closeup");
  const canvasFull = document.getElementById("canvas-full");

  const savedStatus = document.getElementById("saved-status");
  const btnClearLabel = document.getElementById("btn-clear-label");
  const labelGrid = document.getElementById("label-grid");
  const labelHelp = document.getElementById("label-help");
  const otherBox = document.getElementById("other-box");
  const otherInput = document.getElementById("other-input");
  const inlineFeedback = document.getElementById("inline-feedback");

  const unlockModal = document.getElementById("unlock-modal");
  const unlockTitle = document.getElementById("unlock-title");
  const unlockMessage = document.getElementById("unlock-message");

  async function apiGet(url) {
    const res = await fetch(url, { cache: "no-store" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  async function apiPost(url, payload) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  function formatRelativeTime(iso) {
    if (!iso) return "Not started yet";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return `Last saved ${d.toLocaleString()}`;
  }

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // ---------------- START SCREEN ----------------
  async function loadStartScreen() {
    startView.classList.add("active");
    wsView.classList.remove("active");
    state.ws = null;

    const summary = await apiGet("/api/state");
    state.summary = summary;
    renderStartScreen();
  }

  function renderStartScreen() {
    const s = state.summary;
    if (!s) return;

    teamCount.textContent = `${s.team.done.toLocaleString()} / ${s.team.total.toLocaleString()}`;
    teamPct.textContent = `${s.team.pct.toFixed(1)}%`;
    teamBar.style.width = `${Math.min(100, s.team.pct)}%`;

    const labelById = Object.fromEntries(s.labels.map((l) => [l.id, l]));
    teamChips.innerHTML = "";
    const entries = Object.entries(s.team.label_counts).sort((a, b) => b[1] - a[1]);
    if (entries.length === 0) {
      const span = document.createElement("span");
      span.className = "muted small";
      span.textContent = "No annotations recorded yet — choose your name below to begin Level 1 (>= 0.10).";
      teamChips.appendChild(span);
    } else {
      for (const [id, count] of entries) {
        const meta = labelById[id] || { name: id, color: "#94a3b8" };
        const chip = document.createElement("span");
        chip.className = "chip";
        chip.innerHTML = `<span class="chip-dot" style="background:${meta.color}"></span><span>${escapeHtml(meta.name)}</span><strong class="mono">${count}</strong>`;
        teamChips.appendChild(chip);
      }
    }

    if (s.git && s.git.in_git) {
      if (s.git.dirty_files.length > 0) {
        gitSyncBar.textContent = `Local unsynced annotation changes (${s.git.dirty_files.length} file${s.git.dirty_files.length > 1 ? "s" : ""}) — commit & push fp_labeler/annotations/ when ready.`;
      } else {
        gitSyncBar.textContent = "Git status: fp_labeler/annotations/ is clean with the latest commit.";
      }
    } else {
      gitSyncBar.textContent = "Saving locally to separate JSON files under fp_labeler/annotations/.";
    }

    peopleGrid.innerHTML = "";
    for (const p of s.people) {
      const card = document.createElement("div");
      card.className = "person-card";

      const lvlRowsHtml = p.levels
        .map((lv, idx) => {
          const lvMeta = s.levels[idx];
          const cls = lv.unlocked ? (lv.complete ? "level-row done" : "level-row") : "level-row locked";
          let statusBadge = `<span class="mono muted">${lv.done}/${lv.total}</span>`;
          if (!lv.unlocked) {
            statusBadge = `<span class="badge-lock">&#x1F512; Unlocks after L${lv.level - 1}</span>`;
          } else if (lv.complete) {
            statusBadge = `<span class="badge-done">&#x2713; ${lv.done}/${lv.total}</span>`;
          }
          return `
            <div class="${cls}">
              <div class="level-row-top">
                <span>${escapeHtml(lvMeta.name)}</span>
                ${statusBadge}
              </div>
              <div class="progress-track">
                <div class="progress-fill" style="width:${Math.min(100, lv.pct)}%"></div>
              </div>
            </div>
          `;
        })
        .join("");

      const allComplete = p.done >= p.total;
      const ctaText = allComplete
        ? `Review Labels (${p.name})`
        : p.done === 0
          ? `Start Level 1 as ${p.name}`
          : `Continue Level ${p.resume_level} as ${p.name}`;

      card.innerHTML = `
        <div class="person-card-head">
          <div class="person-name">${escapeHtml(p.name)}</div>
          <span class="pct-pill">${p.pct.toFixed(1)}%</span>
        </div>
        <div class="small muted mono">${p.done.toLocaleString()} / ${p.total.toLocaleString()} boxes labeled</div>
        <div class="level-list">${lvlRowsHtml}</div>
        <div class="person-card-foot">
          <div class="small muted">${escapeHtml(formatRelativeTime(p.updated_at))}</div>
          <button class="btn btn-primary btn-block" data-person="${escapeHtml(p.name)}">${escapeHtml(ctaText)}</button>
        </div>
      `;

      card.querySelector("button").addEventListener("click", () => enterWorkspace(p.name));
      peopleGrid.appendChild(card);
    }
  }

  // ---------------- WORKSPACE ----------------
  async function enterWorkspace(person) {
    const ws = await apiGet(`/api/workspace?person=${encodeURIComponent(person)}`);
    state.ws = ws;
    state.activeLevel = ws.active_level || 1;
    state.activeIdx = pickInitialIndex(state.activeLevel);

    startView.classList.remove("active");
    wsView.classList.add("active");
    wsPersonBadge.textContent = ws.person;

    renderLevelTabs();
    renderLabelGrid();
    await loadCurrentItem();
  }

  function currentItems() {
    if (!state.ws) return [];
    return state.ws.items_by_level[String(state.activeLevel)] || [];
  }

  function currentItem() {
    const items = currentItems();
    return items[state.activeIdx] || null;
  }

  function pickInitialIndex(lv) {
    const ws = state.ws;
    const items = ws.items_by_level[String(lv)] || [];
    if (items.length === 0) return 0;
    const savedRaw = Number(ws.last_index_by_level?.[String(lv)] ?? 0);
    const saved = Math.max(0, Math.min(items.length - 1, savedRaw));
    if (!ws.annotations[items[saved].id]) return saved;
    const firstUnlabeled = items.findIndex((it) => !ws.annotations[it.id]);
    return firstUnlabeled >= 0 ? firstUnlabeled : saved;
  }

  function renderLevelTabs() {
    const ws = state.ws;
    if (!ws) return;
    levelTabs.innerHTML = "";
    for (const lvMeta of ws.levels) {
      const st = ws.level_status[String(lvMeta.level)];
      const btn = document.createElement("button");
      btn.className = "level-tab";
      if (lvMeta.level === state.activeLevel) btn.classList.add("active");
      if (!st.unlocked) btn.classList.add("locked");
      if (st.complete) btn.classList.add("complete");

      const prefix = !st.unlocked ? "🔒 " : st.complete ? "✓ " : "";
      btn.textContent = `${prefix}L${lvMeta.level}: ${lvMeta.short} (${st.done}/${st.total})`;
      btn.disabled = !st.unlocked;
      btn.title = st.unlocked
        ? lvMeta.description
        : `Complete 100% of Level ${lvMeta.level - 1} to unlock`;
      btn.addEventListener("click", () => switchLevel(lvMeta.level));
      levelTabs.appendChild(btn);
    }
  }

  async function switchLevel(lv) {
    if (!state.ws) return;
    const st = state.ws.level_status[String(lv)];
    if (!st || !st.unlocked) return;
    state.activeLevel = lv;
    state.activeIdx = pickInitialIndex(lv);
    renderLevelTabs();
    await loadCurrentItem();
    persistCursor();
  }

  function renderStatsHeader() {
    const ws = state.ws;
    const items = currentItems();
    const st = ws.level_status[String(state.activeLevel)];
    wsPos.textContent = `Item ${items.length ? state.activeIdx + 1 : 0} / ${items.length}`;
    wsDone.textContent = `Done ${st.done} / ${st.total}`;
    wsRemaining.textContent = `${st.remaining} left`;
    wsBar.style.width = `${Math.min(100, st.pct)}%`;
  }

  function renderLabelGrid() {
    const ws = state.ws;
    if (!ws) return;
    const item = currentItem();
    const saved = item ? ws.annotations[item.id] : null;

    labelGrid.innerHTML = "";
    ws.labels.forEach((lbl, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "label-btn";
      if (idx === state.cursorLabelIdx) btn.classList.add("cursor");
      if (saved && saved.label === lbl.id) btn.classList.add("chosen");

      const shortcut = lbl.key ? String(lbl.key).toUpperCase() : idx < 9 ? String(idx + 1) : idx === 9 ? "0" : "";
      btn.innerHTML = `
        <span class="label-accent" style="background:${lbl.color}"></span>
        <div class="label-top">
          <span class="label-name">${escapeHtml(lbl.name)}</span>
          ${shortcut ? `<span class="label-key">${shortcut}</span>` : ""}
        </div>
      `;
      btn.title = lbl.hint;

      btn.addEventListener("click", () => {
        btn.blur();
        state.cursorLabelIdx = idx;
        updateLabelCursorUI();
        if (lbl.id === "other") {
          openOtherInput(true);
        } else {
          submitLabel(lbl.id, "");
        }
      });
      labelGrid.appendChild(btn);
    });

    updateSavedBanner();
    updateLabelCursorUI();
  }

  function updateLabelCursorUI() {
    const buttons = labelGrid.querySelectorAll(".label-btn");
    const item = currentItem();
    const saved = item && state.ws ? state.ws.annotations[item.id] : null;
    buttons.forEach((btn, idx) => {
      btn.classList.toggle("cursor", idx === state.cursorLabelIdx);
      const lbl = state.ws.labels[idx];
      btn.classList.toggle("chosen", Boolean(saved && saved.label === lbl.id));
    });
    const cur = state.ws.labels[state.cursorLabelIdx];
    labelHelp.innerHTML = cur ? `<strong>${escapeHtml(cur.name)}:</strong> ${escapeHtml(cur.hint)}` : "";
    syncOtherVisibility();
  }

  function syncOtherVisibility() {
    if (!state.ws) return;
    const item = currentItem();
    const saved = item ? state.ws.annotations[item.id] : null;
    const highlighted = state.ws.labels[state.cursorLabelIdx];
    const showOther =
      (highlighted && highlighted.id === "other") ||
      (saved && saved.label === "other");
    otherBox.classList.toggle("hidden", !showOther);
  }

  function openOtherInput(focusNow) {
    otherBox.classList.remove("hidden");
    if (focusNow) {
      otherInput.focus();
      otherInput.select();
    }
  }

  function updateSavedBanner() {
    const item = currentItem();
    if (!item || !state.ws) {
      btnClearLabel.disabled = true;
      savedStatus.className = "saved-status unlabeled";
      savedStatus.textContent = "No items";
      return;
    }
    const saved = state.ws.annotations[item.id];
    btnClearLabel.disabled = !saved;
    if (!saved) {
      savedStatus.className = "saved-status unlabeled";
      savedStatus.textContent = "Unlabeled";
      return;
    }
    const lbl = state.ws.labels.find((l) => l.id === saved.label);
    const name = lbl ? lbl.name : saved.label;
    savedStatus.className = "saved-status saved";
    savedStatus.textContent =
      saved.label === "other" && saved.other_text
        ? `Saved: Other (${saved.other_text})`
        : `Saved: ${name}`;
  }

  // ---------------- IMAGE LOADING & CANVAS DRAWING ----------------
  function fetchImageObject(itemId) {
    if (state.preloadCache.has(itemId)) {
      return state.preloadCache.get(itemId);
    }
    const promise = new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = (e) => reject(e);
      img.src = `/api/image?id=${encodeURIComponent(itemId)}`;
    });
    // Keep bounded cache
    if (state.preloadCache.size > 40) {
      const firstKey = state.preloadCache.keys().next().value;
      state.preloadCache.delete(firstKey);
    }
    state.preloadCache.set(itemId, promise);
    return promise;
  }

  function preloadAhead() {
    const items = currentItems();
    for (let offset = 1; offset <= 2; offset++) {
      const idx = state.activeIdx + offset;
      if (idx < items.length) {
        fetchImageObject(items[idx].id).catch(() => {});
      }
    }
  }

  async function loadCurrentItem() {
    inlineFeedback.textContent = "";
    renderStatsHeader();

    const item = currentItem();
    if (!item) {
      clearCanvas(canvasCloseup, "No detections in this level");
      clearCanvas(canvasFull, "No detections in this level");
      updateLabelCursorUI();
      return;
    }

    // Highlight saved label if present, else keep current cursor or reset gently
    const saved = state.ws.annotations[item.id];
    if (saved) {
      const idx = state.ws.labels.findIndex((l) => l.id === saved.label);
      if (idx >= 0) state.cursorLabelIdx = idx;
      otherInput.value = saved.label === "other" ? saved.other_text || "" : "";
    } else {
      otherInput.value = "";
    }

    updateSavedBanner();
    updateLabelCursorUI();

    metaSource.textContent = item.source;
    metaKind.textContent = item.kind === "neg_fp" ? "Empty-road frame" : "Pothole-img background";
    metaConf.textContent = `conf ${Number(item.stage1_conf).toFixed(3)}`;
    if (item.img_box_total > 1) {
      metaSibling.classList.remove("hidden");
      metaSibling.textContent = `Box ${item.img_box_index} of ${item.img_box_total} on this image`;
    } else {
      metaSibling.classList.add("hidden");
    }

    state.currentImageId = item.id;
    try {
      const img = await fetchImageObject(item.id);
      if (state.currentImageId !== item.id) return;
      state.currentImage = img;

      const bw = Math.round((item.box[2] - item.box[0]) * img.naturalWidth);
      const bh = Math.round((item.box[3] - item.box[1]) * img.naturalHeight);
      metaPx.textContent = `${bw}×${bh} px (in ${img.naturalWidth}×${img.naturalHeight})`;

      drawCanvases();
      preloadAhead();
    } catch (err) {
      if (state.currentImageId !== item.id) return;
      state.currentImage = null;
      clearCanvas(canvasCloseup, "Failed to load image");
      clearCanvas(canvasFull, String(err.message || err));
    }
  }

  function sizeCanvasToDisplay(canvas) {
    const rect = canvas.parentElement.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(100, Math.floor(rect.width));
    const h = Math.max(100, Math.floor(rect.height));
    if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(h * dpr);
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, w, h };
  }

  function clearCanvas(canvas, msg) {
    const { ctx, w, h } = sizeCanvasToDisplay(canvas);
    ctx.fillStyle = "#060910";
    ctx.fillRect(0, 0, w, h);
    if (msg) {
      ctx.fillStyle = "#93a1b8";
      ctx.font = "13px Inter, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(msg, w / 2, h / 2);
    }
  }

  function drawCanvases() {
    const item = currentItem();
    const img = state.currentImage;
    if (!item || !img) return;
    drawCloseup(img, item);
    drawFull(img, item);
  }

  function drawCloseup(img, item) {
    const { ctx, w, h } = sizeCanvasToDisplay(canvasCloseup);
    ctx.fillStyle = "#060910";
    ctx.fillRect(0, 0, w, h);

    const iw = img.naturalWidth;
    const ih = img.naturalHeight;
    const [nx1, ny1, nx2, ny2] = item.box;
    const bx1 = nx1 * iw;
    const by1 = ny1 * ih;
    const bx2 = nx2 * iw;
    const by2 = ny2 * ih;
    const bw = Math.max(2, bx2 - bx1);
    const bh = Math.max(2, by2 - by1);
    const cx = (bx1 + bx2) / 2;
    const cy = (by1 + by2) / 2;

    const zoom = state.zoomPresets[state.zoomPresetIdx];
    const canvasAR = w / h;

    // Ensure at least zoom x context around the box AND a minimum readable crop size (150px)
    let cropW = Math.max(150, bw * zoom);
    let cropH = Math.max(150, bh * zoom);
    if (cropW / cropH < canvasAR) {
      cropW = cropH * canvasAR;
    } else {
      cropH = cropW / canvasAR;
    }

    // Clamp crop dimensions if larger than image
    if (cropW > iw || cropH > ih) {
      const scale = Math.min(iw / cropW, ih / cropH);
      // Wait: if we want the whole image dimension without distortion, expand along letterbox later
      cropW = Math.min(cropW, iw);
      cropH = Math.min(cropH, ih);
    }

    let sx = Math.max(0, Math.min(iw - cropW, cx - cropW / 2));
    let sy = Math.max(0, Math.min(ih - cropH, cy - cropH / 2));

    // Fit cropped region preserving aspect ratio inside (w, h)
    const drawScale = Math.min(w / cropW, h / cropH);
    const dw = cropW * drawScale;
    const dh = cropH * drawScale;
    const dx = (w - dw) / 2;
    const dy = (h - dh) / 2;

    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(img, sx, sy, cropW, cropH, dx, dy, dw, dh);

    if (state.showBox) {
      const rx = dx + (bx1 - sx) * drawScale;
      const ry = dy + (by1 - sy) * drawScale;
      const rw = bw * drawScale;
      const rh = bh * drawScale;

      ctx.save();
      // Subtle dark outer halo + crisp dashed inner border so thin cracks stay visible
      ctx.strokeStyle = "rgba(0, 0, 0, 0.8)";
      ctx.lineWidth = 3;
      ctx.setLineDash([6, 4]);
      ctx.strokeRect(rx, ry, rw, rh);

      ctx.strokeStyle = "#22d3ee";
      ctx.lineWidth = 1.75;
      ctx.setLineDash([6, 4]);
      ctx.strokeRect(rx, ry, rw, rh);

      // Corner ticks slightly outside box
      ctx.setLineDash([]);
      ctx.lineWidth = 2.5;
      const tick = Math.min(12, Math.max(6, Math.min(rw, rh) * 0.25));
      drawCorners(ctx, rx, ry, rw, rh, tick, "#f59e0b");
      ctx.restore();
    }
  }

  function drawFull(img, item) {
    const { ctx, w, h } = sizeCanvasToDisplay(canvasFull);
    ctx.fillStyle = "#060910";
    ctx.fillRect(0, 0, w, h);

    const iw = img.naturalWidth;
    const ih = img.naturalHeight;
    const scale = Math.min(w / iw, h / ih);
    const dw = iw * scale;
    const dh = ih * scale;
    const dx = (w - dw) / 2;
    const dy = (h - dh) / 2;

    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(img, 0, 0, iw, ih, dx, dy, dw, dh);

    if (!state.showBox) return;

    // Sibling proposals in same image (subtle dashed)
    const siblings = (state.ws && state.ws.siblings_by_image?.[item.image]) || [];
    for (const sib of siblings) {
      if (sib.id === item.id) continue;
      const sx = dx + sib.box[0] * dw;
      const sy = dy + sib.box[1] * dh;
      const sw = (sib.box[2] - sib.box[0]) * dw;
      const sh = (sib.box[3] - sib.box[1]) * dh;
      ctx.save();
      ctx.strokeStyle = "rgba(148, 163, 184, 0.55)";
      ctx.lineWidth = 1.25;
      ctx.setLineDash([4, 4]);
      ctx.strokeRect(sx, sy, sw, sh);
      ctx.restore();
    }

    // Active box
    const rx = dx + item.box[0] * dw;
    const ry = dy + item.box[1] * dh;
    const rw = Math.max(4, (item.box[2] - item.box[0]) * dw);
    const rh = Math.max(4, (item.box[3] - item.box[1]) * dh);

    ctx.save();
    ctx.strokeStyle = "rgba(0, 0, 0, 0.85)";
    ctx.lineWidth = 4;
    ctx.strokeRect(rx, ry, rw, rh);

    ctx.strokeStyle = "#22d3ee";
    ctx.lineWidth = 2;
    ctx.strokeRect(rx, ry, rw, rh);

    const tick = Math.min(14, Math.max(7, Math.min(rw, rh) * 0.4));
    drawCorners(ctx, rx, ry, rw, rh, tick, "#f59e0b");

    // Confidence pill above/below box
    const tag = `conf ${Number(item.stage1_conf).toFixed(2)}`;
    ctx.font = "600 11px ui-monospace, monospace";
    const tw = ctx.measureText(tag).width + 10;
    const ty = ry > 22 ? ry - 20 : Math.min(h - 20, ry + rh + 4);
    const tx = Math.max(4, Math.min(w - tw - 4, rx));
    ctx.fillStyle = "rgba(11, 15, 23, 0.88)";
    ctx.fillRect(tx, ty, tw, 17);
    ctx.strokeStyle = "#22d3ee";
    ctx.lineWidth = 1;
    ctx.strokeRect(tx, ty, tw, 17);
    ctx.fillStyle = "#eef2f9";
    ctx.textBaseline = "middle";
    ctx.fillText(tag, tx + 5, ty + 8.5);
    ctx.restore();
  }

  function drawCorners(ctx, x, y, w, h, len, color) {
    ctx.strokeStyle = color;
    ctx.beginPath();
    // top-left
    ctx.moveTo(x, y + len); ctx.lineTo(x, y); ctx.lineTo(x + len, y);
    // top-right
    ctx.moveTo(x + w - len, y); ctx.lineTo(x + w, y); ctx.lineTo(x + w, y + len);
    // bottom-left
    ctx.moveTo(x, y + h - len); ctx.lineTo(x, y + h); ctx.lineTo(x + len, y + h);
    // bottom-right
    ctx.moveTo(x + w - len, y + h); ctx.lineTo(x + w, y + h); ctx.lineTo(x + w, y + h - len);
    ctx.stroke();
  }

  // ---------------- NAVIGATION & SAVING ----------------
  function persistCursor() {
    if (!state.ws) return;
    state.ws.last_index_by_level[String(state.activeLevel)] = state.activeIdx;
    apiPost("/api/cursor", {
      person: state.ws.person,
      level: state.activeLevel,
      cursor_index: state.activeIdx,
    }).catch(() => {});
  }

  async function goRelative(delta) {
    const items = currentItems();
    if (items.length === 0) return;
    const next = Math.max(0, Math.min(items.length - 1, state.activeIdx + delta));
    if (next === state.activeIdx) return;
    state.activeIdx = next;
    await loadCurrentItem();
    persistCursor();
  }

  async function jumpNextUnlabeled(fromIdx = state.activeIdx) {
    const items = currentItems();
    if (items.length === 0) return;
    // First search strictly after current index, then wrap from 0
    for (let i = fromIdx + 1; i < items.length; i++) {
      if (!state.ws.annotations[items[i].id]) {
        state.activeIdx = i;
        await loadCurrentItem();
        persistCursor();
        return;
      }
    }
    for (let i = 0; i <= fromIdx; i++) {
      if (!state.ws.annotations[items[i].id]) {
        state.activeIdx = i;
        await loadCurrentItem();
        persistCursor();
        return;
      }
    }
    // Everything in this level is labeled! Stay or advance +1 if possible
    if (state.activeIdx + 1 < items.length) {
      state.activeIdx += 1;
    }
    await loadCurrentItem();
    persistCursor();
  }

  async function submitLabel(labelId, otherText) {
    const item = currentItem();
    if (!item || !state.ws || state.saving) return;

    if (labelId === "other" && !otherText.trim()) {
      inlineFeedback.textContent = "Please type what 'Other' is before saving.";
      openOtherInput(true);
      return;
    }

    const items = currentItems();
    // Compute next cursor index to save right inside the annotate call so reload resumes ahead
    let nextIdx = state.activeIdx;
    const afterUnlabeled = items.findIndex(
      (it, idx) => idx > state.activeIdx && !state.ws.annotations[it.id]
    );
    if (afterUnlabeled >= 0) {
      nextIdx = afterUnlabeled;
    } else if (state.activeIdx + 1 < items.length) {
      nextIdx = state.activeIdx + 1;
    }

    state.saving = true;
    inlineFeedback.textContent = "";
    try {
      const resp = await apiPost("/api/annotate", {
        person: state.ws.person,
        item_id: item.id,
        label: labelId,
        other_text: otherText.trim(),
        level: state.activeLevel,
        cursor_index: nextIdx,
      });

      state.ws.annotations[item.id] = resp.saved;
      state.ws.level_status = resp.level_status;
      state.ws.last_index_by_level[String(state.activeLevel)] = nextIdx;
      renderLevelTabs();

      if (resp.just_unlocked_level) {
        showUnlockModal(resp.just_unlocked_level);
      }

      if (document.activeElement === otherInput) {
        otherInput.blur();
      }

      if (nextIdx !== state.activeIdx) {
        state.activeIdx = nextIdx;
        await loadCurrentItem();
      } else {
        renderStatsHeader();
        updateSavedBanner();
        updateLabelCursorUI();
      }
    } catch (err) {
      inlineFeedback.textContent = `Save failed: ${err.message}`;
    } finally {
      state.saving = false;
    }
  }

  async function clearLabel() {
    const item = currentItem();
    if (!item || !state.ws || state.saving || !state.ws.annotations[item.id]) return;
    state.saving = true;
    inlineFeedback.textContent = "";
    try {
      const resp = await apiPost("/api/clear", { person: state.ws.person, item_id: item.id });
      delete state.ws.annotations[item.id];
      state.ws.level_status = resp.level_status;
      renderLevelTabs();
      renderStatsHeader();
      renderLabelGrid();
      updateLabelCursorUI();
      inlineFeedback.textContent = "Label cleared.";
    } catch (err) {
      inlineFeedback.textContent = `Clear failed: ${err.message}`;
    } finally {
      state.saving = false;
    }
  }

  function confirmHighlightedLabel() {
    if (!state.ws) return;
    const lbl = state.ws.labels[state.cursorLabelIdx];
    if (!lbl) return;
    if (lbl.id === "other") {
      const text = otherInput.value.trim();
      if (!text) {
        openOtherInput(true);
        inlineFeedback.textContent = "Describe what 'Other' is, then press Enter.";
        return;
      }
      submitLabel("other", text);
    } else {
      submitLabel(lbl.id, "");
    }
  }

  function showUnlockModal(newLv) {
    state.pendingUnlockLevel = newLv;
    const lvMeta = state.ws.levels.find((l) => l.level === newLv);
    unlockTitle.textContent = `Level ${newLv} Unlocked!`;
    unlockMessage.textContent = lvMeta
      ? `You finished all detections in Level ${newLv - 1}! ${lvMeta.name} (${state.ws.level_status[String(newLv)].total} detections) is now open.`
      : `Level ${newLv} is now unlocked!`;
    unlockModal.classList.remove("hidden");
  }

  function hideUnlockModal() {
    unlockModal.classList.add("hidden");
    state.pendingUnlockLevel = null;
  }

  // ---------------- KEYBOARD & BUTTON HANDLERS ----------------
  document.addEventListener("keydown", (e) => {
    if (!wsView.classList.contains("active")) return;

    if (!unlockModal.classList.contains("hidden")) {
      if (e.key === "Escape") {
        hideUnlockModal();
      } else if (e.key === "Enter" && state.pendingUnlockLevel) {
        const target = state.pendingUnlockLevel;
        hideUnlockModal();
        switchLevel(target);
      }
      return;
    }

    const inInput = document.activeElement === otherInput;
    if (inInput) {
      if (e.key === "Enter") {
        e.preventDefault();
        submitLabel("other", otherInput.value);
      } else if (e.key === "Escape") {
        e.preventDefault();
        otherInput.blur();
      }
      return;
    }

    const n = state.ws ? state.ws.labels.length : 0;
    if (!n) return;

    switch (e.key) {
      case "ArrowRight":
        e.preventDefault();
        state.cursorLabelIdx = (state.cursorLabelIdx + 1) % n;
        updateLabelCursorUI();
        break;
      case "ArrowLeft":
        e.preventDefault();
        state.cursorLabelIdx = (state.cursorLabelIdx - 1 + n) % n;
        updateLabelCursorUI();
        break;
      case "ArrowDown":
        e.preventDefault();
        state.cursorLabelIdx = (state.cursorLabelIdx + 2) % n;
        updateLabelCursorUI();
        break;
      case "ArrowUp":
        e.preventDefault();
        state.cursorLabelIdx = (state.cursorLabelIdx - 2 + n) % n;
        updateLabelCursorUI();
        break;
      case "Enter":
      case " ":
        e.preventDefault();
        confirmHighlightedLabel();
        break;
      case "[":
        e.preventDefault();
        goRelative(-1);
        break;
      case "]":
        e.preventDefault();
        goRelative(1);
        break;
      case "Backspace":
      case "Delete":
        e.preventDefault();
        clearLabel();
        break;
      case "u":
      case "U":
        e.preventDefault();
        jumpNextUnlabeled();
        break;
      case "b":
      case "B":
        e.preventDefault();
        state.showBox = !state.showBox;
        btnToggleBox.textContent = `Box: ${state.showBox ? "ON" : "OFF"} (B)`;
        drawCanvases();
        break;
      case "z":
      case "Z":
        e.preventDefault();
        state.zoomPresetIdx = (state.zoomPresetIdx + 1) % state.zoomPresets.length;
        btnCycleZoom.textContent = `Zoom: ${state.zoomPresets[state.zoomPresetIdx].toFixed(1)}× (Z)`;
        drawCanvases();
        break;
      case "Escape":
        e.preventDefault();
        loadStartScreen();
        break;
      default: {
        // Each label's own "key" (manifest); older manifests: 1..9 and 0 -> label indices 0..9
        let pickIdx = -1;
        if (e.ctrlKey || e.metaKey || e.altKey) break;
        if (state.ws.labels.some((l) => l.key)) {
          pickIdx = state.ws.labels.findIndex((l) => l.key && String(l.key).toLowerCase() === e.key.toLowerCase());
        } else if (e.key >= "1" && e.key <= "9") pickIdx = Number(e.key) - 1;
        else if (e.key === "0") pickIdx = 9;
        if (pickIdx >= 0 && pickIdx < n) {
          e.preventDefault();
          state.cursorLabelIdx = pickIdx;
          updateLabelCursorUI();
          const lbl = state.ws.labels[pickIdx];
          if (lbl.id === "other") {
            openOtherInput(true);
          } else {
            submitLabel(lbl.id, "");
          }
        }
        break;
      }
    }
  });

  document.getElementById("btn-refresh-state").addEventListener("click", loadStartScreen);
  document.getElementById("btn-back-start").addEventListener("click", loadStartScreen);
  document.getElementById("btn-prev").addEventListener("click", () => goRelative(-1));
  document.getElementById("btn-next").addEventListener("click", () => goRelative(1));
  document.getElementById("btn-next-unlabeled").addEventListener("click", () => jumpNextUnlabeled());
  document.getElementById("btn-confirm-highlighted").addEventListener("click", confirmHighlightedLabel);
  document.getElementById("btn-save-other").addEventListener("click", () => submitLabel("other", otherInput.value));
  btnClearLabel.addEventListener("click", () => {
    btnClearLabel.blur();
    clearLabel();
  });
  btnToggleBox.addEventListener("click", () => {
    state.showBox = !state.showBox;
    btnToggleBox.textContent = `Box: ${state.showBox ? "ON" : "OFF"} (B)`;
    drawCanvases();
  });
  btnCycleZoom.addEventListener("click", () => {
    state.zoomPresetIdx = (state.zoomPresetIdx + 1) % state.zoomPresets.length;
    btnCycleZoom.textContent = `Zoom: ${state.zoomPresets[state.zoomPresetIdx].toFixed(1)}× (Z)`;
    drawCanvases();
  });
  document.getElementById("btn-unlock-stay").addEventListener("click", hideUnlockModal);
  document.getElementById("btn-unlock-go").addEventListener("click", () => {
    const target = state.pendingUnlockLevel;
    hideUnlockModal();
    if (target) switchLevel(target);
  });

  window.addEventListener("resize", () => {
    if (wsView.classList.contains("active")) drawCanvases();
  });

  // Boot
  loadStartScreen().catch((err) => {
    peopleGrid.innerHTML = `<div class="person-card">Failed to connect to server: ${escapeHtml(err.message)}</div>`;
  });
})();
