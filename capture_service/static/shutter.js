(() => {
  const revolution = 4096;
  const halfTurn = revolution / 2;
  const wrap = (steps) => ((steps % revolution) + revolution) % revolution;
  const delta = (steps) => wrap(steps + halfTurn) - halfTurn;
  const el = (id) => document.getElementById(id);
  const dial = el('dial');
  const feedback = el('servo-feedback');
  const error = el('servo-error');
  const align = el('align');
  const cancel = el('cancel-align');
  const mode = el('multi-turn');
  const stop = el('stop');
  const speed = el('servo-speed');
  let angleOffset = 0;
  try {
    const saved = Number(localStorage.getItem('garage-shutter-angle-offset'));
    if (Number.isFinite(saved)) angleOffset = delta(saved);
  } catch (problem) {
    // The dial also works in browsers with local storage disabled.
  }
  let token;
  let state;
  let drag;
  let alignment = null;
  let target = null;
  let busy = false;
  let poll;
  let version = 0;

  const clamp = (steps) => Math.max(state.minimum, Math.min(state.maximum, steps));
  const degrees = (steps) => Math.round(wrap(steps) * 360 / revolution) % 360;
  const signedDegrees = (steps) => Math.round(steps * 360 / revolution);
  function errorMessage(message = '') {
    error.textContent = message;
    error.hidden = !message;
  }

  async function request(payload, path = '/api/shutter') {
    const options = {cache: 'no-store', signal: AbortSignal.timeout(5000)};
    if (payload) {
      options.method = 'POST';
      options.headers = {'Content-Type': 'application/json', 'X-CSRF-Token': token};
      options.body = JSON.stringify(payload);
    }
    const response = await fetch(path, options);
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'The Pi rejected the request.');
    return result;
  }

  function render() {
    const ready = Boolean(state) && !busy;
    dial.setAttribute('aria-disabled', String(!ready));
    align.disabled = !ready || target !== null || Boolean(state?.moving && alignment === null);
    cancel.hidden = alignment === null;
    cancel.disabled = busy;
    stop.disabled = !token || busy;
    mode.disabled = !ready || alignment !== null;
    speed.disabled = !ready;
    if (!state) return;

    mode.checked = state.multi_turn;
    align.textContent = alignment === null ? 'Align dial' : 'Save alignment';
    el('shutter-instructions').textContent = alignment === null
      ? 'Drag around the dial and release to move.'
      : 'Drag the marker to match the horn, then save. The motor stays still.';
    const position = alignment === null ? (drag?.steps ?? target ?? state.position) : state.position;
    const display = alignment ?? position + angleOffset;
    const angle = degrees(display);
    el('dial-angle').textContent = angle + '°';
    el('dial-turns').textContent = state.multi_turn
      ? (display / revolution).toFixed(2) + ' turns' : '';
    el('dial-pointer').style.setProperty('--dial-angle', wrap(display) * 360 / revolution + 'deg');
    dial.setAttribute('aria-valuemin', state.minimum);
    dial.setAttribute('aria-valuemax', state.maximum);
    dial.setAttribute('aria-valuenow', Math.round(clamp(position)));
    dial.setAttribute('aria-valuetext', state.multi_turn ? signedDegrees(display) + ' degrees' : angle + ' degrees');

    if (alignment !== null) {
      feedback.textContent = 'Alignment preview';
    } else if (drag || target !== null) {
      const destination = state.multi_turn ? signedDegrees(display) : angle;
      feedback.textContent = 'Target ' + destination + '°';
    } else {
      feedback.textContent = 'Current position ' + angle + '°' + (state.moving ? ' · moving' : '');
    }
  }

  function followMove(id, attempts) {
    poll = setTimeout(async () => {
      try {
        const result = await request({action: 'read'});
        if (id !== version) return;
        state = result;
        if (state.moving && attempts > 0 && state.torque) {
          followMove(id, attempts - 1);
        } else {
          target = null;
        }
        errorMessage(state.release_error);
      } catch (problem) {
        if (id !== version) return;
        target = null;
        errorMessage(problem.message);
      }
      render();
    }, 600);
  }

  async function send(payload) {
    if (!token || busy) return;
    if (payload.action === 'move') payload.speed_rpm = speed.valueAsNumber;
    const id = ++version;
    clearTimeout(poll);
    busy = true;
    target = payload.action === 'move' ? payload.position : null;
    errorMessage();
    render();
    try {
      state = await request(payload);
      errorMessage(state.release_error);
      if (target !== null && state.release_after_seconds !== null) {
        followMove(id, Math.ceil(state.release_after_seconds / 0.6));
      } else {
        target = null;
      }
    } catch (problem) {
      target = null;
      errorMessage(problem.message);
    } finally {
      busy = false;
      render();
    }
  }

  function heading(event) {
    const rect = dial.getBoundingClientRect();
    const x = event.clientX - rect.left - rect.width / 2;
    const y = event.clientY - rect.top - rect.height / 2;
    return Math.hypot(x, y) < rect.width * 0.12
      ? null : Math.atan2(x, -y) * revolution / (2 * Math.PI);
  }

  dial.addEventListener('pointerdown', (event) => {
    if (!state || busy || drag || event.button !== 0) return;
    const start = heading(event);
    if (start === null) return;
    dial.setPointerCapture(event.pointerId);
    dial.focus({preventScroll: true});
    drag = {id: event.pointerId, last: start, steps: alignment ?? clamp(target ?? state.position)};
    render();
  });
  function updateDrag(event) {
    if (drag?.id !== event.pointerId) return;
    const next = heading(event);
    if (next === null) return;
    drag.steps += delta(next - drag.last);
    drag.last = next;
    if (alignment === null) drag.steps = clamp(drag.steps);
    else alignment = drag.steps;
    render();
  }
  dial.addEventListener('pointermove', updateDrag);
  dial.addEventListener('pointerup', (event) => {
    if (drag?.id !== event.pointerId) return;
    updateDrag(event);
    const steps = Math.round(drag.steps);
    drag = null;
    if (alignment === null && steps !== (target ?? state.position)) send({action: 'move', position: steps});
    else render();
  });
  function cancelDrag(event) {
    if (drag?.id === event.pointerId) {
      drag = null;
      render();
    }
  }
  dial.addEventListener('pointercancel', cancelDrag);
  dial.addEventListener('lostpointercapture', cancelDrag);
  dial.addEventListener('keydown', (event) => {
    if (!state || busy || drag) return;
    const direction = {ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1}[event.key];
    if (!direction) return;
    event.preventDefault();
    const change = direction * Math.round(revolution * (event.shiftKey ? 1 : 5) / 360);
    if (alignment !== null) {
      alignment += change;
      render();
    } else {
      const position = clamp((target ?? state.position) + change);
      if (position !== (target ?? state.position)) send({action: 'move', position});
    }
  });

  align.addEventListener('click', () => {
    if (alignment === null) {
      alignment = state.position + angleOffset;
      dial.focus();
    } else {
      angleOffset = delta(alignment - state.position);
      alignment = null;
      try {
        localStorage.setItem('garage-shutter-angle-offset', String(angleOffset));
      } catch (problem) {
        errorMessage('Alignment is saved for this page. The browser is blocking local storage.');
      }
    }
    render();
  });
  cancel.addEventListener('click', () => {
    alignment = null;
    render();
  });
  mode.addEventListener('change', () => send({action: 'range', multi_turn: mode.checked}));
  stop.addEventListener('click', () => send({action: 'stop'}));

  function showSpeed() {
    const label = speed.value + ' RPM';
    el('servo-speed-value').textContent = label;
    speed.setAttribute('aria-valuetext', label);
  }
  speed.addEventListener('input', showSpeed);
  speed.addEventListener('change', () => {
    try {
      localStorage.setItem('garage-shutter-speed', speed.value);
    } catch {
      // The selected speed still applies while this page is open.
    }
  });

  const followPath = '/api/shutter/follow';
  const follow = el('follow-camera');
  const saveBlock = el('save-block');
  const saveClear = el('save-clear');
  let followRequest;
  const cameraLabel = {closed: 'door closed', open_blocked: 'door open and blocked', open_clear: 'door open and clear', unknown: 'status unknown'};
  const decisionLabel = {block: 'Request to lower shutter', clear: 'Request to raise shutter', hold: 'Hold position'};
  const alignmentLabel = {
    preview: 'Automatic moves are off.',
    starting: 'Waiting for a fresh stationary camera assessment and shutter feedback.',
    hold: 'Automatic moves are on hold.',
    pending: 'Waiting for the encoder to confirm the requested position.',
    moving: 'Encoder reports the shutter is moving.',
    fault: 'Following stopped. Shutter position unconfirmed.'
  };

  function showFollow(result) {
    follow.checked = result.armed;
    follow.disabled = !result.available || Object.keys(result.positions).length !== 2;
    saveBlock.disabled = saveClear.disabled = !result.available;
    const blocked = result.positions.block;
    const clear = result.positions.clear;
    const position = (raw) => raw === undefined ? 'unsaved' : degrees(raw + angleOffset) + '°';
    el('shutter-follow-positions').textContent = 'Block eye ' + position(blocked) + ' · Clear eye ' + position(clear);
    el('shutter-follow-status').textContent = (result.armed ? 'Following camera at ' + result.speed_rpm + ' RPM' : 'Preview') + ' · ' +
      (cameraLabel[result.detection] ?? 'camera unavailable') + ' · ' + (decisionLabel[result.decision] ?? 'Awaiting request');
    const confirmed = result.alignment === 'aligned' && (result.decision === 'clear' || result.decision === 'block');
    el('shutter-follow-alignment').textContent = confirmed
      ? 'Encoder confirms the shutter is at its ' + (result.decision === 'clear' ? 'raised' : 'lowered') + ' position.'
      : (alignmentLabel[result.alignment] ?? 'Shutter position unconfirmed.');
    showFollowError(result.error);
  }

  function showFollowError(message) {
    el('shutter-follow-error').textContent = message || '';
    el('shutter-follow-error').hidden = !message;
  }

  async function refreshFollow(payload) {
    if (!token || (followRequest && !payload)) return;
    if (payload) follow.disabled = saveBlock.disabled = saveClear.disabled = true;
    // Keep a click that arrives while a background status read is in flight.
    const current = (followRequest ?? Promise.resolve()).then(() => updateFollow(payload));
    followRequest = current;
    try {
      await current;
    } finally {
      if (followRequest === current) followRequest = null;
    }
  }

  async function updateFollow(payload) {
    try {
      const result = await request(payload, followPath);
      showFollow(result);
      if (result.armed && Number.isInteger(result.encoder_position) && typeof result.encoder_moving === 'boolean'
          && !busy && !drag && alignment === null && target === null) {
        if (!state) state = await request({action: 'read'});
        else state = {...state, position: result.encoder_position, moving: result.encoder_moving};
        render();
      }
    } catch (problem) {
      el('shutter-follow-status').textContent = 'Camera and shutter status unavailable.';
      el('shutter-follow-alignment').textContent = 'Shutter position unconfirmed.';
      showFollowError(problem.message);
    }
  }
  saveBlock.addEventListener('click', () => refreshFollow({save: 'block'}));
  saveClear.addEventListener('click', () => refreshFollow({save: 'clear'}));
  follow.addEventListener('change', () => refreshFollow({armed: follow.checked}));

  async function load() {
    try {
      const settings = await request();
      if (!settings.configured) throw new Error('The Pi has no shutter adapter configured.');
      token = settings.csrf_token;
      const range = settings.speed_rpm;
      let initial = range.default;
      try {
        const stored = Number(localStorage.getItem('garage-shutter-speed'));
        if (Number.isInteger(stored) && stored >= range.minimum && stored <= range.maximum) initial = stored;
      } catch {
        // Use the default if browser storage is unavailable.
      }
      speed.min = range.minimum;
      speed.max = range.maximum;
      speed.value = initial;
      showSpeed();
      state = await request({action: 'read'});
      errorMessage(state.release_error);
    } catch (problem) {
      feedback.textContent = 'Servo connection unavailable';
      errorMessage(problem.message);
    }
    render();
    refreshFollow();
    setInterval(refreshFollow, 2500);
  }

  load();
})();
