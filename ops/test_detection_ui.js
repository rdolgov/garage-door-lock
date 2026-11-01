"use strict";

// Execute the actual dashboard against synthetic detector responses. No Pi or
// speaker is contacted, and the fixture checks every requested DOM identifier.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");

const root = path.join(__dirname, "../capture_service/static");
const source = fs.readFileSync(path.join(root, "app.js"), "utf8");
const html = fs.readFileSync(path.join(root, "index.html"), "utf8");
const identifiers = new Set([...html.matchAll(/\bid="([^"]+)"/g)].map(match => match[1]));
const flush = async () => { for (let i=0; i<25; i++) await Promise.resolve(); };

class Element {
  constructor() {
    this.value=""; this.textContent=""; this.hidden=false; this.disabled=false;
    this.listeners={}; this.lastChild={textContent:""}; this.classes=new Set();
    this.classList={add:name=>this.classes.add(name),remove:name=>this.classes.delete(name),
      toggle:(name,on)=>on ? this.classes.add(name) : this.classes.delete(name)};
    this.style={setProperty(){}};
  }
  addEventListener(name,fn) { this.listeners[name]=fn; }
  fire(name,event={}) { return this.listeners[name]?.(event); }
  setAttribute(name,value) { this[name]=value; }
  removeAttribute(name) { delete this[name]; }
  closest() { return this; }
  replaceChildren() {}
  reportValidity() { return true; }
}

function status(state="unknown", overrides={}) {
  return {csrf_token:"test-token", camera:{connected:true,width:720,height:1280},
    capture:{running:false,mode:"motion",total_images:0},settings:{mode:"motion",rotation_degrees:90},
    storage:{},speaker:{available:true},announcements:{available:true,enabled:true},
    detection:{operation_mode:"detect",state,can_close:state==="open_clear" ? true : state==="open_blocked" ? false : null,
      confidence:.97,frame_age_seconds:.4,inference_ms:26,audio_enabled:true,
      model:{available:true,model_id:"test-prototype"},...overrides}};
}

function app() {
  const elements=new Map(), events={}, requests=[], posts=[];
  const element=id=>{
    assert.ok(identifiers.has(id), `Dashboard requests a missing HTML element: ${id}`);
    if (!elements.has(id)) elements.set(id,new Element());
    return elements.get(id);
  };
  const response=data=>({ok:true,status:200,text:async()=>JSON.stringify(data)});
  const document={hidden:false,getElementById:element,addEventListener(){}};
  vm.runInNewContext(source, {console,Intl,Date,URL,AbortController,TypeError,document,
    location:{href:"http://pi.test:8080/",origin:"http://pi.test:8080"},
    window:{addEventListener:(name,fn)=>events[name]=fn},
    setTimeout:()=>1,clearTimeout(){},setInterval:()=>1,
    fetch:(url,options={})=>{
      if (url==="/api/status") return new Promise((resolve,reject)=>requests.push({resolve:data=>resolve(response(data)),reject}));
      if (options.method==="POST") { posts.push({url,payload:JSON.parse(options.body)}); return Promise.resolve(response({})); }
      if (url.startsWith("/api/frames")) return Promise.resolve(response({items:[],total:0}));
      return Promise.reject(new Error("Synthetic preview unavailable"));
    }}, {filename:"app.js"});
  return {element,requests,posts, async show(data) {
    if (!requests.length) events.online();
    requests.shift().resolve(data); await flush();
  }, async disconnect() {
    events.online();requests.shift().reject(new TypeError("Pi offline"));await flush();
  }};
}

test("four door states have distinct text and closed stays silent",async()=>{
  const page=app();
  for (const [value,label] of [["closed","Door closed"],["open_clear","Open · appears clear"],
    ["open_blocked","Open · blocked"],["unknown","Unable to assess"]]) {
    await page.show(status(value));
    assert.equal(page.element("detection-state").textContent,label);
    assert.equal(page.element("detection-result")["data-state"],value);
    assert.equal(page.element("start-button").disabled,true);
  }
  await page.show(status("closed"));
  assert.match(page.element("detection-audio-status").textContent,/music silent/);
  assert.match(page.element("detection-model").textContent,/test-prototype/);
  assert.match(page.element("detection-timing").textContent,/26 ms inference/);
});

test("stale, missing model or inconsistent clear results cannot display clear",async()=>{
  const page=app();
  for (const overrides of [{frame_age_seconds:3.1},{frame_age_seconds:null},{can_close:false},
    {model:{available:false,error:"Install a model"}}]) {
    await page.show(status("open_clear",overrides));
    assert.equal(page.element("detection-result")["data-state"],"unknown");
    assert.match(page.element("detection-description").textContent,/No happy cue/);
  }
  assert.equal(page.element("detection-error").textContent,"Install a model");
});

test("unfamiliar obstruction stays red without implying a calibrated safety score",async()=>{
  const page=app();
  const note="Possible obstruction; this view differs from training. Check the live view.";
  await page.show(status("open_blocked",{confidence:.99,decision_basis:"conservative_obstruction",
    raw_model_state:"unknown",candidate_state:"open_blocked",view_match:false,assessment_note:note}));
  assert.equal(page.element("detection-state").textContent,"Possible obstruction");
  assert.equal(page.element("detection-result")["data-state"],"open_blocked");
  assert.equal(page.element("detection-description").textContent,note);
  assert.equal(page.element("detection-confidence").textContent,"Clearance not confirmed");
  assert.doesNotMatch(page.element("detection-audio-status").textContent,/silent/);
});

test("unknown prominently explains rejection and marks detection as needing attention",async()=>{
  const page=app();
  const rejected=status("unknown",{confidence:.99,error:"This view differs from training."});
  rejected.capture.running=true; // A conflicting collector status must not hide attention.
  await page.show(rejected);
  assert.equal(page.element("run-state-text").textContent,"Detection needs attention");
  assert.equal(page.element("run-state").classes.has("needs-attention"),true);
  assert.equal(page.element("run-state").classes.has("collecting"),false);
  assert.match(page.element("detection-description").textContent,/This view differs from training/);
  assert.equal(page.element("detection-confidence").textContent,"Clearance not confirmed");
  await page.show(status("closed"));
  assert.equal(page.element("run-state").classes.has("needs-attention"),false);
  assert.equal(page.element("run-state-text").textContent,"Detection running");
});

test("losing the Pi immediately replaces the previous clear assessment",async()=>{
  const page=app();await page.show(status("open_clear"));await page.disconnect();
  assert.equal(page.element("detection-state").textContent,"Pi disconnected");
  assert.equal(page.element("detection-result")["data-state"],"unknown");
  assert.equal(page.element("detection-confidence").textContent,"Model score —");
  assert.equal(page.element("detect-mode-button").disabled,true);
});

test("workspace switch uses operation mode while keeping collection settings",async()=>{
  const page=app();await page.show(status("unknown",{operation_mode:"collect"}));
  assert.equal(page.element("collect-mode-button")["aria-pressed"],"true");
  assert.equal(page.element("start-button").disabled,false);
  page.element("motion-threshold").value="7";page.element("settings-form").fire("input");
  page.element("detect-mode-button").fire("click");await flush();
  assert.deepEqual(page.posts[0],{url:"/api/operation",payload:{mode:"detect"}});
  await page.show(status("closed"));
  assert.equal(page.element("mode").value,"motion");
  assert.equal(page.element("motion-threshold").value,"7");
  assert.equal(page.element("detect-mode-button")["aria-pressed"],"true");
});

test("music toggle sends only its boolean and shows persisted mute",async()=>{
  const page=app();await page.show(status("closed"));
  page.element("detection-audio-enabled").checked=false;
  page.element("detection-audio-enabled").fire("change");await flush();
  assert.deepEqual(page.posts[0],{url:"/api/detection/settings",payload:{audio_enabled:false}});
  await page.show(status("closed",{audio_enabled:false}));
  assert.equal(page.element("detection-audio-enabled").checked,false);
  assert.equal(page.element("detection-audio-status").textContent,"Detection music is muted.");
});
