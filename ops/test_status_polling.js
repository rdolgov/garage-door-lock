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

test("preview loads and expires independently while dashboard status is unavailable",async()=>{
  const page=app({health:false});await flush();
  const first=page.element("preview-image").src;
  assert.ok(first.startsWith("/preview-small.jpg?t="));
  assert.ok(!page.fetches.some(item=>item.url.startsWith("/preview")));
  assert.equal(page.element("preview-placeholder").hidden,true);
  page.pendingStatus.reject(new TypeError("Status failed"));await flush();
  await page.advance(2000);
  assert.notEqual(page.element("preview-image").src,first);
  assert.equal(page.element("preview-placeholder").hidden,true);
  assert.equal(page.element("detection-state").textContent,"Assessment unavailable");
  assert.equal(page.element("start-button").disabled,true);
  page.setImageLoad("error");await page.advance(7000);
  assert.equal(page.element("preview-placeholder").hidden,false);
  assert.match(page.element("preview-message").textContent,/preview is stale/);
});

test("native image load updates the preview even when decode would never settle",async()=>{
  const page=app({decode:false,imageLoad:"sync"});await page.show(fixture());
  assert.match(page.element("preview-time").textContent,/Updated/);
  assert.equal(page.decodeCalls,0,"preview readiness must not await embedded-browser decode promises");
  assert.equal(page.element("start-button").disabled,false);
  assert.equal(page.element("connection-error").hidden,true);
  const first=page.element("preview-image").src;
  await page.advance(2000);
  assert.notEqual(page.element("preview-image").src,first);
  assert.equal(page.createdUrls.length,0,"native preview must not allocate blob URLs");
  assert.equal(page.element("preview-image"),page.images.at(-1),"promote the loaded node without a second image transfer");
});

function previewEvents(page){
  const queued=JSON.parse(page.storage.get("garage-camera-client-events-v1")).events;
  return [...queued,...page.telemetry.flatMap(item=>item.payload.events)].filter(item=>item.request==="/preview-small.jpg");
}

test("native image errors remain preview-only and retry cancels abandoned loads",async()=>{
  const page=app({imageLoad:"error"});await page.show(fixture());
  assert.doesNotMatch(page.element("preview-time").textContent,/Updated/);
  assert.equal(page.element("start-button").disabled,false);
  assert.equal(page.element("connection-error").hidden,true);
  assert.ok(previewEvents(page).some(event=>event.name==="PreviewLoadError"&&event.stage==="render"&&event.status===null));
  assert.equal(page.images[0].src,"");
  page.setImageLoad(true);await page.advance(2000);
  assert.match(page.element("preview-time").textContent,/Updated/);
  assert.equal(page.element("start-button").disabled,false);
  assert.ok(!page.revokedUrls.includes(page.element("preview-image").src));
});

test("a missing native image event times out distinctly and retries without disconnecting status",async()=>{
  const page=app({imageLoad:false,decode:false});await page.show(fixture());
  await page.advance(3000);await page.show(fixture());
  await page.advance(1500);
  assert.ok(previewEvents(page).some(event=>event.name==="PreviewTimeout"&&event.stage==="render"));
  assert.equal(page.element("start-button").disabled,false);
  assert.equal(page.element("connection-error").hidden,true);
  assert.deepEqual(page.revokedUrls,page.createdUrls);
  page.setImageLoad(true);await page.advance(1500);
  assert.match(page.element("preview-time").textContent,/Updated/);
});

