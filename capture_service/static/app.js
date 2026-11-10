"use strict";

(() => {
  const $ = id => document.getElementById(id);
  const PAGE_SIZE = 24;
  const CLIENT_BUILD="20261110-independent-preview";
  const pageId=`page_${Date.now().toString(36)}_${Math.random().toString(36).slice(2,12)}`;
  const state = {status:null, ready:false, busy:false, dirty:false, settingsLoaded:false,
    statusPromise:null, statusTimer:null, statusRefreshQueued:false, statusGeneration:0,
    statusAttempt:null, recoveryTimer:null, lastStatusAt:0, lastPreviewAt:0, healthAt:0,
    connectionMessage:"", connectionKind:"initial", issueGeneration:0, recovering:true,
    gallery:[], galleryTotal:0, offset:0, galleryLoading:false, gallerySignature:"", galleryRequest:0,
    selected:0, previewBusy:false, previewAttempt:null, previewLoaded:false, compatibleReads:false,
    transportFailureSince:0, nativeProbeAt:0, nativeProbeBusy:false, toastTimer:null, speakerBusy:false, voiceBusy:false, detectionAudioBusy:false};
  const activeRequests = new Map();
  const eventNames = new Set(["request_failed","request_recovered","render_error","pageshow","visibility","online","offline","runtime_error","health_result","auto_reload"]);
  const diagnosticPaths = new Set(["/api/status","/api/frames","/preview.jpg","/preview-small.jpg","/api/health","/api/health.gif"]);
  const diagnosticFields=["event","at","request","stage","status","duration_ms","name","message","visibility","online","status_age_ms","preview_age_ms","active_requests","page_id","client_build","transport","read_id"];
  const diagnosticKey = "garage-camera-client-events-v1";
  let requestSerial=0, diagnosticBusy=false, clientId="", diagnostics=[];
  try {
    const saved = JSON.parse(localStorage.getItem(diagnosticKey) || "null");
    if (saved && typeof saved.client_id === "string" && /^[A-Za-z0-9_-]{8,64}$/.test(saved.client_id)) clientId=saved.client_id;
    if (Array.isArray(saved?.events)) diagnostics=saved.events.filter(item =>
      item && eventNames.has(item.event) && typeof item.at === "string" && Number.isFinite(Date.parse(item.at)) &&
      Object.keys(item).every(key=>diagnosticFields.includes(key)) &&
      (!item.name || typeof item.name === "string" && item.name.length<=80) &&
      (!item.message || typeof item.message === "string" && item.message.length<=200)).slice(-40);
  } catch { /* Browser storage may be disabled; an in-memory queue still works. */ }
  if (!clientId) clientId=`web_${Date.now().toString(36)}_${Math.random().toString(36).slice(2,14)}`;
  const dateTime = new Intl.DateTimeFormat(undefined, {month:"short", day:"numeric", hour:"numeric", minute:"2-digit", second:"2-digit"});
  const timeOnly = new Intl.DateTimeFormat(undefined, {hour:"numeric", minute:"2-digit", second:"2-digit"});
  const pacificBuildTime = new Intl.DateTimeFormat("en-US", {
    timeZone:"America/Los_Angeles", timeZoneName:"short", hourCycle:"h23",
    year:"numeric", month:"2-digit", day:"2-digit", hour:"2-digit", minute:"2-digit", second:"2-digit"
  });

  function modelBuildName(value) {
    if (typeof value!=="string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(value)) return null;
    const parsed = new Date(value.replace(/(\.\d{3})\d+(?=Z|[+-])/, "$1"));
    if (Number.isNaN(parsed.getTime())) return null;
    const parts = Object.fromEntries(pacificBuildTime.formatToParts(parsed).map(({type,value}) => [type,value]));
    return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}:${parts.second} ${parts.timeZoneName}`;
  }

  function age(since) { return since ? Math.min(31536000000,Math.max(0,Date.now()-since)) : null; }
  function persistDiagnostics() {
    try { localStorage.setItem(diagnosticKey,JSON.stringify({client_id:clientId,events:diagnostics.slice(-40)})); } catch { /* Optional. */ }
  }
  function diagnosticMessage(value) {
    let message=String(value || "").replace(/(https?:\/\/[^\s?#]+)[?#][^\s]*/g,"$1");
    message=message.replace(/(?:x-csrf-token|authorization|cookie)\s*[:=].*/gi,"[redacted header]");
    if (state.status?.csrf_token) message=message.split(state.status.csrf_token).join("[redacted]");
    return message.replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]/g," ").slice(0,200);
  }
  function recordEvent(event, details={}) {
    const item={event,at:new Date().toISOString(),visibility:document.hidden ? "hidden" : "visible",
      page_id:pageId,client_build:CLIENT_BUILD,
      online:typeof navigator === "undefined" ? true : navigator.onLine !== false,
      status_age_ms:age(state.lastStatusAt),preview_age_ms:age(state.lastPreviewAt),
      active_requests:Math.min(100,activeRequests.size)};
    if (diagnosticPaths.has(details.request)) item.request=details.request;
    if (["fetch","xhr","image"].includes(details.transport)) item.transport=details.transport;
    if (typeof details.read_id === "string" && /^[A-Za-z0-9_-]{8,96}$/.test(details.read_id)) item.read_id=details.read_id;
    if (["fetch","body","parse","render","lifecycle","health"].includes(details.stage)) item.stage=details.stage;
    if (Number.isInteger(details.status) && details.status >= 100 && details.status <= 599 || details.status === null) item.status=details.status;
    if (Number.isFinite(details.duration_ms)) item.duration_ms=Math.min(86400000,Math.max(0,Math.round(details.duration_ms)));
    if (details.name) item.name=String(details.name).replace(/[\u0000-\u001f\u007f]/g," ").slice(0,80);
    if (details.message) item.message=diagnosticMessage(details.message);
    diagnostics.push(item); diagnostics=diagnostics.slice(-40);persistDiagnostics();
  }
  async function flushDiagnostics() {
    if (diagnosticBusy || !state.ready || !state.status?.csrf_token || !diagnostics.length || document.hidden) return;
    diagnosticBusy=true;
    const batch=[], originals=[];
    for (const item of diagnostics.slice(0,6)) {
      // Rebuild persisted entries using the same field allowlist before upload.
      const clean={};
      for (const key of diagnosticFields) {
        if (item[key] !== undefined) clean[key]=item[key];
      }
      const encoded=JSON.stringify({client_id:clientId,events:[...batch,clean]});
      const size=typeof TextEncoder === "undefined" ? encoded.length*3 : new TextEncoder().encode(encoded).length;
      if (size > 7000) break;
      batch.push(clean);originals.push(item);
    }
    try {
      if (!batch.length) return;
      // This is telemetry, not a control mutation: do not use post(), whose
      // status generation protects user controls from older status responses.
      await jsonRequest("/api/client-events",{method:"POST",headers:{"Content-Type":"application/json","X-CSRF-Token":state.status.csrf_token},
        body:JSON.stringify({client_id:clientId,events:batch})},{timeoutMs:5000});
      const delivered=new Set(originals);
      diagnostics=diagnostics.filter(item=>!delivered.has(item));persistDiagnostics();
    } catch { /* Keep the bounded queue; never recursively report telemetry failures. */ }
    finally { diagnosticBusy=false; }
  }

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
  function requestBudget(controller, timeoutMs) {
    let reject, timedOut=false;
    const cancelled=new Promise((_,no)=>{reject=no;});
    const cancel=()=>{const error=new Error(timedOut ? "Request deadline exceeded" : "Request cancelled");error.name="AbortError";reject(error);};
    controller.signal.addEventListener("abort",cancel,{once:true});
    const timer=setTimeout(()=>{timedOut=true;controller.abort();},timeoutMs);
    if (controller.signal.aborted) cancel();
    return {wait:operation=>Promise.race([operation,cancelled]),get timedOut(){return timedOut;},
      close(){clearTimeout(timer);controller.signal.removeEventListener("abort",cancel);}};
  }
  function compatibleRead(path, controller, timeoutMs) {
    return new Promise((resolve,reject)=>{
      const xhr=new XMLHttpRequest();
      const finish=(error,response)=>{
        controller.signal.removeEventListener("abort",cancel);
        xhr.onload=xhr.onerror=xhr.ontimeout=xhr.onabort=null;
        error ? reject(error) : resolve(response);
      };
      const cancel=()=>{xhr.abort();const error=new Error("Request cancelled");error.name="AbortError";finish(error);};
      xhr.open("GET",path,true);xhr.timeout=timeoutMs;
      xhr.onload=()=>{const text=xhr.responseText;finish(null,{status:xhr.status,ok:xhr.status>=200&&xhr.status<300,text:async()=>text});};
      xhr.onerror=()=>finish(new TypeError("Dashboard connection failed"));
      xhr.ontimeout=()=>{const error=new Error("Request deadline exceeded");error.name="AbortError";finish(error);};
      xhr.onabort=()=>{const error=new Error("Request cancelled");error.name="AbortError";finish(error);};
      controller.signal.addEventListener("abort",cancel,{once:true});
      if (controller.signal.aborted) cancel();else xhr.send();
    });
  }
  async function jsonRequest(path, options={}, {timeoutMs=15000,controller=new AbortController()}={}) {
    const serial=++requestSerial, startedAt=Date.now(), requestPath=path.split("?")[0];
    const budget=requestBudget(controller,timeoutMs), read=!options.method || options.method === "GET";
    const compatibility=read && state.compatibleReads && typeof XMLHttpRequest !== "undefined";
    const readId=pageId+"_"+serial.toString(36);
    const target=read ? `${path}${path.includes("?") ? "&" : "?"}read_id=${encodeURIComponent(readId)}` : path;
    let stage="fetch", status=null;
    activeRequests.set(serial,{controller,startedAt,get:!options.method || options.method === "GET"});
    try {
      const response = await budget.wait(compatibility ? compatibleRead(target,controller,timeoutMs) : fetch(target, {...options, cache:"no-store", signal:controller.signal}));
      status=response.status;stage="body";
      const text = await budget.wait(response.text());
      stage="parse";
      let data;
      try { data = text ? JSON.parse(text) : {}; }
      catch { throw new Error("The Pi returned an unexpected response. Try refreshing the page."); }
      if (data === null || typeof data !== "object" || Array.isArray(data)) throw new Error("The Pi returned an unexpected response. Try refreshing the page.");
      if (!response.ok || data.ok === false) {
        const message = typeof data.error === "string" ? data.error : data.message;
        throw new Error(message || `Request failed (${response.status}).`);
      }
      return data;
    } catch (error) {
      // Only read operations change transport. A mutation is never retried.
      if (read && !compatibility && (budget.timedOut || error instanceof TypeError && !controller.signal.aborted)) state.compatibleReads=true;
      const message=error.name === "AbortError" ? (read ? "The dashboard request timed out. Retrying…" : "The request timed out. Refresh status before trying again; it may have completed.") :
        error instanceof TypeError ? "This browser cannot reach the dashboard. Retrying…" : error.message;
      const failure=new Error(message);
      failure.requestDetails={request:requestPath,stage,status,duration_ms:Date.now()-startedAt,
        transport:compatibility ? "xhr" : "fetch",...(read ? {read_id:readId} : {}),
        name:error.name || "Error",message:stage === "fetch" || stage === "body" ? error.message : message};
      throw failure;
    } finally { budget.close();activeRequests.delete(serial); }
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
    const detector = state.status?.detection, detecting = detector?.operation_mode === "detect";
    $("collect-mode-button").disabled = !state.ready || state.busy || !detector || !detecting;
    $("detect-mode-button").disabled = !state.ready || state.busy || !detector || detecting;
    $("detection-audio-enabled").disabled = !state.ready || state.detectionAudioBusy || !detector;
    $("start-button").disabled = !state.ready || state.busy || running || detecting;
    $("stop-button").disabled = !state.ready || state.busy || !running || detecting;
    $("start-button").title = detecting ? "Switch to Collection to start saving examples." : "";
    $("stop-button").title = detecting ? "Switch to Collection to use collection controls." : "";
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
  function renderDetection(data) {
    const detector = data.detection, detecting = detector?.operation_mode === "detect";
    const clearanceDisabled = detector?.clearance_enabled === false || detector?.model?.clearance_enabled === false;
    const failedVerification = clearanceDisabled && detector?.model?.available === true;
    const disabledReason = [detector?.clearance_disabled_reason, detector?.model?.clearance_disabled_reason,
      detector?.model?.error, detector?.error].find(reason => typeof reason === "string" && reason.trim()) || "";
    $("clearance-disabled-warning").hidden = !clearanceDisabled;
    $("clearance-disabled-title").textContent = failedVerification ? "Obstacle detection failed verification." : "Obstacle detection unavailable.";
    $("clearance-disabled-summary").textContent = !failedVerification ? "Clearance cues disabled." : state.ready && data.capture?.running ?
      "Collecting more data. Clearance cues disabled." : "More training data is needed. Clearance cues disabled.";
    $("clearance-disabled-reason").hidden = !clearanceDisabled || !disabledReason;
    $("clearance-disabled-reason").textContent = disabledReason;
    $("collect-mode-button").setAttribute("aria-pressed", String(Boolean(detector) && !detecting));
    $("detect-mode-button").setAttribute("aria-pressed", String(detecting));
    $("detect-mode-button").textContent = clearanceDisabled ? "Door position only" : "Detection";
    $("detect-mode-button").title = clearanceDisabled ? "Obstacle assessment and clearance cues are disabled." : "";
    $("operation-help").textContent = !detector ? "Detection is not configured on this Pi yet." : clearanceDisabled && !failedVerification ?
      "Collection remains available. Obstacle detection requires a usable model." : clearanceDisabled ? detecting ?
      "Checking door position only. Obstacle clearance and its audio cues are disabled." :
      "Collect examples to improve obstacle detection. Door position can be checked separately." : detecting ?
      "Watching fresh camera frames. Switch to Collection to gather more examples; saved images are kept." :
      "Save examples for training. Switching to Detection pauses collection and starts the installed model.";
    const finite = value => typeof value === "number" && Number.isFinite(value);
    const stale = !state.ready || data.camera?.connected !== true ||
      !finite(detector?.frame_age_seconds) || detector.frame_age_seconds < 0 || detector.frame_age_seconds > 3;
    const doorModel = detector?.model?.door_model || {};
    const jointScene = detector?.model?.pipeline === "visibility_then_joint_scene";
    const assumedClosed = detecting && !stale && detector?.state === "closed" &&
      detector.pipeline_stage === "low_contrast_assumed_closed";
    const doorThreshold = doorModel.thresholds?.min_confidence ?? .9;
    const doorFresh = detecting && !stale && doorModel.available === true &&
      detector.door_view_match === true && finite(detector.door_confidence) &&
      finite(doorThreshold) && doorThreshold >= .5 && doorThreshold <= 1 && detector.door_confidence >= doorThreshold;
    $("door-position-state").textContent = !state.ready ? "Door position unavailable" : !detector ?
      "Door position not configured" : !detecting ? "Not currently checking door position" :
      assumedClosed ? "Assumed closed · low contrast" : jointScene ?
      (stale || detector.door_state === "unknown" ? "Door position uncertain" : detector.door_state === "closed" ? "Door closed" : "Door open") :
      doorModel.available !== true ? "Door-position model unavailable" : doorFresh && detector.door_state === "closed" ?
      "Door closed" : doorFresh && detector.door_state === "open" ? "Door open" : "Door position uncertain";
    $("door-position-description").textContent = !detecting && state.ready ?
      "Inactive in Collection mode. Door position does not confirm obstacle clearance." :
      jointScene ? "Contrast is checked before the three-state model runs." :
      "Door position is separate from obstacle clearance. No permission to close is implied.";
    const known = detector?.state === "closed" ||
      (detector?.state === "open_clear" && detector.can_close === true) ||
      (detector?.state === "open_blocked" && detector.can_close === false);
    const effective = !clearanceDisabled && detecting && !stale && known && detector.model?.available === true ? detector.state : "unknown";
    const conservative = effective === "open_blocked" && detector.decision_basis === "conservative_obstruction";
    const assessmentNote = typeof detector?.assessment_note === "string" ? detector.assessment_note : "";
    const assessmentError = typeof detector?.error === "string" ? detector.error : "";
    const states = {
      closed: assumedClosed ? ["—", "Assumed closed · low contrast", "The view is too low in contrast. The model was skipped."] :
        ["—", "Door closed", "Door closed is announced once. No closing assessment is needed."],
      open_clear:["✓", "Open · appears clear", "The model recognizes the clear view. A spoken update and happy chime play once."],
      open_blocked:["!", "Open · blocked", "The model sees a possible obstruction. A spoken update plays once; warning beeps repeat while blocked."],
      unknown:["?", "Unable to assess", "Door status is unknown. Do not close the door. Spoken warning once; no tones or repeats."],
    };
    const [symbol, title, description] = states[effective];
    $("detection-result").setAttribute("data-state", effective);
    $("detection-result").setAttribute("data-active", String((detecting || clearanceDisabled) && state.ready));
    $("detection-symbol").textContent = symbol;
    $("detection-label").textContent = clearanceDisabled ? "OBSTACLE ASSESSMENT" : detecting ? "LIVE DOOR ASSESSMENT" : "DOOR ASSESSMENT";
    $("detection-state").textContent = !state.ready ? state.connectionKind === "render" ? "Dashboard display error" : "Assessment unavailable" : !detector ? "Detection unavailable" : clearanceDisabled ? "Obstacle detection unavailable" : !detecting ? "Collection mode" : conservative ? "Possible obstruction" : title;
    $("detection-description").textContent = !state.ready ? `${state.connectionMessage || "Waiting for a fresh dashboard response."} The last assessment is no longer current.` : !detector ?
      "The collection controls and saved images remain available." : clearanceDisabled ?
      failedVerification ? "Obstacle detection failed verification. More training examples are needed. Clearance cues are disabled." :
      `${disabledReason || "No usable obstacle model is installed."} Clearance cues are disabled.` : !detecting ?
      "The model is idle. Select Detection when you want live assessments and sound cues." : conservative ?
      assessmentNote || "Possible obstruction; this view differs from training. Check the live view." : effective === "unknown" ?
      `${assessmentNote || assessmentError || "The model cannot confidently assess this view."} Clearance is not confirmed. No happy cue will play. Do not close the door.` : assessmentNote || description;
    const doorFirst = detector?.model?.pipeline === "door_position_then_clearance";
    const clearOnly = detector?.model?.clearance_model?.approach === "clear_only";
    $("clearance-stage").hidden = !doorFirst;
    $("clearance-stage").textContent = !state.ready ? "Clear-path check unavailable" : !detecting ?
      "Clear-path check inactive in Collection mode" : stale ? "Waiting for fresh door position" :
      doorFresh && detector.door_state === "closed" ? "Clear-path check skipped: door closed" :
      !doorFresh || detector.door_state !== "open" ? "Waiting for confirmed open door" :
      clearanceDisabled ? "Clear-path check disabled" : detector.clearance_evaluated !== true ?
      "Waiting for clear-path assessment" : effective === "open_clear" ?
      clearOnly ? "Matches learned clear scenes" : "Clear-path model: clear" :
      "Clearance not confirmed";
    $("detection-confidence").textContent = clearanceDisabled ? "Clearance cues disabled" : detecting && state.ready && (effective === "unknown" || conservative) ? "Clearance not confirmed" :
      doorFirst && detecting && !stale && effective === "closed" ? "Door-position model only" :
      clearOnly && detecting && !stale && effective === "open_clear" ? "Learned clear-scene match" : detecting && !stale && finite(detector?.confidence) ?
      `Model score ${Math.round(100*Math.max(0, Math.min(1, detector.confidence)))}%` : "Model score —";
    const age = finite(detector?.frame_age_seconds) ? `Frame ${Math.max(0,detector.frame_age_seconds).toFixed(1)}s old` : "Waiting for a frame";
    $("detection-timing").textContent = !state.ready ? "No current connection" : !detecting ? "Detection idle" :
      age + (finite(detector?.inference_ms) ? ` · ${Math.round(detector.inference_ms)} ms inference` : "");
    const model = detector?.model || {};
    $("detection-model").textContent = model.available ?
      `Model: ${modelBuildName(model.trained_at) || model.display_name || model.model_id || "installed prototype"}` :
      detector ? "No usable model installed. Detection will show unknown until a model is ready." : "Waiting for detection software.";
    $("detection-model").title = model.available ? "Model scores are not calibrated probabilities of safety." : "";
    const error = detector?.error || model.error;
    $("detection-error").hidden = !error;
    $("detection-error").textContent = typeof error === "string" ? error : "";
    if (!state.detectionAudioBusy) $("detection-audio-enabled").checked = Boolean(detector?.audio_enabled);
    const audio = detector?.audio || {};
    $("detection-audio-status").textContent = audio.error ? `Sound unavailable: ${audio.error}` : !detector?.audio_enabled ?
      "Detection sounds are muted." : !detecting ? "State speech and sounds start with Detection. Unknown is announced once without tones." :
      audio.speech_error ? `Voice unavailable: ${audio.speech_error}. Warning tones remain enabled.` :
      effective === "closed" ? (audio.busy ? "Announcing door closed…" : "Door closed · announced once, then quiet.") : effective === "unknown" ?
      (state.ready && detector?.state === "unknown" ? "Status unknown · spoken warning once, then quiet. Do not close." : "Assessment unavailable · do not close. Sound status unconfirmed.") :
      effective === "open_blocked" ? "Door open and blocked · spoken once, with repeating warning beeps." :
      audio.busy ? "Announcing clear and playing the happy chime…" : "Door open and clear · spoken once with a happy chime.";
    $("detection-audio-status").classList.toggle("speaker-error", Boolean(audio.error || audio.speech_error));
    return effective;
  }
  function setPreviewAspect(width, height) {
    const w = Number(width), h = Number(height);
    if (!(w > 0 && h > 0)) return;
    const ratio = w/h;
    $("preview-stage").style.setProperty("--preview-aspect", `${w} / ${h}`);
    $("preview-stage").style.setProperty("--preview-width-vh", `${68*ratio}dvh`);
    $("preview-stage").closest(".workspace-grid").classList.toggle("portrait-layout", h > w);
  }
  function previewIsFresh() {
    return state.previewLoaded && age(state.lastPreviewAt) < 6000;
  }
  function renderStatus(data) {
    state.status = data; state.ready = true;
    const camera = data.camera || {}, capture = data.capture || {}, storage = data.storage || {};
    $("connection-error").hidden = true;
    $("connection-status").classList.add("connected");
    $("connection-status").lastChild.textContent = "Pi connected";
    const running = Boolean(capture.running), connected = Boolean(camera.connected);
    const detecting = data.detection?.operation_mode === "detect";
    const assessment = renderDetection(data), needsAttention = detecting && assessment === "unknown";
    $("run-state").classList.toggle("collecting", (detecting ? !needsAttention : running) && connected);
    $("run-state").classList.toggle("needs-attention", needsAttention && connected);
    $("run-state").classList.toggle("unavailable", !connected);
    $("run-state-text").textContent = !connected ? (running || detecting ? "Waiting for camera" : "Camera unavailable") : needsAttention ? "Detection needs attention" : detecting ? "Detection running" : running ? "Collecting images" : "Preview only";
    $("camera-description").textContent = camera.width && camera.height ? `NexiGo camera · ${camera.width} × ${camera.height} · ${camera.height > camera.width ? "Portrait" : "Landscape"}` : connected ? "NexiGo camera connected" : "Waiting for a camera connection";
    setPreviewAspect(camera.width, camera.height);
    $("preview-mode").textContent = detecting ? "Detection on · not saving" : running ? "Collection on" : "Preview only · not saving";
    if (!connected) {
      $("preview-message").textContent = camera.error || "The camera is unavailable. Check its USB connection.";
      $("preview-placeholder").hidden = false;
    } else if (previewIsFresh()) $("preview-placeholder").hidden = true;
    $("image-count").textContent = Number(capture.total_images || 0).toLocaleString();
    $("last-saved").textContent = capture.last_saved_at ? date(capture.last_saved_at, true) : "No images yet";
    $("last-saved").title = date(capture.last_saved_at);
    $("current-mode").textContent = capture.mode === "motion" ? "Motion + periodic" : capture.mode === "interval" ? "Every interval" : "—";
    $("capture-explanation").textContent = detecting ? "Motion collection is paused during detection. Background snapshot timers can still save examples. Use Save snapshot at any time, or switch to Collection for motion sampling." : running ? (capture.mode === "motion" ? "Saving when the scene changes and at the periodic interval. Use Stop to pause collection; the preview stays available." : "Saving at the selected interval. Use Stop to pause collection; the preview stays available.") : "Opening this page does not start motion collection. Background snapshot timers can still save examples; Save snapshot keeps an image immediately.";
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
  function markUnavailable(message,kind="network") {
    state.ready=false;state.recovering=true;state.connectionKind=kind;
    state.connectionMessage=message;state.issueGeneration++;
    $("connection-error").textContent=message;$("connection-error").hidden=false;
    $("run-state").classList.remove("collecting");$("run-state").classList.remove("needs-attention");
    $("run-state").classList.add("unavailable");
    $("run-state-text").textContent=kind === "render" ? "Dashboard display error" : kind === "status" ? "Status unavailable" : "Refreshing dashboard";
    $("connection-status").classList.remove("connected");
    $("connection-status").lastChild.textContent=kind === "paused" ? "Updates paused" : kind === "status" ? "Pi reachable · status unavailable" : "Waiting for a fresh response…";
    if (kind === "paused" || kind === "offline" || !previewIsFresh()) {
      $("preview-placeholder").hidden=false;
      $("preview-message").textContent=kind === "paused" ? "Live updates are paused while this page is hidden." : "Waiting for a fresh camera preview.";
    }
    try { renderDetection(state.status || {}); } catch { $("detection-state").textContent="Assessment unavailable"; }
    updateControls();
  }
  async function checkHealth(issue) {
    if (document.hidden || Date.now()-state.healthAt < 5000) return;
    state.healthAt=Date.now();
    try {
      const health=await jsonRequest("/api/health",{},{timeoutMs:2500});
      recordEvent("health_result",{request:"/api/health",stage:"health",status:200,
        message:`Pi reachable; instance ${health.instance_id || "unknown"}; status requests ${health.status_requests_in_flight ?? "unknown"}; oldest ${health.oldest_status_request_ms ?? "unknown"} ms`});
      if (!state.ready && issue === state.issueGeneration && !document.hidden) {
        markUnavailable("The Pi is reachable, but dashboard status is unavailable. Retrying…","status");
      }
    } catch (error) {
      if (issue === state.issueGeneration && !document.hidden) recordEvent("health_result",{...error.requestDetails,stage:"health"});
    }
  }
  async function checkNativeConnection() {
    if (document.hidden || state.ready || !state.transportFailureSince || age(state.transportFailureSince) < 30000 || state.nativeProbeBusy || age(state.nativeProbeAt) !== null && age(state.nativeProbeAt) < 30000) return;
    state.nativeProbeAt=Date.now();state.nativeProbeBusy=true;
    const controller=new AbortController(),budget=requestBudget(controller,4500),image=new Image();
    const serial=++requestSerial,readId=pageId+"_"+serial.toString(36),startedAt=Date.now();
    activeRequests.set(serial,{controller,startedAt,get:true});
    try {
      await budget.wait(new Promise((resolve,reject)=>{
        image.onload=()=>image.naturalWidth>0 ? resolve() : reject(new Error("Invalid native health image"));
        image.onerror=()=>reject(new Error("Native health image unavailable"));
        image.src=`/api/health.gif?read_id=${encodeURIComponent(readId)}`;
      }));
      if (document.hidden || state.ready) return;
      recordEvent("health_result",{request:"/api/health.gif",stage:"health",transport:"image",read_id:readId,name:"NativeHealthAlive",duration_ms:Date.now()-startedAt,message:"Native HTTP succeeds while JSON transports are failing."});
      setTimeout(()=>{
        if (document.hidden || state.ready || state.busy || state.dirty || state.speakerBusy || state.voiceBusy || state.detectionAudioBusy) return;
        // Reserve at most one reload per five minutes. If session storage is
        // unavailable, leave the page and its settings intact instead of looping.
        try {
          const key="garage-dashboard-auto-reload",last=Number(sessionStorage.getItem(key)||0);
          if (Number.isFinite(last) && last>0 && Date.now()-last<300000) return;
          sessionStorage.setItem(key,String(Date.now()));
        } catch { return; }
        recordEvent("auto_reload",{stage:"lifecycle",message:"Restarting a stuck browser read session after native health succeeded."});
        location.reload();
      },1000);
    } catch {
      if ((!controller.signal.aborted || budget.timedOut) && !document.hidden && !state.ready) recordEvent("health_result",{request:"/api/health.gif",stage:"health",transport:"image",read_id:readId,name:"NativeHealthUnavailable",duration_ms:Date.now()-startedAt,message:"Both JSON and native image requests are unavailable."});
    } finally {
      image.onload=image.onerror=null;image.removeAttribute("src");budget.close();activeRequests.delete(serial);state.nativeProbeBusy=false;
    }
  }
  function refreshStatus(requireFresh=false) {
    clearTimeout(state.statusTimer);
    if (document.hidden) return Promise.resolve();
    if (state.statusAttempt) {
      if (requireFresh) state.statusRefreshQueued=true;
      return state.statusAttempt.promise;
    }
    state.statusRefreshQueued=false;
    const attempt={controller:new AbortController(),generation:state.statusGeneration};
    state.statusAttempt=attempt;
    attempt.promise=(async()=>{
      let data;
      try { data=await jsonRequest("/api/status",{},{timeoutMs:8000,controller:attempt.controller}); }
      catch (error) {
        if (state.statusAttempt !== attempt || document.hidden) return;
        if (attempt.generation !== state.statusGeneration) { state.statusRefreshQueued=true;return; }
        if (["fetch","body"].includes(error.requestDetails?.stage) && ["AbortError","TypeError"].includes(error.requestDetails?.name)) state.transportFailureSince ||= Date.now();
        else state.transportFailureSince=0;
        recordEvent("request_failed",error.requestDetails);
        markUnavailable(previewIsFresh() ? "Dashboard status is unavailable; the camera preview is still updating. Retrying…" : error.message);
        void checkHealth(state.issueGeneration);
        return;
      }
      if (state.statusAttempt !== attempt || document.hidden) return;
      if (attempt.generation !== state.statusGeneration) { state.statusRefreshQueued=true;return; }
      const refreshMedia=state.recovering || !state.lastStatusAt;
      const recovered=state.recovering && state.connectionKind !== "initial";
      state.transportFailureSince=0;
      try { renderStatus(data); }
      catch (error) {
        recordEvent("render_error",{request:"/api/status",stage:"render",name:error.name,message:error.message,status:200});
        markUnavailable("The Pi responded, but the dashboard could not display its status. Retrying…","render");
        return;
      }
      state.lastStatusAt=Date.now();state.transportFailureSince=0;state.recovering=false;state.connectionKind="live";state.connectionMessage="";
      if (recovered) recordEvent("request_recovered",{request:"/api/status",stage:"render",status:200,transport:state.compatibleReads ? "xhr" : "fetch"});
      void flushDiagnostics();
      if (refreshMedia) { void refreshPreview();void loadGallery(); }
    })().finally(()=>{
      // Cancelled/suspended attempts cannot clear or schedule over a newer one.
      if (state.statusAttempt !== attempt) return;
      state.statusAttempt=null;state.statusPromise=null;
      if (!document.hidden && state.statusRefreshQueued) return refreshStatus();
      if (!document.hidden) state.statusTimer=setTimeout(()=>refreshStatus(),3000);
    });
    state.statusPromise=attempt.promise;
    return attempt.promise;
  }
  function stopGetRequests() {
    clearTimeout(state.statusTimer);
    const attempt=state.statusAttempt;state.statusAttempt=null;state.statusPromise=null;state.statusRefreshQueued=false;
    if (attempt) attempt.controller.abort();
    for (const request of activeRequests.values()) if (request.get) request.controller.abort();
    state.previewAttempt=null;state.previewBusy=false;
    state.galleryRequest++;state.galleryLoading=false;
  }
  function recoverRequests() {
    if (document.hidden || state.recoveryTimer !== null) return;
    markUnavailable("Refreshing the dashboard after a browser connection change.","recovering");
    state.transportFailureSince=0;
    stopGetRequests();
    // Visibility, pageshow and online often arrive together; send one fresh GET.
    state.recoveryTimer=setTimeout(()=>{
      state.recoveryTimer=null;
      if (!document.hidden) { void refreshStatus(true);void refreshPreview(); }
    },0);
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
    if (state.previewBusy || document.hidden || navigator.onLine === false) return;
    state.previewBusy = true;
    const controller = new AbortController();
    const attempt={controller}, serial=++requestSerial, startedAt=Date.now();
    state.previewAttempt=attempt;
    activeRequests.set(serial,{controller,startedAt,get:true});
    const budget=requestBudget(controller,4500), loaded=new Image();
    let promoted=false;
    try {
      // Native image loading avoids fetch body streams, blob URLs and decode()
      // promises that have stalled in embedded browsers. Promote the same node
      // after load so Cache-Control:no-store cannot trigger a second transfer.
      loaded.id="preview-image";loaded.alt="Latest camera preview";loaded.decoding="async";
      await budget.wait(new Promise((resolve,reject)=>{
        let settled=false;
        const finish=error=>{
          if (settled) return;settled=true;
          loaded.onload=null;loaded.onerror=null;
          controller.signal.removeEventListener("abort",cancel);
          error ? reject(error) : resolve();
        };
        const cancel=()=>{const error=new Error(budget.timedOut ? "Camera preview exceeded its 4.5 second deadline" : "Camera preview cancelled after a browser connection change");error.name=budget.timedOut ? "PreviewTimeout" : "PreviewCancelled";finish(error);};
        loaded.onload=()=>{
          if (loaded.naturalWidth > 0 && loaded.naturalHeight > 0) finish();
          else {const error=new Error("Camera preview loaded without image dimensions");error.name="PreviewLoadError";finish(error);}
        };
        loaded.onerror=()=>{const error=new Error("Camera preview image could not be loaded");error.name="PreviewLoadError";finish(error);};
        controller.signal.addEventListener("abort",cancel,{once:true});
        if (controller.signal.aborted) cancel();
        else loaded.src=`/preview-small.jpg?t=${Date.now()}`;
      }));
      if (state.previewAttempt !== attempt || document.hidden) return;
      setPreviewAspect(loaded.naturalWidth, loaded.naturalHeight);
      $("preview-image").replaceWith(loaded);loaded.hidden=false;
      state.previewLoaded = true;
      promoted=true;
      state.lastPreviewAt=Date.now();
      $("preview-time").textContent = `Updated ${timeOnly.format(new Date())}`;
      $("preview-placeholder").hidden = true;
    } catch (error) {
      if (controller.signal.aborted) {
        error=new Error(budget.timedOut ? "Camera preview exceeded its 4.5 second deadline" : "Camera preview cancelled after a browser connection change");
        error.name=budget.timedOut ? "PreviewTimeout" : "PreviewCancelled";
      }
      if (error.name === "PreviewCancelled") {
        recordEvent("request_failed",{request:"/preview-small.jpg",stage:"render",status:null,duration_ms:Date.now()-startedAt,name:error.name,message:error.message});return;
      }
      if (state.previewAttempt !== attempt || document.hidden) return;
      if (!state.ready || state.status?.camera?.connected !== false) recordEvent("request_failed",{request:"/preview-small.jpg",stage:"render",status:null,duration_ms:Date.now()-startedAt,name:error.name,message:error.message});
      if (!state.previewLoaded) {
        $("preview-placeholder").hidden = false;
        $("preview-message").textContent = (state.ready && state.status?.camera?.error) || "Waiting for the camera preview…";
      }
    } finally {
      loaded.onload=loaded.onerror=null;
      if (!promoted) loaded.removeAttribute("src");
      budget.close();activeRequests.delete(serial);
      if (state.previewAttempt === attempt) { state.previewAttempt=null;state.previewBusy=false; }
    }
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

  async function setDetectionAudio() {
    if (state.detectionAudioBusy) return;
    const audio_enabled = $("detection-audio-enabled").checked;
    state.detectionAudioBusy = true; updateControls();
    try {
      await post("/api/detection/settings", {audio_enabled});
      toast(audio_enabled ? "Detection sounds enabled." : "Detection sounds muted.");
    } catch (error) { toast(error.message, true); }
    finally {
      state.detectionAudioBusy = false;
      $("detection-audio-enabled").checked = Boolean(state.status?.detection?.audio_enabled);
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
    if (!state.ready || document.hidden || state.galleryLoading || (!force && (state.offset > 0 || $("image-dialog").open))) return;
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
      if (request !== state.galleryRequest || document.hidden) return;
      recordEvent("request_failed",error.requestDetails);
      if (!state.gallery.length) {
        $("gallery-empty").hidden = false;
        $("empty-title").textContent = "Images unavailable";
        $("empty-description").textContent = error.message;
      } else if (force) toast(error.message,true);
    } finally { if (request === state.galleryRequest) { state.galleryLoading = false; updateControls(); } }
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
  $("reconnect-button").addEventListener("click",recoverRequests);
  $("mode").addEventListener("change",syncModeFields);
  $("settings-form").addEventListener("submit",event => { event.preventDefault(); const data = formSettings(); if (data) action("/api/settings",data,"Settings applied",true); });
  $("start-button").addEventListener("click",() => { const data = formSettings(); if (data) action("/api/start",data,"Collection started",true); });
  $("stop-button").addEventListener("click",() => action("/api/stop",{},"Collection stopped"));
  $("snapshot-button").addEventListener("click",() => action("/api/snapshot",{},"Snapshot saved"));
  $("test-speaker-button").addEventListener("click",testSpeaker);
  $("spoken-status-enabled").addEventListener("change",setSpokenStatus);
  $("detection-audio-enabled").addEventListener("change",setDetectionAudio);
  $("collect-mode-button").addEventListener("click",() => action("/api/operation",{mode:"collect"},"Collection mode selected"));
  $("detect-mode-button").addEventListener("click",() => action("/api/operation",{mode:"detect"},"Detection mode selected"));
  $("previous-button").addEventListener("click",() => changePage(state.offset-PAGE_SIZE));
  $("next-button").addEventListener("click",() => changePage(state.offset+PAGE_SIZE));
  $("latest-button").addEventListener("click",() => changePage(0));
  $("dialog-close").addEventListener("click",() => $("image-dialog").close());
  $("dialog-previous").addEventListener("click",() => openImage(state.selected-1));
  $("dialog-next").addEventListener("click",() => openImage(state.selected+1));
  $("image-dialog").addEventListener("click",event => { if (event.target !== $("image-dialog")) return; const r = $("image-dialog").getBoundingClientRect(); if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) $("image-dialog").close(); });
  $("image-dialog").addEventListener("keydown",event => { if (event.key === "ArrowLeft") { event.preventDefault(); openImage(state.selected-1); } if (event.key === "ArrowRight") { event.preventDefault(); openImage(state.selected+1); } });
  document.addEventListener("visibilitychange",() => {
    recordEvent("visibility",{stage:"lifecycle"});
    if (!document.hidden) recoverRequests();
    else {
      clearTimeout(state.recoveryTimer);state.recoveryTimer=null;
      markUnavailable("Live updates are paused while this page is hidden.","paused");stopGetRequests();
    }
  });
  window.addEventListener("online",() => { recordEvent("online",{stage:"lifecycle"});recoverRequests(); });
  window.addEventListener("offline",() => {
    recordEvent("offline",{stage:"lifecycle"});
    markUnavailable("This browser reports it is offline. Waiting for a fresh connection.","offline");
    stopGetRequests();
    if (!document.hidden) state.statusTimer=setTimeout(()=>refreshStatus(),3000);
  });
  window.addEventListener("pageshow",event => {
    recordEvent("pageshow",{stage:"lifecycle",message:event.persisted ? "Restored from browser page cache" : "Page shown"});recoverRequests();
  });
  window.addEventListener("pagehide",() => {
    clearTimeout(state.recoveryTimer);state.recoveryTimer=null;stopGetRequests();
    $("preview-image").removeAttribute("src");state.previewLoaded=false;
  });
  window.addEventListener("error",event => recordEvent("runtime_error",{stage:"render",name:event.error?.name || "Error",message:event.message || "Dashboard runtime error"}));
  window.addEventListener("unhandledrejection",event => recordEvent("runtime_error",{stage:"render",name:event.reason?.name || "UnhandledRejection",message:event.reason?.message || "Unhandled dashboard promise rejection"}));
  syncModeFields();
  refreshStatus();
  refreshPreview();
  setInterval(refreshPreview,2000);
  setInterval(() => { if (!document.hidden) loadGallery(); },5000);
  setInterval(()=>{
    void checkNativeConnection();
    if (!document.hidden && navigator.onLine !== false && state.previewLoaded && !previewIsFresh() &&
        (state.ready ? state.status?.camera?.connected !== false : true)) {
      $("preview-placeholder").hidden=false;
      $("preview-message").textContent="Camera preview is stale. Door status is updated separately; waiting for a fresh image.";
    }
    if (!document.hidden && state.ready && age(state.lastStatusAt) > 6000) {
      recordEvent("request_failed",{request:"/api/status",stage:"fetch",name:"StatusStale",message:"No fresh dashboard status for six seconds"});
      // Expire the assessment without starving a slow but valid status GET.
      // Only lifecycle recovery cancels an old request; this GET keeps its own
      // eight-second transport deadline and can still restore the dashboard.
      markUnavailable("Dashboard status is stale. Waiting for a fresh response.","stale");
      void checkHealth(state.issueGeneration);
      if (!state.statusAttempt) void refreshStatus(true);
    }
  },1000);
})();
