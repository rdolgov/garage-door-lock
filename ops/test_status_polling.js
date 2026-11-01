"use strict";
const assert=require("node:assert/strict"),test=require("node:test");
const {app,fixture,flush}=require("./ui_test_harness");

test("slow polling stays singular and recovers preserving edits",async()=>{
  const page=app({health:false});await page.advance(7000);
  assert.equal(page.requests.length,1);assert.equal(page.maxActive,1);
  page.requests[0].resolve(fixture());await flush();
  assert.equal(page.element("start-button").disabled,false);
  page.element("motion-threshold").value="7";page.element("settings-form").fire("input");
  await page.advance(3000);page.requests[1].reject(new TypeError("Wi-Fi unavailable"));await flush();
  assert.equal(page.element("connection-error").hidden,false);assert.equal(page.element("start-button").disabled,true);
  await page.advance(3000);await page.show(fixture());
  assert.equal(page.element("connection-error").hidden,true);assert.equal(page.element("motion-threshold").value,"7");assert.equal(page.maxActive,1);
});

test("successful Start requires fresh status and an older poll cannot disconnect it",async()=>{
  const page=app();await page.show(fixture());await page.advance(3000);
  page.element("start-button").fire("click");await flush();
  assert.equal(page.posts[0].url,"/api/start");assert.equal(page.requests.length,2);
  page.requests[1].reject(new TypeError("Old connection failed"));await flush();
  assert.equal(page.element("connection-error").hidden,true);assert.equal(page.requests.length,3);
  await page.show(fixture(true));assert.equal(page.element("stop-button").disabled,false);assert.equal(page.maxActive,1);
});

test("visibility and online recovery cancel old GETs and coalesce a fresh attempt",async()=>{
  const page=app();page.fireWindow("online");page.fireWindow("online");
  page.setVisible(false);page.setVisible(true);page.setVisible(true);await page.advance(0);
  assert.equal(page.requests.length,2);assert.equal(page.requests[0].aborted,true);
  await page.show(fixture());assert.equal(page.element("connection-error").hidden,true);assert.equal(page.maxActive,1);
});

test("status timeout is eight seconds and automatic retry continues",async()=>{
  const page=app({health:false});await page.advance(8000);
  assert.equal(page.requests[0].aborted,true);assert.equal(page.element("start-button").disabled,true);
  await page.advance(3000);await page.show(fixture());assert.equal(page.element("start-button").disabled,false);
});

test("BFCache restore ignores cancelled results and their cleanup cannot erase new polling",async()=>{
  const page=app({ignoreAbort:true});const old=page.requests[0];
  page.fireWindow("pageshow",{persisted:true});await page.advance(0);
  assert.equal(old.aborted,true);page.requests[1].resolve(fixture(true));await flush();
  old.reject(new TypeError("Late obsolete failure"));await flush();
  assert.equal(page.element("run-state-text").textContent,"Collecting images");assert.equal(page.element("connection-error").hidden,true);
  await page.advance(3000);assert.equal(page.requests.length,3);
});

test("offline immediately invalidates assessment and online obtains a fresh result",async()=>{
  const page=app();await page.show(fixture());page.fireWindow("offline");
  assert.equal(page.element("start-button").disabled,true);assert.match(page.element("connection-error").textContent,/browser reports it is offline/);
  page.fireWindow("online");await page.advance(0);await page.show(fixture());assert.equal(page.element("connection-error").hidden,true);
});

test("display exception is reported separately from Pi connectivity",async()=>{
  const page=app();page.element("camera-description").failText=true;await page.show(fixture());
  assert.equal(page.element("run-state-text").textContent,"Dashboard display error");assert.match(page.element("connection-error").textContent,/Pi responded/);
  await page.advance(3000);await page.show(fixture());
  assert.ok(page.telemetry.flatMap(item=>item.payload.events).some(item=>item.event==="render_error"&&item.stage==="render"&&item.status===200));
});

test("fresh preview and lock-free health distinguish a status failure from a dead Pi",async()=>{
  const page=app();await page.show(fixture());await page.advance(3000);page.pendingStatus.reject(new TypeError("Status failed"));await flush();
  assert.equal(page.element("run-state-text").textContent,"Status unavailable");assert.match(page.element("connection-error").textContent,/Pi is reachable/);
  await page.advance(3000);await page.show(fixture());const events=page.telemetry.flatMap(item=>item.payload.events);
  assert.ok(events.some(item=>item.event==="request_failed"&&item.preview_age_ms<6000));
  assert.ok(events.some(item=>item.event==="health_result"&&item.message.includes("fixture-service")));
});