test("late native load after visibility abort cannot replace a newer preview",async()=>{
  const page=app({imageLoad:false});await page.show(fixture());
  const cancelledImage=page.images[0],lateLoad=cancelledImage.onload;
  page.setVisible(false);await flush();
  assert.equal(cancelledImage.onload,null);
  assert.equal(cancelledImage.onerror,null);
  assert.equal(cancelledImage.src,"");
  assert.ok(previewEvents(page).some(event=>event.name==="PreviewCancelled"));
  page.setImageLoad(true);page.setVisible(true);await page.advance(0);await page.show(fixture());
  const current=page.element("preview-image").src;
  assert.ok(current&&current!==cancelledImage.src);
  lateLoad();await flush();
  assert.equal(page.element("preview-image").src,current);
  assert.equal(page.element("connection-error").hidden,true);
  assert.ok(!page.revokedUrls.includes(current));
  page.fireWindow("pagehide");await flush();
  assert.equal(page.element("preview-image").src,"");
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

test("a body that ignores abort cannot wedge polling and a late body cannot overwrite fresh status",async()=>{
  const page=app({ignoreAbort:true});await page.show(fixture());await page.advance(3000);
  let finishBody;const body=new Promise(resolve=>{finishBody=resolve;});
  page.pendingStatus.resolve(null,{text:body});await flush();await page.advance(8000);
  assert.equal(page.element("start-button").disabled,true);
  await page.advance(3000);
  assert.ok(page.xhrRequests.some(xhr=>xhr.url.startsWith("/api/status?")),"transport failure must switch subsequent reads to XHR");
  await page.show(fixture(true));
  finishBody(JSON.stringify(fixture(false)));await flush();
  assert.equal(page.element("run-state-text").textContent,"Collecting images");
  assert.equal(page.element("connection-error").hidden,true);
});

test("a fetch that ignores abort and a stalled compatibility read both release their deadlines",async()=>{
  const page=app({ignoreAbort:true,health:false});await page.advance(11000);
  assert.equal(page.requests.length,2);assert.ok(page.requests[0].aborted);
  assert.ok(page.xhrRequests.some(xhr=>xhr.url.startsWith("/api/status?")));
  await page.advance(11000);assert.equal(page.requests.length,3);assert.ok(page.requests[1].aborted);
  await page.show(fixture());assert.equal(page.element("connection-error").hidden,true);
});

test("persistent instant JSON failures reload once only when native HTTP still succeeds",async()=>{
  const page=app({statusFails:true,health:false});await page.advance(35000);
  assert.equal(page.reloadCount,1);assert.equal(page.posts.length,0);
  const events=JSON.parse(page.storage.get('garage-camera-client-events-v1')).events;
  assert.ok(events.some(e=>e.name==='NativeHealthAlive'&&e.transport==='image'));
  assert.ok(events.some(e=>e.event==='auto_reload'));
  assert.ok(events.every(e=>e.client_build==='20261110-independent-preview'&&e.page_id));
  await page.advance(65000);assert.equal(page.reloadCount,1,'no rapid reload loop');
});

test("a real outage, delayed server status or blocked session storage never cause reload loops",async()=>{
  for(const options of [{statusFails:true,health:false,nativeHealth:false},{statusHttpError:true},{statusFails:true,health:false,sessionBlocked:true}]){
    const page=app(options);await page.advance(65000);assert.equal(page.reloadCount,0);
  }
  const page=app({statusFails:true,health:false,sessionStored:new Map([['garage-dashboard-auto-reload','1699999990000']])});
  await page.advance(65000);assert.equal(page.reloadCount,0);
});

test("stuck-session recovery keeps unsaved settings and cancels reload after fresh status",async()=>{
  const dirty=app({health:false});await dirty.show(fixture());dirty.element('motion-threshold').value='7';dirty.element('settings-form').fire('input');
  dirty.setStatusFails(true);await dirty.advance(40000);assert.equal(dirty.reloadCount,0);assert.equal(dirty.element('motion-threshold').value,'7');
  const recovered=app({statusFails:true,health:false});await recovered.advance(30500);recovered.setStatusFails(false);await recovered.show(fixture());await recovered.advance(1000);assert.equal(recovered.reloadCount,0);
});

test("a hung mutation releases controls without automatically repeating a possibly completed action",async()=>{
  const page=app({controlHangs:true});await page.show(fixture());
  page.element("start-button").fire("click");await flush();await page.advance(15000);
  assert.equal(page.posts.length,1);assert.match(page.element("toast").textContent,/may have completed/);
  await page.show(fixture(true));assert.equal(page.element("stop-button").disabled,false);assert.equal(page.posts.length,1);
});

test("manual reconnect preserves unsaved settings and never sends a control action",async()=>{
  const page=app();await page.show(fixture());page.element("motion-threshold").value="7";page.element("settings-form").fire("input");
  page.element("reconnect-button").fire("click");await page.advance(0);await page.show(fixture());
  assert.equal(page.element("motion-threshold").value,"7");assert.equal(page.posts.length,0);assert.equal(page.element("connection-error").hidden,true);
});

test("stale previews are covered while fresh door status remains usable",async()=>{
  const page=app();await page.show(fixture());page.setImageLoad(false);
  await page.advance(3000);await page.show(fixture());await page.advance(3000);await page.show(fixture());await page.advance(1000);
  assert.equal(page.element("preview-placeholder").hidden,false);assert.match(page.element("preview-message").textContent,/preview is stale/);
  assert.equal(page.element("start-button").disabled,false);assert.equal(page.element("connection-error").hidden,true);
  page.setImageLoad(true);await page.advance(1000);page.images.at(-1).onload?.();await flush();
  assert.equal(page.element("preview-placeholder").hidden,true);
});
