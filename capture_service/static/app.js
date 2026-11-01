"use strict";

(() => {
  const $ = id => document.getElementById(id);
  const PAGE_SIZE = 24;
  const state = {status:null, ready:false, busy:false, dirty:false, settingsLoaded:false,
    statusPromise:null, statusTimer:null, statusRefreshQueued:false, statusGeneration:0,
    gallery:[], galleryTotal:0, offset:0, galleryLoading:false, gallerySignature:"", galleryRequest:0,
    selected:0, previewBusy:false, previewUrl:null, previewLoaded:false, toastTimer:null, speakerBusy:false, voiceBusy:false};
  const dateTime = new Intl.DateTimeFormat(undefined, {month:"short", day:"numeric", hour:"numeric", minute:"2-digit", second:"2-digit"});
  const timeOnly = new Intl.DateTimeFormat(undefined, {hour:"numeric", minute:"2-digit", second:"2-digit"});

  function date(value, short=false) {
    if (!value) return "—";
    const d = new Date(value);
    return Number.isNaN(d.getTime()) ? "—" : (short ? timeOnly : dateTime).format(d);
  }
  function bytes(value) {
    const n = Math.max(0, Number(value)||0);
    if (n >= 1e9) return `${(n/1e9).toFixed(1)} GB`;
    if (n >= 1e6) return `${(n/1e6).toFixed(1)} MB`;
    if (n >= 1e3) return `${Math.round(n/1e3)} KB`;
    return `${Math.round(n)} B`;
  }
  function safeUrl(value) {
    if (!value) return "";
    try {
      const url = new URL(value, location.href);
      return url.origin === location.origin && /https?:/.test(url.protocol) ? url.href : "";
    } catch { return ""; }
  }
  function toast(message, error=false) {
    clearTimeout(state.toastTimer);
    $("toast").textContent = message;
    $("toast").classList.toggle("error", error);
    $("toast").hidden = false;
    state.toastTimer = setTimeout(() => { $("toast").hidden = true; }, error ? 7000 : 3500);
  }
  async function jsonRequest(path, options={}) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(path, {...options, cache:"no-store", signal:controller.signal});
      const text = await response.text();
      let data;
      try { data = text ? JSON.parse(text) : {}; }
      catch { throw new Error("The Pi returned an unexpected response. Try refreshing the page."); }
      if (!response.ok || data.ok === false) {
        const message = typeof data.error === "string" ? data.error : data.message;
        throw new Error(message || `Request failed (${response.status}).`);
      }
      return data;
    } catch (error) {
      if (error.name === "AbortError") throw new Error("The Pi took too long to respond. Check its connection.");
      if (error instanceof TypeError) throw new Error("Cannot reach the Pi. Check that it is powered on and connected.");
      throw error;
    } finally { clearTimeout(timeout); }
  }
  async function post(path, payload) {
    if (!state.status?.csrf_token) throw new Error("Waiting for the Pi connection. Please try again.");
    const result = await jsonRequest(path, {method:"POST", headers:{"Content-Type":"application/json", "X-CSRF-Token":state.status.csrf_token}, body:JSON.stringify(payload)});
    // A status poll issued before this successful change may now be stale.
    state.statusGeneration += 1;
    return result;
  }

  function syncModeFields() {
    const motion = $("mode").value === "motion";
    $("motion-fields").hidden = !motion;
    $("interval-field").hidden = motion;
    $("background-field").hidden = !motion;
    $("interval-seconds").disabled = motion;
    $("background-interval-seconds").disabled = !motion;
    $("motion-threshold").disabled = !motion;
    $("cooldown-seconds").disabled = !motion;
    $("mode-help").textContent = motion ? "Save changes in the scene, plus occasional background examples." : "Save one image at each interval, whether or not the scene changes.";
  }
  function applyFormSettings(settings) {
    if (!settings) return;
    if (settings.mode) $("mode").value = settings.mode;
    $("rotation-degrees").value = String(settings.rotation_degrees ?? 0);
    for (const [key, id] of [["interval_seconds","interval-seconds"],["background_interval_seconds","background-interval-seconds"],["cooldown_seconds","cooldown-seconds"],["max_storage_gb","storage-limit"]]) {
      if (settings[key] !== undefined && settings[key] !== null) $(id).value = Number(settings[key]);
    }
    if (settings.motion_threshold !== undefined) $("motion-threshold").value = Number((Number(settings.motion_threshold)*100).toFixed(3));
    syncModeFields();
    state.settingsLoaded = true;
  }
  function formSettings() {
    if (!$("settings-form").reportValidity()) return null;
    const motion = $("mode").value === "motion";
    return {mode:$("mode").value, rotation_degrees:Number($("rotation-degrees").value), max_storage_gb:Number($("storage-limit").value),
      ...(motion ? {background_interval_seconds:Number($("background-interval-seconds").value),
        cooldown_seconds:Number($("cooldown-seconds").value),
        motion_threshold:Number($("motion-threshold").value)/100}
        : {interval_seconds:Number($("interval-seconds").value)})};
  }
  function updateControls() {
    const running = Boolean(state.status?.capture?.running);
    $("start-button").disabled = !state.ready || state.busy || running;
    $("stop-button").disabled = !state.ready || state.busy || !running;
    $("snapshot-button").disabled = !state.ready || state.busy || !state.status?.camera?.connected;
    const speakerBusy = state.speakerBusy || Boolean(state.status?.speaker?.busy);
    $("test-speaker-button").disabled = !state.ready || speakerBusy || !state.status?.speaker?.available;
    $("test-speaker-button").textContent = speakerBusy ? "Playing…" : "Test speaker";
    $("spoken-status-enabled").disabled = !state.ready || state.voiceBusy || !state.status?.announcements?.available;
    $("settings-fields").disabled = !state.ready || state.busy;
    $("settings-state").textContent = state.busy ? "Saving…" : state.dirty ? "Not applied yet" : "";
    $("previous-button").disabled = state.galleryLoading || state.offset === 0;
    $("next-button").disabled = state.galleryLoading || state.offset + state.gallery.length >= state.galleryTotal;
    $("latest-button").hidden = state.offset === 0;
    const hasImages = state.galleryTotal > 0;
    $("all-export").setAttribute("aria-disabled", String(!hasImages));
    if (hasImages) $("all-export").href = "/api/export.zip"; else $("all-export").removeAttribute("href");
    const session = state.status?.capture?.session_id;
    $("session-export").setAttribute("aria-disabled", String(!session));
    if (session) $("session-export").href = `/api/export.zip?session_id=${encodeURIComponent(session)}`;
    else $("session-export").removeAttribute("href");
  }
  function setPreviewAspect(width, height) {
    const w = Number(width), h = Number(height);
    if (!(w > 0 && h > 0)) return;
    const ratio = w/h;
    $("preview-stage").style.setProperty("--preview-aspect", `${w} / ${h}`);
    $("preview-stage").style.setProperty("--preview-width-vh", `${68*ratio}dvh`);
    $("preview-stage").closest(".workspace-grid").classList.toggle("portrait-layout", h > w);
  }
  function renderStatus(data) {
    state.status = data; state.ready = true;
    const camera = data.camera || {}, capture = data.capture || {}, storage = data.storage || {};
    $("connection-error").hidden = true;
    $("connection-status").classList.add("connected");
    $("connection-status").lastChild.textContent = "Pi connected";
    const running = Boolean(capture.running), connected = Boolean(camera.connected);
    $("run-state").classList.toggle("collecting", running && connected);
    $("run-state").classList.toggle("unavailable", !connected);
    $("run-state-text").textContent = !connected ? (running ? "Waiting for camera" : "Camera unavailable") : running ? "Collecting images" : "Preview only";
    $("camera-description").textContent = camera.width && camera.height ? `NexiGo camera · ${camera.width} × ${camera.height} · ${camera.height > camera.width ? "Portrait" : "Landscape"}` : connected ? "NexiGo camera connected" : "Waiting for a camera connection";
    setPreviewAspect(camera.width, camera.height);
    $("preview-mode").textContent = running ? "Collection on" : "Preview only · not saving";
    if (!connected) {
      $("preview-message").textContent = camera.error || "The camera is unavailable. Check its USB connection.";
      $("preview-placeholder").hidden = false;
    } else if (state.previewLoaded) $("preview-placeholder").hidden = true;
    $("image-count").textContent = Number(capture.total_images || 0).toLocaleString();
    $("last-saved").textContent = capture.last_saved_at ? date(capture.last_saved_at, true) : "No images yet";
    $("last-saved").title = date(capture.last_saved_at);
    $("current-mode").textContent = capture.mode === "motion" ? "Motion + periodic" : capture.mode === "interval" ? "Every interval" : "—";
    $("capture-explanation").textContent = running ? (capture.mode === "motion" ? "Saving when the scene changes and at the periodic interval. Use Stop to pause collection; the preview stays available." : "Saving at the selected interval. Use Stop to pause collection; the preview stays available.") : "Opening this page does not start collection. A preview is not saved unless you start collection or save a snapshot.";
    const errors = [camera.error, capture.error, data.error].filter(x => typeof x === "string" && x);
    $("service-error").hidden = errors.length === 0;
    $("service-error").textContent = [...new Set(errors)].join(" ");
    const speaker = data.speaker || {};
    $("speaker-status").textContent = speaker.message || "Speaker output is not configured.";
    $("speaker-status").classList.toggle("speaker-error", Boolean(speaker.error));
    $("speaker-status").title = speaker.device ? `Configured output: ${speaker.device}` : "";
    const announcements = data.announcements || {};
    if (!state.voiceBusy) $("spoken-status-enabled").checked = Boolean(announcements.enabled);
    const voiceMessage = announcements.error || (!announcements.available ? "Spoken status is unavailable. Check audio output and the local speech tool." :
      announcements.busy ? "Speaking a status update…" : !announcements.enabled ? "Spoken status is muted." : "Spoken status is on.");
    const lastSpoken = announcements.last_message ? ` Last spoken: “${announcements.last_message}”${announcements.last_spoken_at ? ` · ${date(announcements.last_spoken_at, true)}` : ""}` : "";
    $("spoken-status").textContent = voiceMessage + lastSpoken;
    $("spoken-status").classList.toggle("speaker-error", Boolean(announcements.error));
    const used = Number(storage.used_bytes)||0, max = Number(storage.max_bytes)||0;
    const percent = max ? Math.min(100,Math.max(0,100*used/max)) : 0;
    $("storage-amount").textContent = max ? `${bytes(used)} / ${bytes(max)}` : bytes(used);
    $("storage-fill").style.width = `${percent}%`;
    $("storage-meter").setAttribute("aria-valuenow", String(Math.round(percent)));
    $("storage-meter").classList.toggle("warning", percent >= 85);
    $("storage-free").textContent = storage.free_bytes !== undefined ? `${bytes(storage.free_bytes)} available on the Pi` : "Storage information unavailable";
    if (!state.settingsLoaded || !state.dirty) applyFormSettings(data.settings || capture);
    updateControls();
  }
  function refreshStatus(requireFresh=false) {
    clearTimeout(state.statusTimer);
    if (state.statusPromise) {
      // Controls and reconnect events share one follow-up request instead of
      // accepting a pre-control result or starting competing network requests.
      if (requireFresh) state.statusRefreshQueued = true;
      return state.statusPromise;
    }
    state.statusPromise = (async () => {
      do {
        state.statusRefreshQueued = false;
        const generation = state.statusGeneration;
        try {
          const data = await jsonRequest("/api/status");
          if (generation === state.statusGeneration) renderStatus(data);
        } catch (error) {
          if (generation !== state.statusGeneration) continue;
          state.ready = false;
          $("connection-error").textContent = error.message;
          $("connection-error").hidden = false;
          $("run-state").classList.remove("collecting");
          $("run-state").classList.add("unavailable");
          $("run-state-text").textContent = "Pi disconnected";
          $("connection-status").classList.remove("connected");
          $("connection-status").lastChild.textContent = "Reconnecting to Pi…";
          updateControls();
        }
      } while (state.statusRefreshQueued);
    })().finally(() => {
      state.statusPromise = null;
      // A control can finish between the final response and this cleanup.
      if (state.statusRefreshQueued) return refreshStatus();
      // Poll after completion, so a slow/offline Pi cannot accumulate requests.
      if (!document.hidden) state.statusTimer = setTimeout(() => refreshStatus(),3000);
    });
    return state.statusPromise;
  }
  async function action(path, payload, success, settingsChanged=false) {
    if (state.busy) return;
    state.busy = true; updateControls();
    try {
      await post(path,payload);
      if (settingsChanged) state.dirty = false;
      toast(success);
      await refreshStatus(true);
      if (path !== "/api/settings") await loadGallery(true);
    } catch (error) { toast(error.message,true); }
    finally { state.busy = false; updateControls(); }
  }

  async function refreshPreview() {
    if (state.previewBusy || document.hidden) return;
    state.previewBusy = true;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(),4500);
    try {
      const response = await fetch(`/preview.jpg?t=${Date.now()}`,{cache:"no-store",signal:controller.signal});
      if (!response.ok || !(response.headers.get("Content-Type")||"").startsWith("image/")) throw new Error("Preview is not ready");
      const blob = await response.blob();
      const next = URL.createObjectURL(blob);
      const decoded = new Image(); decoded.src = next;
      try { await decoded.decode(); } catch { URL.revokeObjectURL(next); throw new Error("Preview image could not be read"); }
      setPreviewAspect(decoded.naturalWidth, decoded.naturalHeight);
      const old = state.previewUrl;
      $("preview-image").src = next; $("preview-image").hidden = false;
      state.previewUrl = next; state.previewLoaded = true;
      if (old) URL.revokeObjectURL(old);
      $("preview-time").textContent = `Updated ${timeOnly.format(new Date())}`;
      if (state.status?.camera?.connected !== false) $("preview-placeholder").hidden = true;
    } catch {
      if (!state.previewLoaded) {
        $("preview-placeholder").hidden = false;
        $("preview-message").textContent = state.status?.camera?.error || "Waiting for the camera preview…";
      }
    } finally { clearTimeout(timeout); state.previewBusy = false; }
  }

  async function testSpeaker() {
    if (state.speakerBusy) return;
    state.speakerBusy = true; updateControls();
    try {
      await post("/api/speaker/test", {});
      toast("Test playback completed. Did you hear the chime?");
    } catch (error) { toast(error.message, true); }
    finally {
      state.speakerBusy = false;
      await refreshStatus(true);
      updateControls();
    }
  }

  async function setSpokenStatus() {
    if (state.voiceBusy) return;
    const enabled = $("spoken-status-enabled").checked;
    state.voiceBusy = true; updateControls();
    try {
      await post("/api/audio/settings", {enabled});
      toast(enabled ? "Spoken status enabled." : "Spoken status muted.");
    } catch (error) { toast(error.message, true); }
    finally {
      state.voiceBusy = false;
      $("spoken-status-enabled").checked = Boolean(state.status?.announcements?.enabled);
      await refreshStatus(true);
      updateControls();
    }
  }

  function reason(value) {
    const names = {motion:"Motion",interval:"Periodic",periodic:"Periodic",background:"Background",manual:"Snapshot",snapshot:"Snapshot",startup:"Session start"};
    return names[value] || value || "Capture";
  }
  function renderGallery() {
    const grid = $("gallery-grid");
    grid.replaceChildren();
    for (const [index, frame] of state.gallery.entries()) {
      const card = document.createElement("button"); card.type = "button"; card.className = "capture-card";
      card.setAttribute("aria-label",`${reason(frame.reason)} image, ${date(frame.captured_at)}`);
      const thumb = document.createElement("div"); thumb.className = "thumbnail-wrap";
      if (Number(frame.width) > 0 && Number(frame.height) > 0) thumb.style.aspectRatio = `${Number(frame.width)} / ${Number(frame.height)}`;
      const image = document.createElement("img"); image.loading = "lazy"; image.decoding = "async"; image.alt = "";
      const url = safeUrl(frame.thumbnail_url || frame.url);
      if (url) image.src = url;
      image.addEventListener("error",() => { image.hidden = true; const text = document.createElement("span"); text.className="thumbnail-unavailable"; text.textContent="Preview unavailable"; thumb.prepend(text); },{once:true});
      const badge = document.createElement("span"); badge.className = "image-reason"; badge.textContent = reason(frame.reason);
      thumb.append(image,badge);
      const info = document.createElement("div"); info.className = "capture-card-info";
      const when = document.createElement("span"); when.className = "capture-time"; when.textContent = date(frame.captured_at);
      const size = document.createElement("span"); size.className = "capture-size"; size.textContent = bytes(frame.bytes);
      info.append(when,size); card.append(thumb,info);
      card.addEventListener("click",() => openImage(index)); grid.append(card);
    }
    $("gallery-empty").hidden = state.gallery.length > 0;
    if (!state.gallery.length) {
      $("empty-title").textContent = "No captured images yet";
      $("empty-description").textContent = "Save a snapshot or start collection to build your dataset.";
    }
    $("gallery-count").textContent = state.galleryTotal.toLocaleString();
    $("gallery-range").textContent = state.galleryTotal ? `${state.offset+1}–${state.offset+state.gallery.length} of ${state.galleryTotal.toLocaleString()}` : "No images saved";
    updateControls();
  }
  async function loadGallery(force=false) {
    if (state.galleryLoading || (!force && (state.offset > 0 || $("image-dialog").open))) return;
    state.galleryLoading = true; updateControls();
    const request = ++state.galleryRequest;
    try {
      const data = await jsonRequest(`/api/frames?limit=${PAGE_SIZE}&offset=${state.offset}`);
      if (request !== state.galleryRequest) return;
      const items = Array.isArray(data.items) ? data.items : [];
      state.galleryTotal = Number(data.total)||0;
      const signature = JSON.stringify([state.offset,state.galleryTotal,items.map(x=>x.id||x.filename)]);
      if (signature !== state.gallerySignature) {
        state.gallery = items; state.gallerySignature = signature; renderGallery();
      }
    } catch (error) {
      if (!state.gallery.length) {
        $("gallery-empty").hidden = false;
        $("empty-title").textContent = "Images unavailable";
        $("empty-description").textContent = error.message;
      } else if (force) toast(error.message,true);
    } finally { state.galleryLoading = false; updateControls(); }
  }
  function openImage(index) {
    const item = state.gallery[index]; if (!item) return;
    state.selected = index;
    $("image-dialog-title").textContent = item.filename || "Captured image";
    const details = [date(item.captured_at),reason(item.reason),item.width && item.height ? `${item.width} × ${item.height}` : "",bytes(item.bytes)];
    if (item.motion_score !== undefined && item.motion_score !== null) details.push(`Motion ${(Number(item.motion_score)*100).toFixed(1)}%`);
    $("image-dialog-details").textContent = details.filter(Boolean).join(" · ");
    const url = safeUrl(item.url);
    $("dialog-image").src = url;
    $("image-dialog").classList.toggle("portrait-dialog", Number(item.height) > Number(item.width));
    $("dialog-download").href = url;
    $("dialog-download").download = item.filename || "capture.jpg";
    $("dialog-previous").disabled = index === 0;
    $("dialog-next").disabled = index === state.gallery.length-1;
    if (!$("image-dialog").open) $("image-dialog").showModal();
  }
  function changePage(offset) {
    if (state.galleryLoading) return;
    state.offset = Math.max(0,offset); loadGallery(true);
  }

  $("settings-form").addEventListener("input",() => { state.dirty = true; updateControls(); });
  $("mode").addEventListener("change",syncModeFields);
  $("settings-form").addEventListener("submit",event => { event.preventDefault(); const data = formSettings(); if (data) action("/api/settings",data,"Settings applied",true); });
  $("start-button").addEventListener("click",() => { const data = formSettings(); if (data) action("/api/start",data,"Collection started",true); });
  $("stop-button").addEventListener("click",() => action("/api/stop",{},"Collection stopped"));
  $("snapshot-button").addEventListener("click",() => action("/api/snapshot",{},"Snapshot saved"));
  $("test-speaker-button").addEventListener("click",testSpeaker);
  $("spoken-status-enabled").addEventListener("change",setSpokenStatus);
  $("previous-button").addEventListener("click",() => changePage(state.offset-PAGE_SIZE));
  $("next-button").addEventListener("click",() => changePage(state.offset+PAGE_SIZE));
  $("latest-button").addEventListener("click",() => changePage(0));
  $("dialog-close").addEventListener("click",() => $("image-dialog").close());
  $("dialog-previous").addEventListener("click",() => openImage(state.selected-1));
  $("dialog-next").addEventListener("click",() => openImage(state.selected+1));
  $("image-dialog").addEventListener("click",event => { if (event.target !== $("image-dialog")) return; const r = $("image-dialog").getBoundingClientRect(); if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) $("image-dialog").close(); });
  $("image-dialog").addEventListener("keydown",event => { if (event.key === "ArrowLeft") { event.preventDefault(); openImage(state.selected-1); } if (event.key === "ArrowRight") { event.preventDefault(); openImage(state.selected+1); } });
  document.addEventListener("visibilitychange",() => { if (!document.hidden) { refreshStatus(true); refreshPreview(); loadGallery(); } else clearTimeout(state.statusTimer); });
  window.addEventListener("online",() => { refreshStatus(true); refreshPreview(); loadGallery(); });
  window.addEventListener("pagehide",() => { if (state.previewUrl) URL.revokeObjectURL(state.previewUrl); });
  syncModeFields();
  refreshStatus(); loadGallery(true); refreshPreview();
  setInterval(refreshPreview,1000);
  setInterval(() => { if (!document.hidden) loadGallery(); },5000);
})();
