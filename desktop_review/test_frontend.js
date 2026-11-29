"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const {test}=require("node:test");
const helpers=require("./static/app.js");
const ROOT=__dirname,ID="a".repeat(64),SECOND="b".repeat(64);
const MODEL_BUILT_AT="2026-11-04T08:04:53.991924-08:00";
const MODEL_VERIFIED_AT="2026-11-04T16:26:27Z";
const flush=async()=>{for(let n=0;n<40;n++)await Promise.resolve();};

test("review labels keep door position independent and use optimistic revisions",()=>{
  const record={revision:4};
  assert.deepEqual(helpers.reviewPayload(record,{door_state:"open",clearance:"blocked",review_status:"reviewed",notes:"Hatch crosses the opening"}),
    {door_state:"open",clearance:"blocked",review_status:"reviewed",notes:"Hatch crosses the opening",expected_revision:4});
  for(const [door,clearance] of [["closed","clear"],["open","not_applicable"],["unknown","clear"],["transition","blocked"]])
    assert.throws(()=>helpers.reviewPayload(record,{door_state:door,clearance,review_status:"reviewed"}));
  assert.equal(helpers.reviewPayload(record,{door_state:"closed",clearance:"not_applicable",review_status:"needs_review"}).clearance,"not_applicable");
  assert.throws(()=>helpers.reviewPayload({revision:"4"},{door_state:"open",clearance:"clear",review_status:"reviewed"}));
});

test("filters are escaped and pagination is included",()=>{
  const url=new URL(helpers.imageQuery({q:"hatch & bicycle",event_id:"a/b ?",door_state:"open"},36,36),"http://localhost");
  assert.equal(url.searchParams.get("q"),"hatch & bicycle");assert.equal(url.searchParams.get("event_id"),"a/b ?");
  assert.equal(url.searchParams.get("offset"),"36");assert.equal(url.searchParams.get("door_state"),"open");
  assert.equal(url.searchParams.has("clearance"),false);
  assert.equal(new URL(helpers.imageQuery({category:"open_clear"}),"http://localhost").searchParams.get("category"),"open_clear");
});

test("a correction moves between category piles with live counts and Undo",async()=>{
  const page=browser();await flush();
  await page.element("category-piles").children[4].fire("click");await flush();
  assert.equal(page.element("image-grid").children.length,2);
  await page.card(0).children[1].children[0].fire("click");await flush();
  assert.equal(page.element("image-grid").children.length,1);
  assert.equal(page.element("category-piles").children[1].textContent,"Open · clear · 1");
  await page.element("category-piles").children[1].fire("click");await flush();
  assert.equal(page.element("image-grid").children.length,1);
  assert.equal(page.card(0).children[1].children[0].attributes["aria-pressed"],"true");
  await page.element("undo-quick-review").fire("click");await flush();
  assert.equal(page.element("image-grid").children.length,0);
  assert.equal(page.element("category-piles").children[4].textContent,"Unsure · 2");
});

test("global Training navigation queues and cancels work without claiming it started",async()=>{
  const page=browser();await flush();await page.element("training-tab").fire("click");await flush();
  assert.equal(page.element("images-view").hidden,true);assert.equal(page.element("training-view").hidden,false);
  assert.match(page.element("schedule-current").textContent,/02:00.*applied/);
  await page.element("queue-training").fire("click");await flush();
  assert.match(page.element("training-message").textContent,/queued.*not started/);
  assert.equal(page.element("training-jobs").children.length,1);
  await page.element("training-jobs").children[0].children[1].fire("click");await flush();
  assert.match(page.element("training-jobs").children[0].children[0].children[1].textContent,/Cancelled/);
  page.element("schedule-time").value="03:30";page.element("schedule-enabled").checked=false;
  await page.element("schedule-time").fire("input");
  await page.element("refresh-training").fire("click");await flush();
  assert.equal(page.element("schedule-time").value,"03:30","Background status refresh must preserve an edited schedule");
  await page.element("schedule-form").fire("submit",{preventDefault(){}});await flush();
  assert.match(page.element("training-message").textContent,/Schedule change queued/);
  assert.match(page.element("schedule-current").textContent,/02:00/);
  assert.equal(page.element("schedule-time").value,"03:30");
  assert.match(page.element("training-jobs").children.at(-1).children[0].children[0].textContent,/pause nightly training/);
  await page.element("images-tab").fire("click");await flush();
});

