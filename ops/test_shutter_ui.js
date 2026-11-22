'use strict';
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const {flush} = require('./ui_test_harness');

test('shutter request, encoder feedback and clicks stay independent of background polling', async () => {
  const root = path.join(__dirname, '../capture_service/static');
  const html = readFileSync(path.join(root, 'shutter.html'), 'utf8');
  const elements = new Map();
  for (const [, id] of html.matchAll(/\bid="([^"]+)"/g)) {
    elements.set(id, {setAttribute() {}, style: {setProperty() {}},
      addEventListener(name, handler) { this[name] = handler; }});
  }
  const element = id => elements.get(id);
  let follow = {available: true, armed: true, detection: 'open_clear', decision: 'clear',
    alignment: 'pending', positions: {clear: 2046, block: 1044}, speed_rpm: 45,
    encoder_position: 1044, encoder_moving: false};
  let poll, pause, serialReads = 0;
  const actions = [];
  const fetch = async (url, options) => {
    let result;
    if (url === '/api/shutter/follow') {
      if (options.body) {
        const {armed} = JSON.parse(options.body);
        actions.push(armed);
        follow = {...follow, armed, alignment: 'preview'};
      } else if (pause) await pause;
      result = follow;
    } else if (options.body) {
      assert.deepEqual(JSON.parse(options.body), {action: 'read'});
      serialReads++;
      result = {position: 1044, minimum: 0, maximum: 4095, moving: false};
    } else {
      result = {configured: true, csrf_token: 'local-test', speed_rpm: {default: 45, minimum: 1, maximum: 45}};
    }
    return {ok: true, json: async () => result};
  };
  vm.runInNewContext(readFileSync(path.join(root, 'shutter.js'), 'utf8'), {
    document: {getElementById: element}, fetch, AbortSignal, localStorage: {getItem: () => null},
    setInterval(fn) { poll = fn; }
  });
  await flush();
  const message = () => element('shutter-follow-alignment').textContent;
  assert.match(element('shutter-follow-status').textContent, /Request to raise/);
  assert.match(message(), /Waiting for the encoder/);
  follow = {...follow, alignment: 'moving', encoder_moving: true};
  await poll();
  assert.match(message(), /shutter is moving/);
  follow = {...follow, alignment: 'aligned', encoder_position: 2046, encoder_moving: false};
  await poll();
  assert.match(message(), /confirms.*raised/);
  assert.equal(serialReads, 1);

  let release;
  pause = new Promise(resolve => { release = resolve; });
  const reading = poll();
  element('follow-camera').checked = false;
  const disabling = element('follow-camera').change();
  release();
  await Promise.all([reading, disabling]);
  assert.deepEqual(actions, [false]);
  assert.match(message(), /off/);

  pause = Promise.reject(new Error('Connection lost'));
  await poll();
  assert.match(message(), /unconfirmed/);
  assert.equal(element('shutter-follow-error').textContent, 'Connection lost');
});
