"use strict";
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const root=path.join(__dirname,"../capture_service/static");
const source=fs.readFileSync(path.join(root,"app.js"),"utf8");
const identifiers=new Set([...fs.readFileSync(path.join(root,"index.html"),"utf8").matchAll(/\bid="([^"]+)"/g)].map(match=>match[1]));
const flush=async()=>{for(let i=0;i<40;i++) await Promise.resolve();};
class Element {
  constructor(){this.value="";this.hidden=false;this.disabled=false;this._text="";this.lastChild={textContent:""};this.listeners=new Map();this.classes=new Set();this.children=[];
    this.classList={add:name=>this.classes.add(name),remove:name=>this.classes.delete(name),toggle:(name,on)=>on?this.classes.add(name):this.classes.delete(name)};
    this.style={setProperty(){}};}
  set textContent(value){if(this.failText){this.failText=false;throw new Error("Synthetic render failure");}this._text=value;}
  get textContent(){return this._text;}
  addEventListener(name,fn){this.listeners.set(name,fn);}
  fire(name,event={}){return this.listeners.get(name)?.(event);}
  setAttribute(name,value){this[name]=value;}removeAttribute(name){delete this[name];}
  replaceWith(element){this.replaceNode?.(element);}
  closest(){return this;}replaceChildren(){this.children=[];}append(...items){this.children.push(...items);}prepend(item){this.children.unshift(item);}
  reportValidity(){return true;}
}
function app({ignoreAbort=false,health=true,preview=true,decode=true,imageLoad=true,stored=null,controlResponse=null,controlHangs=false,xhr=true,statusFails=false,statusHttpError=false,nativeHealth=true,sessionStored=null,sessionBlocked=false}={}){
  let now=1700000000000,nextId=0,active=0,maxActive=0,reloadCount=0;
  const timers=new Map(),elements=new Map(),events=new Map(),docEvents=new Map(),storage=new Map();
  const session=sessionStored || new Map();
  if(stored)storage.set("garage-camera-client-events-v1",JSON.stringify(stored));
  const requests=[],posts=[],telemetry=[],fetches=[],images=[],imageRequests=[],xhrRequests=[],createdUrls=[],revokedUrls=[];
  const element=id=>{assert.ok(identifiers.has(id),`Missing HTML element: ${id}`);if(!elements.has(id)){const node=new Element();node.id=id;node.replaceNode=replacement=>{elements.set(id,replacement);replacement.replaceNode=node.replaceNode;};elements.set(id,node);}return elements.get(id);};
  const schedule=(fn,delay,interval=0)=>{const id=++nextId;timers.set(id,{fn,at:now+delay,interval});return id;};
  const response=(data,{status=200,text=null}={})=>({ok:status>=200&&status<300,status,text:async()=>text===null?JSON.stringify(data):text});
  const document={hidden:false,visibilityState:"visible",getElementById:element,createElement:()=>new Element(),addEventListener:(name,fn)=>docEvents.set(name,fn)};
  const navigator={onLine:true};
  class ClockDate extends Date{constructor(...args){super(...(args.length?args:[now]));}static now(){return now;}}
  class BlobURL extends URL{static createObjectURL(){const url="blob:fixture-"+(createdUrls.length+1);createdUrls.push(url);return url;}static revokeObjectURL(url){revokedUrls.push(url);}}
  let decodeCalls=0;
  class FixtureImage extends Element{
    constructor(){super();this.naturalWidth=480;this.naturalHeight=854;images.push(this);}
    set src(value){this._src=value;imageRequests.push({image:this,url:value});if(value.startsWith('/api/health.gif')){Promise.resolve().then(()=>nativeHealth ? this.onload?.() : this.onerror?.());return;}if(!preview||imageLoad==="error")Promise.resolve().then(()=>this.onerror?.());else if(imageLoad==="sync")this.onload?.();else if(imageLoad===true)Promise.resolve().then(()=>this.onload?.());}
    get src(){return this._src;}
    removeAttribute(name){if(name==="src")this._src="";else super.removeAttribute(name);}
    decode(){decodeCalls++;return decode?Promise.resolve():new Promise(()=>{});}
  }
  const context={console,Intl,Date:ClockDate,URL:BlobURL,Image:FixtureImage,AbortController,TypeError,TextEncoder,document,navigator,
    location:{href:"http://pi.test:8080/",origin:"http://pi.test:8080",reload:()=>{reloadCount++;}},localStorage:{getItem:key=>storage.get(key)||null,setItem:(key,value)=>storage.set(key,value)},
    sessionStorage:{getItem:key=>{if(sessionBlocked)throw new Error('Storage blocked');return session.get(key)||null;},setItem:(key,value)=>{if(sessionBlocked)throw new Error('Storage blocked');session.set(key,value);}},
    window:{addEventListener:(name,fn)=>events.set(name,fn)},
    setTimeout:(fn,delay)=>schedule(fn,delay),clearTimeout:id=>timers.delete(id),setInterval:(fn,delay)=>schedule(fn,delay,delay),
    fetch:(url,options={})=>{
      fetches.push({url,options});
      const route=url.split('?')[0];
      if(route==="/api/status"){
        if(statusFails)return Promise.reject(new TypeError('Load failed'));
        if(statusHttpError)return Promise.resolve(response({error:'Status sampler pending'},{status:503}));
        active++;maxActive=Math.max(maxActive,active);
        let yes,no;const promise=new Promise((resolve,reject)=>{yes=resolve;no=reject;});
        const request={settled:false,aborted:false,resolve(data,opts){if(this.settled)return;this.settled=true;active--;yes(response(data,opts));},reject(error){if(this.settled)return;this.settled=true;active--;no(error);}};
        requests.push(request);options.signal.addEventListener("abort",()=>{request.aborted=true;if(!ignoreAbort){const error=new Error("aborted");error.name="AbortError";request.reject(error);}},{once:true});
        return promise;
      }
      if(route==="/api/health")return health?Promise.resolve(response({ok:true,instance_id:"fixture-service",status_requests_in_flight:0,oldest_status_request_ms:0})):Promise.reject(new TypeError("Synthetic health failure"));
      if(options.method==="POST"){
        const entry={url,payload:JSON.parse(options.body),headers:options.headers};
        if(url==="/api/client-events")telemetry.push(entry);else posts.push(entry);
        if(controlHangs && url!=="/api/client-events")return new Promise(()=>{});
        return Promise.resolve(response(url==="/api/client-events" ? {ok:true} : controlResponse || {ok:true}));
      }
      if(url.startsWith("/api/frames"))return Promise.resolve(response({items:[],total:0}));
      if(url.startsWith("/preview-small.jpg"))return preview?Promise.resolve({ok:true,status:200,headers:{get:()=>"image/jpeg"},blob:async()=>({})}):Promise.reject(new TypeError("Synthetic preview failure"));
      return Promise.reject(new Error("Unexpected URL "+url));
    }};
  if(xhr)context.XMLHttpRequest=class {
    open(method,url){this.url=url;this.method=method;this.controller=new AbortController();}
    send(){xhrRequests.push(this);context.fetch(this.url,{method:this.method,signal:this.controller.signal}).then(async response=>{this.status=response.status;this.responseText=await response.text();this.onload?.();},()=>this.onerror?.());}
    abort(){this.controller.abort();this.onabort?.();}
  };
  vm.runInNewContext(source,context,{filename:"app.js"});
  const page={element,requests,posts,telemetry,fetches,storage,session,navigator,images,imageRequests,xhrRequests,createdUrls,revokedUrls,get reloadCount(){return reloadCount;},get decodeCalls(){return decodeCalls;},get maxActive(){return maxActive;},
    setStatusFails:value=>{statusFails=value;},
    get pendingStatus(){return requests.find(request=>!request.settled&&!request.aborted);},
    setHealth:value=>{health=value;},
    setDecode:value=>{decode=value;},
    setImageLoad:value=>{imageLoad=value;},
    fireWindow(name,event={}){if(name==="online")navigator.onLine=true;if(name==="offline")navigator.onLine=false;events.get(name)?.(event);},
    setVisible(visible){document.hidden=!visible;document.visibilityState=visible?"visible":"hidden";docEvents.get("visibilitychange")?.();},
    async advance(ms){const target=now+ms;while(true){const next=[...timers].filter(([,item])=>item.at<=target).sort((a,b)=>a[1].at-b[1].at)[0];if(!next)break;const[id,item]=next;now=item.at;timers.delete(id);if(item.interval)timers.set(id,{...item,at:now+item.interval});item.fn();await flush();}now=target;await flush();},
    async show(data){if(!page.pendingStatus){page.fireWindow("online");await page.advance(0);}page.pendingStatus.resolve(data);await flush();},
    async disconnect(){page.fireWindow("online");await page.advance(0);page.pendingStatus.reject(new TypeError("Pi offline"));await flush();}};
  return page;
}
function fixture(running=false){return{csrf_token:"test-token",camera:{connected:true,width:720,height:1280},capture:{running,mode:"motion",total_images:23,session_id:null},settings:{mode:"motion",rotation_degrees:90,interval_seconds:5,background_interval_seconds:30,cooldown_seconds:2,motion_threshold:.02,max_storage_gb:2},storage:{used_bytes:100,max_bytes:1000,free_bytes:10000},speaker:{available:true,busy:false},announcements:{enabled:true,available:true}};}
module.exports={app,fixture,flush};