test("a failed queue write is clearly unsaved and can be retried",async()=>{
  const page=browser({failQueue:true});await flush();await page.element("training-tab").fire("click");await flush();
  await page.element("queue-training").fire("click");await flush();
  assert.match(page.element("training-message").textContent,/not saved.*Queue unavailable/);
  assert.equal(page.element("queue-training").disabled,false);
  await page.element("images-tab").fire("click");await flush();
});

const descendants=node=>[node,...node.children.flatMap(descendants)];
const findText=(node,text)=>descendants(node).find(child=>child.textContent===text);
test("spot checking an image requires a click; opinions, labels, queue and dismissal are independent",async()=>{
  const checks=[],page=browser({spotChecks:checks});await flush();
  const writes=()=>page.calls.filter(call=>call.options.method==="POST").map(call=>call.url);
  assert.deepEqual(writes(),[]);
  await page.card(0).children[0].fire("click");await flush();
  assert.equal(page.element("detail-spot").textContent,"Send photo to 2 OpenAI models");
  await Promise.all([page.element("detail-spot").fire("click"),page.element("detail-spot").fire("click")]);await flush();
  assert.deepEqual(writes(),["/api/spot-checks"]);
  assert.equal(page.element("detail-spot").textContent,"View this spot check");
  await page.element("detail-spot").fire("click");await flush();
  assert.equal(page.element("image-dialog").open,false);assert.equal(page.element("spot-checks-view").hidden,false);
  Object.assign(checks[0],{status:"complete",verdict:"review",opinions:[
    {model:"reviewer-a",state:"open_clear",reason:"Person stands outside the door track."},
    {model:"reviewer-b",state:"uncertain",reason:"The hatch edge is hard to distinguish."}]});
  await page.element("spot-refresh").fire("click");await flush();
  const inbox=page.element("spot-inbox");
  assert.equal(page.element("spot-count").textContent,"1");assert.match(page.element("spot-notice-text").textContent,/1 spot check finished/);
  for(const text of ["Pi at capture · Open · blocked","reviewer-a","Open · clear","Unsure","The hatch edge is hard to distinguish."])assert.ok(findText(inbox,text),text);
  assert.deepEqual(writes(),["/api/spot-checks"]);
  await findText(inbox,"Review / correct label").fire("click");await flush();
  await page.element("detail-quick-actions").children[0].fire("click");await flush();
  assert.equal(page.posts[0].data.clearance,"clear");assert.equal(page.element("detail-title").textContent,"frame.jpg");
  await page.element("close-detail").fire("click");await flush();assert.equal(page.element("spot-count").textContent,"1");
  await findText(inbox,"Queue retraining").fire("click");await flush();
  assert.match(page.element("spot-message").textContent,/Retraining request queued/);
  await findText(inbox,"Dismiss check").fire("click");await flush();
  assert.equal(page.element("spot-count").hidden,true);assert.ok(findText(page.element("spot-other"),"Dismissed · Needs your review"));
  assert.deepEqual(writes(),["/api/spot-checks","/api/images/"+ID+"/review","/api/training/requests","/api/spot-checks/"+ID+"/dismiss"]);
});