test("stalled status expires the old assessment before its request timeout",async()=>{
  const page=app();await page.show(fixture());await page.advance(7000);
  assert.equal(page.element("start-button").disabled,true);assert.equal(page.element("detection-state").textContent,"Assessment unavailable");
  assert.equal(page.requests[1].aborted,false);assert.equal(page.requests.length,2);
  await page.advance(7000);assert.equal(page.requests[1].aborted,true);assert.equal(page.requests.length,3);
  await page.show(fixture());assert.equal(page.element("start-button").disabled,false);
});

test("assessment expiry accepts a four-second status response without restarting its request",async()=>{
  const page=app();await page.show(fixture());await page.advance(7000);
  assert.equal(page.requests.length,2);assert.equal(page.requests[1].aborted,false);
  assert.equal(page.element("start-button").disabled,true);
  page.requests[1].resolve(fixture(true));await flush();
  assert.equal(page.element("stop-button").disabled,false);
  assert.equal(page.element("run-state-text").textContent,"Collecting images");
  assert.equal(page.element("connection-error").hidden,true);
  assert.equal(page.requests.length,2,"a slow valid status must not be cancelled by assessment expiry");
});

test("diagnostics are bounded small batches without CSRF tokens in event payloads",async()=>{
  const page=app();await page.show(fixture());
  for(let i=0;i<60;i++)page.fireWindow("error",{message:"test-token https://pi.test/api?secret=ignored",error:{name:"SyntheticError"}});
  const persisted=JSON.parse(page.storage.get("garage-camera-client-events-v1"));assert.equal(persisted.events.length,40);
  await page.advance(3000);await page.show(fixture());const upload=page.telemetry.at(-1);
  assert.ok(upload.payload.events.length<=6);assert.ok(Buffer.byteLength(JSON.stringify(upload.payload))<=7000);
  assert.equal(upload.headers["X-CSRF-Token"],"test-token");assert.ok(!JSON.stringify(upload.payload).includes("secret=ignored"));
  assert.ok(!JSON.stringify(upload.payload).includes("test-token"));assert.ok(!JSON.stringify(upload.payload).includes("csrf_token"));assert.equal(page.posts.length,0);
});

test("preview uses small route and pauses while dashboard status is recovering",async()=>{
  const page=app({health:false});await page.show(fixture());await page.advance(3000);
  assert.ok(page.fetches.some(item=>item.url.startsWith("/preview-small.jpg?t=")));assert.ok(!page.fetches.some(item=>item.url.startsWith("/preview.jpg")));
  page.pendingStatus.reject(new TypeError("Status failed"));await flush();
  const before=page.fetches.filter(item=>item.url.startsWith("/preview-small.jpg")).length;await page.advance(2000);
  assert.equal(page.fetches.filter(item=>item.url.startsWith("/preview-small.jpg")).length,before);
});

test("a stalled image decoder is cancelled and cannot block the next preview",async()=>{
  const page=app({decode:false});await page.show(fixture());
  assert.doesNotMatch(page.element("preview-time").textContent,/Updated/);
  await page.advance(3000);await page.show(fixture());
  await page.advance(1500); // The 4.5s preview deadline cancels decode, not just fetch.
  page.setDecode(true);await page.advance(1500);
  assert.match(page.element("preview-time").textContent,/Updated/);
  assert.ok(page.fetches.filter(item=>item.url.startsWith("/preview-small.jpg")).length>=2);
});

test("completed control with pending status stays successful while a 503 status recovers",async()=>{
  const page=app({controlResponse:{ok:true,status_pending:true}});
  await page.show(fixture());
  page.element("start-button").fire("click");await flush();
  assert.equal(page.posts.length,1);
  assert.equal(page.element("toast").textContent,"Collection started");
  assert.equal(page.element("toast").classes.has("error"),false);
  page.pendingStatus.resolve({error:"Dashboard status is delayed; the Pi is online.",status_pending:true},{status:503});
  await flush();
  assert.equal(page.element("toast").textContent,"Collection started");
  assert.equal(page.element("toast").classes.has("error"),false);
  assert.equal(page.element("start-button").disabled,true);
  await page.advance(3000);await page.show(fixture(true));
  assert.equal(page.element("stop-button").disabled,false);
  assert.equal(page.element("run-state-text").textContent,"Collecting images");
  assert.equal(page.posts.length,1,"status retry must not repeat the successful mutation");
});
