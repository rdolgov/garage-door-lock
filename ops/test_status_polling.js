"use strict";

// Exercise the actual dashboard script with delayed/failed LAN responses.
// No Pi, real camera, speaker or browser is contacted.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");

const source = fs.readFileSync(path.join(__dirname,"../capture_service/static/app.js"),"utf8");
const flush = async () => { for (let i=0;i<20;i++) await Promise.resolve(); };

class Element {
  constructor() {
    this.value = ""; this.hidden = false; this.disabled = false; this.textContent = "";
    this.lastChild = {textContent:""}; this.listeners = new Map(); this.classes = new Set();
    this.classList = {
      add: name => this.classes.add(name), remove: name => this.classes.delete(name),
      toggle: (name,on) => { if (on) this.classes.add(name); else this.classes.delete(name); }
    };
    this.style = {setProperty(){}};
  }
  addEventListener(name, fn) { this.listeners.set(name,fn); }
  fire(name, event={}) { return this.listeners.get(name)?.(event); }
  setAttribute(name,value) { this[name] = value; }
  removeAttribute(name) { delete this[name]; }
  closest() { return this; }
  replaceChildren() {}
  reportValidity() { return true; }
}

function fixture(running=false) {
  return {csrf_token:"test-token",camera:{connected:true,width:720,height:1280},
    capture:{running,mode:"motion",total_images:23,session_id:null},
    settings:{mode:"motion",rotation_degrees:90,interval_seconds:5,
      background_interval_seconds:30,cooldown_seconds:2,motion_threshold:.02,max_storage_gb:2},
    storage:{used_bytes:100,max_bytes:1000,free_bytes:10000},
    speaker:{available:true,busy:false},announcements:{enabled:true,available:true}};
}

function app() {
  let now=0, nextId=0, active=0, maxActive=0;
  const timers = new Map(), elements = new Map(), events = new Map(), docEvents = new Map();
  const requests = [], posts = [];
  const element = id => { if (!elements.has(id)) elements.set(id,new Element()); return elements.get(id); };
  const schedule = (fn,delay,interval=0) => { const id=++nextId; timers.set(id,{fn,at:now+delay,interval}); return id; };
  const response = data => ({ok:true,status:200,text:async()=>JSON.stringify(data)});
  const document = {hidden:false,getElementById:element,addEventListener:(name,fn)=>docEvents.set(name,fn)};
  const context = {console,Intl,Date,URL,AbortController,TypeError,
    location:{href:"http://pi.test:8080/",origin:"http://pi.test:8080"},document,
    window:{addEventListener:(name,fn)=>events.set(name,fn)},
    setTimeout:(fn,delay)=>schedule(fn,delay),clearTimeout:id=>timers.delete(id),
    setInterval:(fn,delay)=>schedule(fn,delay,delay),
    fetch:(url,options={})=>{
      if (url === "/api/status") {
        active++; maxActive=Math.max(maxActive,active);
        let resolve,reject,done=false;
        const promise = new Promise((yes,no)=>{resolve=yes;reject=no;});
        const settle = (fn,value)=>{ if (done) return; done=true;active--;fn(value); };
        const req = {resolve:data=>settle(resolve,response(data)),reject:error=>settle(reject,error)};
        requests.push(req);
        options.signal.addEventListener("abort",()=>{const error=new Error("aborted");error.name="AbortError";req.reject(error);},{once:true});
        return promise;
      }
      if (options.method === "POST") {
        posts.push({url,payload:JSON.parse(options.body)});
        return Promise.resolve(response({ok:true}));
      }
      if (url.startsWith("/api/frames")) return Promise.resolve(response({items:[],total:0}));
      return Promise.reject(new Error("Synthetic preview unavailable"));
    }
  };
  vm.runInNewContext(source,context,{filename:"app.js"});
  return {element,requests,posts,get maxActive(){return maxActive;},
    fireWindow:name=>events.get(name)?.(),
    setVisible:visible=>{document.hidden=!visible;docEvents.get("visibilitychange")?.();},
    async advance(ms) {
      const target=now+ms;
      while (true) {
        const next=[...timers].filter(([,item])=>item.at<=target).sort((a,b)=>a[1].at-b[1].at)[0];
        if (!next) break;
        const [id,item]=next; now=item.at;timers.delete(id);
        if (item.interval) timers.set(id,{...item,at:now+item.interval});
        item.fn(); await flush();
      }
      now=target; await flush();
    }};
}

test("slow polling never overlaps and failed LAN requests recover without reload",async()=>{
  const page=app();
  await page.advance(9000);
  assert.equal(page.requests.length,1,"a slow response must not start more status fetches");
  assert.equal(page.maxActive,1);
  page.requests[0].resolve(fixture());await flush();
  assert.equal(page.element("start-button").disabled,false);
  page.element("motion-threshold").value="7";
  page.element("settings-form").fire("input");
  await page.advance(3000);
  page.requests[1].reject(new TypeError("Wi-Fi unavailable"));await flush();
  assert.equal(page.element("connection-error").hidden,false);
  assert.equal(page.element("start-button").disabled,true);
  assert.equal(page.element("connection-status").lastChild.textContent,"Reconnecting to Pi…");
  await page.advance(3000);
  page.requests[2].resolve(fixture());await flush();
  assert.equal(page.element("connection-error").hidden,true);
  assert.equal(page.element("start-button").disabled,false);
  assert.equal(page.element("motion-threshold").value,"7","recovery must preserve unsaved settings");
  assert.equal(page.maxActive,1);
});

test("successful Start requires a fresh status and an older poll failure cannot disconnect it",async()=>{
  const page=app();page.requests[0].resolve(fixture());await flush();
  await page.advance(3000); // Older status request is now in flight.
  page.element("start-button").fire("click");await flush();
  assert.equal(page.posts.length,1);
  assert.equal(page.posts[0].url,"/api/start");
  assert.equal(page.requests.length,2,"Start coalesces a follow-up instead of overlapping");
  page.requests[1].reject(new TypeError("Old connection failed"));await flush();
  assert.equal(page.element("connection-error").hidden,true,"a pre-Start failure is stale");
  assert.equal(page.requests.length,3,"Start must obtain a post-mutation status");
  page.requests[2].resolve(fixture(true));await flush();
  assert.equal(page.element("stop-button").disabled,false);
  assert.equal(page.element("run-state-text").textContent,"Collecting images");
  assert.equal(page.maxActive,1);
});

test("visibility and online events coalesce while a request is pending",async()=>{
  const page=app();
  page.fireWindow("online");page.fireWindow("online");
  page.setVisible(false);page.setVisible(true);page.setVisible(true);
  assert.equal(page.requests.length,1);
  page.requests[0].resolve(fixture());await flush();
  assert.equal(page.requests.length,2,"many recovery events produce one queued follow-up");
  page.requests[1].resolve(fixture());await flush();
  assert.equal(page.requests.length,2);
  assert.equal(page.maxActive,1);
});

test("a timed-out status request is aborted and automatic polling resumes",async()=>{
  const page=app();await page.advance(15000);
  assert.equal(page.requests.length,1);
  assert.equal(page.element("start-button").disabled,true);
  assert.equal(page.element("connection-error").hidden,false);
  await page.advance(3000);
  page.requests[1].resolve(fixture());await flush();
  assert.equal(page.element("connection-error").hidden,true);
  assert.equal(page.element("start-button").disabled,false);
  assert.equal(page.maxActive,1);
});