test("spot checks deep link shows capture provenance; sampling requires an explicit opt-in",async()=>{
  const checks=[{id:SECOND,reported_state:null,status:"complete",verdict:"review",opinions:[],source:"import"}];
  const page=browser({spotChecks:checks,hash:"#spot-checks"});await flush();
  assert.equal(page.element("spot-checks-view").hidden,false);
  assert.ok(findText(page.element("spot-inbox"),"Pi at capture · Unavailable"));
  assert.ok(findText(page.element("spot-inbox"),"Sampled on import"));
  assert.equal(page.element("spot-sampling").checked,false);assert.equal(page.element("spot-sampling").disabled,false);
  const send=findText(page.element("spot-candidates"),"Send photo to 2 OpenAI models");
  assert.equal(send.attributes["aria-describedby"],"spot-disclosure");
  assert.equal(page.calls.some(call=>call.options.method==="POST"),false);
  page.element("spot-sampling").checked=true;await page.element("spot-sampling").fire("change");await flush();
  assert.deepEqual(page.calls.filter(call=>call.options.method==="POST").map(call=>[call.url,JSON.parse(call.options.body)]),
    [["/api/spot-checks/settings",{sample_on_import:true}]]);
  assert.match(page.element("spot-message").textContent,/future imports/);
});

test("missing API key preserves review and an HTTP-compatible chat handoff without uploading",async()=>{
  const page=browser({spotAvailable:false,hash:"#spot-checks"});await flush();
  assert.match(page.element("spot-provider").textContent,/OPENAI_API_KEY/);
  assert.equal(page.element("spot-sampling").disabled,true);
  assert.equal(findText(page.element("spot-candidates"),"Send photo to 2 OpenAI models").disabled,true);
  await findText(page.element("spot-candidates"),"Review photo").fire("click");await flush();
  assert.equal(page.element("detail-spot").disabled,true);assert.equal(page.element("detail-copy-spot").disabled,false);
  await page.element("detail-copy-spot").fire("click");await flush();
  const request=page.element("spot-copy-text");
  assert.equal(request.hidden,false);assert.equal(request.selectedText,true);
  assert.ok(request.value.includes(ID));assert.ok(request.value.includes("ask me before changing a label or training"));
  assert.equal(page.calls.some(call=>call.options.method==="POST"),false);
});

test("component navigation resolves exact model identities without guessing stage names",()=>{
  const cards=[{id:"other",model_id:"different"},{id:"door-v2",model_id:"door-exact",status:"selected_component"}];
  assert.equal(helpers.componentTarget({name:"Door Model",model_id:"door-exact"},cards).id,"door-v2");
  assert.equal(helpers.componentTarget({name:"Door Model",model_id:"missing"},cards),null);
});

test("imported media URLs cannot load third-party or executable resources",()=>{
  const fallback="/media/"+ID;
  for(const value of ["javascript:alert(1)","https://example.com/private.jpg","//example.com/x","/media/../../secret","file:///C:/secret"])
    assert.equal(helpers.safeMediaUrl(value,fallback),fallback);
  assert.equal(helpers.safeMediaUrl("/thumbs/"+ID,fallback),"/thumbs/"+ID);
  assert.equal(helpers.safeCaseImageUrl("/api/models/door-first-v6/cases/validation/12/image"),"/api/models/door-first-v6/cases/validation/12/image");
  assert.equal(helpers.safeCaseImageUrl("https://example.com/image"),null);
  assert.equal(helpers.safeCaseImageUrl("/api/models/../cases/x/0/image"),null);
});

class Element {
  constructor(tag="div"){this.tagName=tag.toUpperCase();this.children=[];this.listeners=new Map();this.attributes={};this.value="";this.hidden=false;this.disabled=false;this.open=false;this.textContent="";this.options=[];this.classes=new Set();
    this.classList={add:x=>this.classes.add(x),toggle:(x,on)=>on?this.classes.add(x):this.classes.delete(x)};}
  addEventListener(name,fn){if(!this.listeners.has(name))this.listeners.set(name,[]);this.listeners.get(name).push(fn);}
  async fire(name,event={}){for(const fn of this.listeners.get(name)||[])await fn(event);}
  append(...nodes){this.children.push(...nodes);}
  replaceChildren(...nodes){this.children=[...nodes];}
  get firstChild(){return this.children[0];}
  setAttribute(name,value){this.attributes[name]=value;}
  removeAttribute(name){delete this.attributes[name];}
  showModal(){this.open=true;}
  close(){this.open=false;}
  scrollIntoView(){}
  focus(){}
  select(){this.selectedText=true;}
  click(){return this.fire("click");}
  remove(){}
}

function browser({conflict=false,assistantReviewed=false,reportCases=[],staleDetail=false,saveGate=null,detailGate=null,failSecond=false,recordCount=2,hideReviewed=false,failQueue=false,spotChecks=[],spotAvailable=true,hash="",search="",auditReason=null}={}){
  const html=fs.readFileSync(path.join(ROOT,"static/index.html"),"utf8"),source=fs.readFileSync(path.join(ROOT,"static/app.js"),"utf8");
  const ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(match=>match[1]);
  const elements=new Map(ids.map(id=>[id,new Element()])),calls=[],posts=[],jobs=[];
  const spotData={available:spotAvailable,sample_on_import:false,models:["reviewer-a","reviewer-b"],checks:spotChecks,
    candidates:[{id:ID,captured_at:"2026-11-28T17:20:00Z",reported_state:"open_blocked",event_id:"keypad"}]};
  elements.get("advance-after-label").checked=true;
  for(const [id,labels] of [["review-door",helpers.DOOR],["review-clearance",helpers.CLEARANCE],["review-status",helpers.REVIEW]])elements.get(id).options=Object.keys(labels).map(value=>({value,disabled:false}));
  const image={id:ID,filename:"frame.jpg",width:720,height:1280,door_state:"open",clearance:"uncertain",review_status:"unreviewed",notes:"",event_id:"hatch test",revision:1,provenance:[{source:"assistant",reason:"Check the raised hatch",confidence:"moderate"}]};
  if(assistantReviewed){image.review_status="reviewed";image.reviewed_by="assistant";}
  const second={...image,id:SECOND,filename:"second.jpg"};
  if(auditReason){image.audit_reason=auditReason;image.review_status="needs_review";}
  const records=[image,second];for(let n=2;n<recordCount;n++)records.push({...image,id:String(n+1).padStart(64,"0"),filename:"frame-"+n+".jpg"});
  const recordMap=new Map(records.map(record=>[record.id,record]));
  const json=(data,status=200)=>({ok:status<400,status,json:async()=>JSON.parse(JSON.stringify(data))});
  const documentListeners=new Map();
  const document={getElementById:id=>{
    if(id.startsWith("spot-result-"))return [elements.get("spot-inbox"),elements.get("spot-other")].flatMap(list=>list.children).find(node=>node.id===id) || null;
    assert.ok(elements.has(id),"Unknown HTML id "+id);return elements.get(id);
  },createElement:tag=>new Element(tag),body:new Element("body"),addEventListener(name,fn){documentListeners.set(name,fn);}};
  const fetch=async(url,options={})=>{
    calls.push({url,options});
    const inPile=(record,key)=>!key||key==="all"?true:key==="uncertain"?record.clearance==="uncertain":key==="closed"?record.door_state==="closed":key==="needs_review"?record.review_status!=="reviewed":key==="audit_flags"?Boolean(record.audit_reason):record.door_state==="open"&&record.clearance===(key==="open_clear"?"clear":"blocked");
    if(url==="/api/summary")return json({csrf_token:"local-token",total_images:records.length,categories:Object.fromEntries(["all","open_clear","open_blocked","closed","uncertain","needs_review","audit_flags"].map(key=>[key,records.filter(r=>inPile(r,key)).length])),counts:{review_status:{unreviewed:2}},events:[{event_id:"hatch test",count:2}]});
    if(url==="/api/training")return json({jobs,schedule:{available:true,enabled:true,time:"02:00",cadence:"Daily"},last_checked:null});
    if(url==="/api/spot-checks" && !options.method)return json(spotData);
    if(url==="/api/spot-checks" && options.method==="POST"){
      const {image_id}=JSON.parse(options.body);
      assert.equal(options.headers["X-CSRF-Token"],"local-token");
      let check=spotChecks.find(item=>item.id===image_id);
      if(!check){check={id:image_id,reported_state:"open_blocked",captured_at:"2026-11-28T17:20:00Z",opinions:[]};spotChecks.unshift(check);}
      check.status="queued";return json({check},202);
    }
    if(url==="/api/spot-checks/settings"){spotData.sample_on_import=JSON.parse(options.body).sample_on_import;return json(spotData);}
    if(url.startsWith("/api/spot-checks/") && url.endsWith("/dismiss")){spotChecks.find(item=>url.includes(item.id)).dismissed=true;return json({ok:true});}
    if(url==="/api/training/requests"){
      if(failQueue)return json({error:"Queue unavailable"},503);
      const data=JSON.parse(options.body);assert.equal(options.headers["X-CSRF-Token"],"local-token");
      jobs.push({id:"c".repeat(32),kind:data.kind,status:"queued",payload:data,updated_at:"2026-11-02T12:00:00Z"});return json({job:jobs.at(-1)},202);
    }
    if(url.endsWith("/cancel")){jobs[0].status="cancelled";return json({job:jobs[0]});}
    if(url.startsWith("/api/images?")){
      const query=new URLSearchParams(url.split("?")[1]),offset=Number(query.get("offset")||0),limit=Number(query.get("limit")||36);
      const matching=records.filter(record=>(!hideReviewed || record.review_status!=="reviewed") && inPile(record,query.get("category")));
      return json({items:matching.slice(offset,offset+limit),total:matching.length,offset,limit});
    }
    const match=url.match(/^\/api\/images\/([a-f0-9]{64})(\/review)?$/);
    if(match && !match[2]){
      if(detailGate)await detailGate;
      if(failSecond && match[1]===SECOND)return json({error:"Image temporarily unavailable"},503);
      const target=recordMap.get(match[1]);return json({...target,revision:staleDetail?target.revision+1:target.revision});
    }
    if(match?.[2]){
      const data=JSON.parse(options.body);posts.push({data,options});
      if(saveGate)await saveGate;
      if(conflict)return json({error:"This review changed elsewhere",code:"revision_conflict",current:{...image,revision:2}},409);
      const target=recordMap.get(match[1]);
      assert.equal(data.expected_revision,target.revision,"Do not silently overwrite a stale review");
      Object.assign(target,data,{revision:target.revision+1,reviewed_by:"user"});
      return json({item:target});
    }
    if(url==="/api/models")return json({
      items:[
        {id:"candidate",title:"Local candidate",role:"clearance",status:"experimental",summary:"Development evidence only",trained_at:MODEL_BUILT_AT},
        {id:"door-component",model_id:"door-exact",title:"Door-position component",status:"selected_component",trained_at:"2026-11-01"}
      ],
      active_model_id:"candidate",note:"Local reports, not a live Pi connection.",last_verified_at:MODEL_VERIFIED_AT
    });
    if(url==="/api/models/candidate")return json({
      id:"candidate",title:"Local candidate",role:"clearance",model_id:"exact-candidate-id",trained_at:MODEL_BUILT_AT,
      training:{fit_count:14},components:[{name:"Door Model",model_id:"door-exact",features:"door-fixture",thresholds:{min_confidence:.9}}],
      parameters:[{label:"Threshold",value:.12}],
      evaluations:[{name:"Development",kind:"development",metrics:[{label:"False clears",value:0},{label:"False warnings",value:3}],cases:reportCases}],
      limitations:["Three unseen clear frames were rejected."]
    });
    if(url==="/api/models/door-component")return json({id:"door-component",title:"Door-position component",role:"Door position",training:{fit_count:141},limitations:[]});
    throw new Error("Unexpected URL "+url);
  };
  const windowListeners=new Map(),window={location:{hash,pathname:"/",search},addEventListener(name,fn){windowListeners.set(name,fn);}};
  vm.runInNewContext(source,{document,window,fetch,console,Intl,URLSearchParams,Date,AbortController,setTimeout,clearTimeout,TypeError,module:{exports:{}}},{filename:"desktop-review-app.js"});
  return{element:id=>elements.get(id),calls,posts,card:index=>elements.get("image-grid").children[index],key:event=>documentListeners.get("keydown")(event),unload:event=>windowListeners.get("beforeunload")(event)};
}

test("an audit link opens the filtered pile and the requested photo with its reason",async()=>{
  const page=browser({search:"?category=audit_flags&image="+ID,auditReason:"Panel looks partly down."});
  await flush();
  assert.equal(page.element("image-grid").children.length,1);
  assert.equal(page.element("image-dialog").open,true);
  assert.equal(page.element("detail-audit-reason").textContent,"Panel looks partly down.");
});

test("actual dashboard boot uses local APIs and renders library and model evidence",async()=>{
  const page=browser();await flush();
  assert.equal(page.element("metric-total").textContent,"2");assert.equal(page.element("image-grid").children.length,2);
  await page.element("models-tab").fire("click");await flush();assert.equal(page.element("images-view").hidden,true);
  const card=page.element("model-grid").children[0];await card.children.at(-1).fire("click");await flush();
  assert.equal(page.element("model-detail").hidden,false);
  assert.match(page.element("models-context").textContent,/not a live Pi connection/);
  assert.ok(page.element("models-context").textContent.includes("Deployment verified "+helpers.date(MODEL_VERIFIED_AT)));
  const walk=node=>[node,...node.children.flatMap(walk)];
  assert.ok(walk(page.element("model-grid")).some(node=>node.textContent==="Last verified artifact"));
  assert.ok(walk(card).some(node=>node.textContent==="Local candidate"));
  assert.ok(walk(card).some(node=>node.textContent==="Model name 2026-11-04 08:04:53 PST"));
  const legacyCard=page.element("model-grid").children[1];
  assert.ok(walk(legacyCard).some(node=>node.textContent==="Trained "+helpers.date("2026-11-01")));
  const details=walk(page.element("model-detail"));
  assert.ok(details.some(node=>node.textContent==="2026-11-04 08:04:53 PST"));
  assert.ok(details.some(node=>node.textContent==="exact-candidate-id"));
  const componentButton=walk(page.element("model-detail")).find(node=>node.textContent==="Open door-position report →");
  assert.ok(componentButton);await componentButton.fire("click");await flush();
  assert.ok(page.calls.some(call=>call.url==="/api/models/door-component"));
  assert.ok(page.calls.every(call=>call.url.startsWith("/api/")));
  assert.equal(page.posts.length,0);
});

test("actual review save sends CSRF and revision and preserves unsaved edits on conflict",async()=>{
  const page=browser({conflict:true});await flush();
  await page.card(0).children[0].fire("click");await flush();
  page.element("review-notes").value="My unsaved observation";page.element("review-status").value="reviewed";
  await page.element("review-form").fire("input");await page.element("review-form").fire("submit",{preventDefault(){}});await flush();
  assert.equal(page.posts.length,1);assert.equal(page.posts[0].data.expected_revision,1);
  assert.equal(page.posts[0].options.headers["X-CSRF-Token"],"local-token");
  assert.equal(page.element("review-notes").value,"My unsaved observation");
  assert.equal(page.element("detail-error").hidden,false);assert.equal(page.element("save-status").textContent,"Not saved");
  await page.element("close-detail").fire("click");assert.equal(page.element("image-dialog").open,true);
  // No silent overwrite with the newer revision from the conflict body.
  await page.element("review-form").fire("submit",{preventDefault(){}});await flush();assert.equal(page.posts[1].data.expected_revision,1);
});

test("changing door to closed automatically removes a positive clearance label",async()=>{
  const page=browser();await flush();await page.card(0).children[0].fire("click");await flush();
  page.element("review-clearance").value="clear";page.element("review-door").value="closed";await page.element("review-door").fire("change");
  assert.equal(page.element("review-clearance").value,"not_applicable");
  await page.element("review-form").fire("submit",{preventDefault(){}});await flush();
  assert.equal(page.posts[0].data.clearance,"not_applicable");assert.equal(page.posts[0].data.door_state,"closed");
});

test("imported assistant review is visibly distinct from human review",async()=>{
  const page=browser({assistantReviewed:true});await flush();
  const card=page.card(0).children[0];assert.equal(card.children[0].children[1].textContent,"Assistant reviewed");
  await card.fire("click");await flush();assert.equal(page.element("detail-reviewer").textContent,"Assistant annotation");
  assert.match(page.element("metric-reviewed-note").textContent,/includes assistant/);
});

test("synthetic report checksums do not create nonexistent annotation links",async()=>{
  const syntheticUrl="/api/models/candidate/cases/development/0/image";
  const page=browser({reportCases:[
    {case_id:"synthetic-fixture",image_sha256:SECOND,image_url:syntheticUrl,expected:"blocked",actual:"not_clear"},
    {case_id:"indexed-fixture",image_id:ID,image_sha256:ID,expected:"clear",actual:"clear"}
  ]});await flush();await page.element("models-tab").fire("click");await flush();
  await page.element("model-grid").children[0].children.at(-1).fire("click");await flush();
  const walk=node=>[node,...node.children.flatMap(walk)],nodes=walk(page.element("model-detail"));
  assert.equal(nodes.some(node=>node.tagName==="BUTTON" && node.textContent==="synthetic-fixture"),false);
  assert.ok(nodes.some(node=>node.tagName==="SPAN" && node.textContent==="synthetic-fixture"));
  assert.ok(nodes.some(node=>node.tagName==="A" && node.href===syntheticUrl));
  const indexed=nodes.find(node=>node.tagName==="BUTTON" && node.textContent==="indexed-fixture");
  assert.ok(indexed);await indexed.fire("click");await flush();
  assert.ok(page.calls.some(call=>call.url==="/api/images/"+ID));
});

test("grid quick labels save without opening a popup and Undo restores the previous labels",async()=>{
  const page=browser();await flush();
  assert.equal(page.card(0).tagName,"ARTICLE");
  assert.equal(page.card(0).children[0].children.some(node=>node.tagName==="BUTTON"),false);
  await page.card(0).children[1].children[0].fire("click");await flush();
  assert.equal(page.element("image-dialog").open,false);
  assert.equal(page.posts.length,1);assert.equal(page.posts[0].data.door_state,"open");
  assert.equal(page.posts[0].data.clearance,"clear");assert.equal(page.posts[0].data.review_status,"reviewed");
  assert.match(page.element("quick-save-status").textContent,/Saved:/);
  await page.element("undo-quick-review").fire("click");await flush();
  assert.equal(page.posts[1].data.expected_revision,2);assert.equal(page.posts[1].data.clearance,"uncertain");
  assert.equal(page.posts[1].data.review_status,"unreviewed");assert.equal(page.element("undo-quick-review").hidden,true);
});

test("stale grid labels are never silently applied over another tab's edit",async()=>{
  const page=browser({staleDetail:true});await flush();
  await page.card(0).children[1].children[1].fire("click");await flush();
  assert.equal(page.posts.length,0);assert.match(page.element("quick-save-status").textContent,/not saved/);
  assert.match(page.element("global-error").textContent,/another tab/);
});

test("popup shortcuts save and advance while notes typed before a quick label survive Undo",async()=>{
  const page=browser();await flush();await page.card(0).children[0].fire("click");await flush();
  page.element("review-notes").value="Keep my observation";await page.element("review-form").fire("input");
  await page.key({key:"2",target:{tagName:"BUTTON"},preventDefault(){}});await flush();
  assert.equal(page.posts[0].data.clearance,"blocked");assert.equal(page.posts[0].data.notes,"Keep my observation");
  assert.equal(page.element("detail-title").textContent,"second.jpg");
  await page.element("detail-undo-review").fire("click");await flush();
  assert.equal(page.posts[1].data.clearance,"uncertain");assert.equal(page.posts[1].data.notes,"Keep my observation");
  await page.key({key:"1",target:{tagName:"TEXTAREA"},preventDefault(){}});await flush();
  assert.equal(page.posts.length,2,"Typing a number in notes must not label an image");
});

test("closing flushes pending notes and does not require a separate Save click",async()=>{
  const page=browser();await flush();await page.card(0).children[0].fire("click");await flush();
  page.element("review-notes").value="Saved on close";await page.element("review-notes").fire("input");
  await page.element("close-detail").fire("click");await flush();
  assert.equal(page.posts.length,1);assert.equal(page.posts[0].data.notes,"Saved on close");
  assert.equal(page.element("image-dialog").open,false);
});

test("duplicate quick labels and close during a pending save create one write and no reopened popup",async()=>{
  let release;const saveGate=new Promise(resolve=>{release=resolve;});
  const page=browser({saveGate});await flush();await page.card(0).children[0].fire("click");await flush();
  const first=page.element("detail-quick-actions").children[0].fire("click");await flush();
  const duplicate=page.element("detail-quick-actions").children[1].fire("click");
  const close=page.element("close-detail").fire("click");await flush();
  assert.equal(page.posts.length,1);release();await Promise.all([first,duplicate,close]);await flush();
  assert.equal(page.posts.length,1);assert.equal(page.element("image-dialog").open,false);
  assert.equal(page.card(0).children[1].children[0].disabled,false);
});

test("a failed next-image load cannot relabel the previously displayed frame",async()=>{
  const page=browser({failSecond:true});await flush();await page.card(0).children[0].fire("click");await flush();
  await page.element("next-image").fire("click");await flush();
  assert.equal(page.element("detail-title").textContent,"Image unavailable");
  await page.element("detail-quick-actions").children[0].fire("click");await flush();
  assert.equal(page.posts.length,0);assert.equal(page.element("detail-quick-actions").children[0].disabled,true);
});

test("closing during an image load restores grid controls when the request finishes",async()=>{
  let release;const detailGate=new Promise(resolve=>{release=resolve;});
  const page=browser({detailGate});await flush();const opening=page.card(0).children[0].fire("click");await flush();
  await page.element("close-detail").fire("click");release();await opening;await flush();
  assert.equal(page.element("image-dialog").open,false);assert.equal(page.card(0).children[1].children[0].disabled,false);
});

test("filtered auto-next continues after the old page's last frame and recovers an emptied last page",async()=>{
  const page=browser({recordCount:37,hideReviewed:true});await flush();
  await page.card(35).children[0].fire("click");await flush();
  await page.element("detail-quick-actions").children[0].fire("click");await flush();
  assert.equal(page.element("detail-title").textContent,"frame.jpg");
  await page.element("close-detail").fire("click");
  await page.element("next-page").fire("click");await flush();
  // There are now exactly 36 matching records: an out-of-range offset returns to page one.
  assert.equal(page.element("image-grid").children.length,36);
  assert.ok(page.calls.filter(call=>call.url.startsWith("/api/images?")).at(-1).url.includes("offset=0"));
});

test("a genuine final unfiltered image does not wrap to the first after quick save",async()=>{
  const page=browser();await flush();await page.card(1).children[0].fire("click");await flush();
  await page.element("detail-quick-actions").children[2].fire("click");await flush();
  assert.equal(page.element("detail-title").textContent,"second.jpg");assert.equal(page.posts[0].data.door_state,"closed");
});

test("quick review crosses an ordinary page boundary when more images remain",async()=>{
  const page=browser({recordCount:37});await flush();await page.card(35).children[0].fire("click");await flush();
  await page.element("detail-quick-actions").children[0].fire("click");await flush();
  assert.equal(page.element("detail-title").textContent,"frame-36.jpg");
  assert.equal(page.element("image-grid").children.length,1);
});

test("dropdowns autosave and a browser close warns only while a draft remains",async()=>{
  const page=browser();await flush();await page.card(0).children[0].fire("click");await flush();
  let warned=false;page.unload({preventDefault(){warned=true;}});assert.equal(warned,false);
  page.element("review-door").value="closed";await page.element("review-door").fire("change");
  page.unload({preventDefault(){warned=true;}});assert.equal(warned,true);
  await new Promise(resolve=>setTimeout(resolve,15));await flush();
  assert.equal(page.posts.length,1);assert.equal(page.posts[0].data.clearance,"not_applicable");
  warned=false;page.unload({preventDefault(){warned=true;}});assert.equal(warned,false);
});
