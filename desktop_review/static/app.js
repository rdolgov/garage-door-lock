"use strict";
(() => {
  const DOOR = {open:"Open",closed:"Closed",transition:"In transition",unknown:"Unknown"};
  const CLEARANCE = {clear:"Clear",blocked:"Blocked",uncertain:"Uncertain",not_applicable:"Not applicable"};
  const REVIEW = {unreviewed:"Unreviewed",needs_review:"Needs review",reviewed:"Reviewed"};
  const QUICK_LABELS = [
    {label:"Open · clear",door_state:"open",clearance:"clear",review_status:"reviewed",tone:"clear"},
    {label:"Open · blocked",door_state:"open",clearance:"blocked",review_status:"reviewed",tone:"blocked"},
    {label:"Closed",door_state:"closed",clearance:"not_applicable",review_status:"reviewed",tone:"closed"},
    {label:"Unsure",door_state:"unknown",clearance:"uncertain",review_status:"needs_review",tone:"uncertain"}
  ];
  const humanize = value => String(value ?? "Not recorded").replaceAll("_", " ").replace(/^./, character=>character.toUpperCase());
  const number = value => Number.isFinite(Number(value)) ? new Intl.NumberFormat().format(Number(value)) : "—";
  const date = value => {
    if (!value) return "Date not recorded";
    const parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? String(value) : new Intl.DateTimeFormat(undefined,{dateStyle:"medium",timeStyle:"short"}).format(parsed);
  };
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
  function imageQuery(filters, offset=0, limit=36) {
    const query = new URLSearchParams({limit:String(limit),offset:String(offset)});
    for (const key of ["category","door_state","clearance","review_status","event_id","q"]) {
      const value=String(filters[key] ?? "").trim();if(value)query.set(key,value);
    }
    return "/api/images?"+query;
  }
  function reviewPayload(record, values) {
    if (!record || !Number.isInteger(record.revision) || record.revision<0) throw new Error("Reload this image before saving its review.");
    if (!Object.hasOwn(DOOR, values.door_state) || !Object.hasOwn(CLEARANCE,values.clearance)
        || !Object.hasOwn(REVIEW,values.review_status)) throw new Error("Choose valid review labels.");
    if (values.door_state==="closed" && values.clearance!=="not_applicable")
      throw new Error("A closed door must use Not applicable for clearance.");
    if (values.door_state==="open" && values.clearance==="not_applicable")
      throw new Error("For an open door, choose Clear, Blocked or Uncertain.");
    if (["unknown","transition"].includes(values.door_state) && ["clear","blocked"].includes(values.clearance))
      throw new Error("Confirm an open door before assigning a clearance label.");
    const notes=String(values.notes ?? "");
    if(notes.length>4000 || notes.includes("\0"))throw new Error("Review notes must contain at most 4,000 characters and no null characters.");
    return {door_state:values.door_state,clearance:values.clearance,review_status:values.review_status,notes,
            expected_revision:record.revision};
  }
  function safeMediaUrl(value, fallback) {
    // Media may only be served by this local dashboard. Never embed imported
    // filesystem paths, external URLs or executable schemes from provenance.
    return typeof value==="string" && /^\/(?:media|thumbs)\/[a-f0-9]{64}(?:\?[^#]*)?$/.test(value) ? value : fallback;
  }
  function safeCaseImageUrl(value) {
    return typeof value==="string" && /^\/api\/models\/[A-Za-z0-9_-]+\/cases\/[A-Za-z0-9_-]+\/\d+\/image$/.test(value) ? value : null;
  }
  function componentTarget(component,cards){
    if(typeof component.model_id!=="string")return null;
    return cards.find(card=>card.model_id===component.model_id && card.status==="selected_component")
      || cards.find(card=>card.model_id===component.model_id) || null;
  }
  const helpers={DOOR,CLEARANCE,REVIEW,QUICK_LABELS,humanize,number,date,imageQuery,reviewPayload,safeMediaUrl,safeCaseImageUrl,componentTarget};
  if(typeof module!=="undefined" && module.exports)module.exports=helpers;
  if(typeof document==="undefined")return;

  const $=id=>document.getElementById(id);
  const state={summary:null,csrf:null,items:[],total:0,offset:0,requestedOffset:0,limit:36,imageSeq:0,detailSeq:0,
               selected:null,dirty:false,saving:false,detailLoading:false,modelsLoaded:false,modelSeq:0,modelCards:[],
               savePromise:null,autosaveTimer:null,quickButtons:[],undo:null,closeRequested:false,
               category:"all",view:"images",trainingBusy:false,trainingLoading:false,trainingTimer:null};
  const spot={data:null,sequence:0,timer:null,pending:new Set(),sending:new Set(),writingSetting:false};
  const CATEGORIES={all:"All images",open_clear:"Open · clear",open_blocked:"Open · blocked",closed:"Closed",uncertain:"Unsure",needs_review:"Needs review",audit_flags:"Audit flags"};
  function inCategory(image,category){
    if(category==="all")return true;
    if(category==="closed")return image.door_state==="closed";
    if(category==="needs_review")return ["unreviewed","needs_review"].includes(image.review_status);
    if(category==="audit_flags")return Boolean(image.audit_reason);
    if(category==="uncertain")return ["unknown","transition"].includes(image.door_state) || (image.door_state==="open" && image.clearance==="uncertain");
    return image.door_state==="open" && image.clearance===(category==="open_clear"?"clear":"blocked");
  }
  const element=(tag,text,classes)=>{const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(classes)node.className=classes;return node;};
  function badge(value,labels=DOOR){return element("span",labels[value] || humanize(value),"badge "+(Object.hasOwn(labels,value)?value:"neutral"));}
  function message(id,text,kind="") {const node=$(id);node.textContent=text || "";node.hidden=!text;if(kind)node.className="notice "+kind;}
  function setConnection(online){$("connection-dot").className="status-dot "+(online?"online":"offline");$("connection-text").textContent=online?"Local desktop connected":"Desktop server unavailable";}
  async function request(path,options={}) {
    const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),20000);
    try {
      const response=await fetch(path,{...options,signal:controller.signal,cache:"no-store",credentials:"same-origin"});
      const body=await response.json();
      if(!response.ok){const error=new Error(body.error || "The local request could not be completed.");error.status=response.status;error.body=body;throw error;}
      setConnection(true);return body;
    } catch(error) {
      if(error.name==="AbortError")throw new Error("The local server took too long to reply. Your unsaved review is still here; try again.");
      if(error instanceof TypeError)setConnection(false);
      throw error;
    } finally {clearTimeout(timer);}
  }
  const post=(path,payload={})=>{
    if(!state.csrf)return Promise.reject(new Error("Reconnect to the desktop server before saving changes."));
    return request(path,{method:"POST",headers:{"Content-Type":"application/json","X-CSRF-Token":state.csrf},body:JSON.stringify(payload)});
  };
  function filters(){return{category:state.category==="all"?"":state.category,door_state:$("filter-door").value,clearance:$("filter-clearance").value,review_status:$("filter-review").value,event_id:$("filter-event").value,q:$("filter-search").value};}
  function renderPiles(){
    $("category-piles").replaceChildren();
    for(const [key,label] of Object.entries(CATEGORIES)){
      const button=element("button",label+" · "+number(state.summary?.categories?.[key] ?? (key==="all"?state.summary?.total_images:0)),"pile "+key);button.type="button";
      button.setAttribute("aria-pressed",String(state.category===key));
      button.addEventListener("click",()=>{state.category=key;for(const id of ["filter-door","filter-clearance","filter-review"])$(id).value="";renderPiles();loadImages();});
      $("category-piles").append(button);
    }
  }
  function applySavedToGrid(saved){
    const index=state.items.findIndex(item=>item.id===saved.id);if(index<0)return;
    const f=filters(),matches=inCategory(saved,state.category) && ["door_state","clearance","review_status"].every(key=>!f[key] || saved[key]===f[key]);
    if(matches)state.items[index]=saved;else{state.items.splice(index,1);state.total=Math.max(0,state.total-1);}
    renderImageGrid();
  }

  async function loadSummary(){
    const summary=await request("/api/summary");state.summary=summary;state.csrf=summary.csrf_token;
    const total=summary.total_images ?? 0,counts=summary.counts || {},review=counts.review_status || {};
    $("metric-total").textContent=number(total);$("library-count").textContent=number(total);
    $("metric-reviewed").textContent=number(review.reviewed || 0);
    $("metric-reviewed-note").textContent=total?Math.round((review.reviewed || 0)/total*100)+"% labeled reviewed · includes assistant":"Includes imported assistant review";
    $("metric-pending").textContent=number((review.unreviewed || 0)+(review.needs_review || 0));
    $("metric-events").textContent=number((summary.events || []).length);
    $("last-index").textContent=summary.last_index_at?"Indexed "+date(summary.last_index_at):"No local scan recorded";
    const selected=$("filter-event").value;$("filter-event").replaceChildren(element("option","All events"));$("filter-event").firstChild.value="";
    for(const item of summary.events || []){const option=element("option",(item.event_id || "Ungrouped")+" · "+number(item.count));option.value=item.event_id || "";$("filter-event").append(option);}
    $("filter-event").value=selected;
    renderPiles();
    return summary;
  }
  function renderImageGrid(){
    const grid=$("image-grid");grid.replaceChildren();state.quickButtons=[];
    for(const image of state.items){
      const wrapper=element("article",undefined,"review-card");
      const card=element("button",undefined,"image-card");card.type="button";
      card.setAttribute("aria-label",`${image.filename || "Recorded image"}; ${DOOR[image.door_state] || "Unknown door"}; ${CLEARANCE[image.clearance] || "Uncertain"}; ${REVIEW[image.review_status] || "Unreviewed"}. Open review.`);
      const photo=element("div",undefined,"thumbnail"),img=element("img");
      img.src=safeMediaUrl(image.thumbnail_url,"/thumbs/"+image.id);img.alt="";img.loading="lazy";img.decoding="async";
      img.addEventListener("error",()=>{img.classList.add("error-image");img.alt="Thumbnail unavailable; open image to inspect.";},{once:true});
      const reviewMark=image.review_status==="reviewed"?(image.reviewed_by==="assistant"?"Assistant reviewed":image.reviewed_by==="user"?"✓ User reviewed":"Reviewed"):REVIEW[image.review_status] || "Unreviewed";
      photo.append(img,element("span",image.audit_reason?"Audit flag":reviewMark,"review-mark"));
      const info=element("div",undefined,"card-info"),badges=element("div",undefined,"card-badges");
      badges.append(badge(image.door_state,DOOR),badge(image.clearance,CLEARANCE));
      info.append(badges,element("div",image.filename || image.id.slice(0,12),"card-name"),element("div",image.event_id || "No event group","card-event"));
      card.append(photo,info);card.addEventListener("click",()=>loadDetail(image.id));wrapper.append(card);
      const actions=element("div",undefined,"quick-card-actions");
      for(const action of QUICK_LABELS){
        const button=element("button",action.label,"quick-label "+action.tone);button.type="button";
        button.setAttribute("aria-label",`Mark ${image.filename || "image"} as ${action.label}`);
        button.setAttribute("aria-pressed",String(image.door_state===action.door_state && image.clearance===action.clearance));
        button.disabled=state.saving;button.addEventListener("click",()=>saveGridLabel(image,action));
        actions.append(button);state.quickButtons.push(button);
      }
      wrapper.append(actions);grid.append(wrapper);
    }
    $("image-empty").hidden=state.total!==0;$("previous-page").disabled=state.offset===0;
    $("next-page").disabled=state.offset+state.items.length>=state.total;
    $("results-count").textContent=number(state.total)+" matching images";
    $("page-label").textContent=state.total?`${number(state.offset+1)}–${number(state.offset+state.items.length)} of ${number(state.total)}`:"No results";
  }
  async function loadImages(offset=0){
    state.requestedOffset=offset;
    const sequence=++state.imageSeq;$("image-loading").hidden=false;$("image-empty").hidden=true;
    $("image-grid").setAttribute("aria-busy","true");message("global-error","");
    try{
      const data=await request(imageQuery(filters(),offset,state.limit));if(sequence!==state.imageSeq)return;
      if(data.total>0 && (data.offset ?? offset)>=data.total)return loadImages(Math.floor((data.total-1)/state.limit)*state.limit);
      state.items=Array.isArray(data.items)?data.items:[];state.total=data.total || 0;state.offset=data.offset ?? offset;renderImageGrid();return true;
    }catch(error){if(sequence===state.imageSeq){message("global-error",error.message);$("results-count").textContent="Could not load this view";}return false;}
    finally{if(sequence===state.imageSeq){$("image-loading").hidden=true;$("image-grid").setAttribute("aria-busy","false");}}
  }
  function reviewValues(){return{door_state:$("review-door").value,clearance:$("review-clearance").value,review_status:$("review-status").value,notes:$("review-notes").value};}
  function enforceClearanceOptions(){
    const door=$("review-door").value,select=$("review-clearance");
    if(door==="closed")select.value="not_applicable";
    else if(door==="open" && select.value==="not_applicable")select.value="uncertain";
    else if(["unknown","transition"].includes(door) && ["clear","blocked"].includes(select.value))select.value="uncertain";
    for(const option of select.options){option.disabled=door==="closed"?option.value!=="not_applicable":door==="open"?option.value==="not_applicable":["clear","blocked"].includes(option.value);}
    $("clearance-help").textContent=door==="closed"?"Closed door: clearance is not applicable. This label does not train open-door clearance.":door==="open"?"Assess the open doorway. If the view does not establish clearance, choose Uncertain.":"Door position is unconfirmed: use Uncertain or Not applicable for clearance.";
  }
  function checkDirty(){
    if(!state.selected || state.detailLoading)return;
    const values=reviewValues();state.dirty=Object.keys(values).some(key=>values[key]!==String(state.selected[key] ?? ""));
    $("discard-review").hidden=!state.dirty;$("save-status").textContent=state.dirty?"Waiting to save…":"Saved locally";
  }
  function setEditorBusy(busy){
    const editorBusy=busy || !state.selected;
    for(const id of ["review-door","review-clearance","review-status","review-notes","discard-review","save-review"])$(id).disabled=editorBusy;
    $("review-form").setAttribute("aria-busy",String(busy));
    for(const button of state.quickButtons)button.disabled=busy;
    for(const button of $("detail-quick-actions").children)button.disabled=editorBusy;
    $("undo-quick-review").disabled=busy;
    $("detail-undo-review").disabled=busy;
    updateDetailSpot(busy);
  }
  function showUndo(before,saved){state.undo={before,revision:saved.revision};$("undo-quick-review").hidden=false;$("detail-undo-review").hidden=false;}
  function assertSaved(image,id){if(!image || image.id!==id || !Number.isInteger(image.revision))throw new Error("The server did not confirm this review. Reload the image before trying again.");}
  async function saveGridLabel(record,action){
    if(state.saving)return;
    state.saving=true;setEditorBusy(true);message("global-error","");
    $("quick-save-status").textContent="Saving "+action.label+"…";
    try{
      const before=await request("/api/images/"+record.id);
      if(before.revision!==record.revision)throw new Error("This image changed in another tab. Open or refresh it before labeling; nothing was overwritten.");
      const payload=reviewPayload(before,{...before,...action}),data=await post("/api/images/"+record.id+"/review",payload);
      assertSaved(data.item,record.id);showUndo(before,data.item);applySavedToGrid(data.item);
      await Promise.allSettled([loadSummary(),loadImages(state.requestedOffset)]);
      $("quick-save-status").textContent="Saved: moved to "+action.label+" · "+record.filename;
    }catch(error){$("quick-save-status").textContent="Label not saved — try again.";message("global-error",error.message);}
    finally{state.saving=false;setEditorBusy(false);}
  }
  async function undoQuickReview(){
    if(state.saving || !state.undo)return;
    if(state.dirty && !(await saveReview()))return;
    const undo=state.undo;state.saving=true;setEditorBusy(true);$("quick-save-status").textContent="Undoing last label…";
    try{
      const data=await post("/api/images/"+undo.before.id+"/review",reviewPayload({...undo.before,revision:undo.revision},undo.before));
      assertSaved(data.item,undo.before.id);state.undo=null;$("undo-quick-review").hidden=true;$("detail-undo-review").hidden=true;
      if($("image-dialog").open && state.selected?.id===undo.before.id)populateDetail(data.item);
      applySavedToGrid(data.item);
      await Promise.allSettled([loadSummary(),loadImages(state.requestedOffset)]);
      $("quick-save-status").textContent="Previous labels restored and saved.";
    }catch(error){$("quick-save-status").textContent="Undo not saved.";message($("image-dialog").open?"detail-error":"global-error",error.message);}
    finally{state.saving=false;setEditorBusy(false);}
  }
  function scheduleAutosave(delay=650){
    checkDirty();clearTimeout(state.autosaveTimer);
    if(state.dirty)state.autosaveTimer=setTimeout(()=>{if(state.dirty)saveReview();},delay);
  }
  function appendDetails(parent,title,value){if(value===undefined || value===null)return;const details=element("details"),pre=element("pre",typeof value==="string"?value:JSON.stringify(value,null,2));details.append(element("summary",title),pre);parent.append(details);}
  function renderProvenance(image){
    const container=$("detail-provenance");container.replaceChildren();
    const imported=[];
    if(image.assistant_reason || image.imported_label)imported.push({source:"Imported annotation",label:image.imported_label,reason:image.assistant_reason,confidence:image.confidence});
    const records=[...imported,...(Array.isArray(image.provenance)?image.provenance:[])];
    if(!records.length)container.append(element("p","No imported annotation recorded.","muted"));
    for(const record of records){
      const box=element("article",undefined,"provenance-item");box.append(element("strong",humanize(record.source || record.kind || "Annotation source")));
      if(record.reason || record.assistant_reason)box.append(element("p",String(record.reason || record.assistant_reason)));
      const label=record.label ?? record.door_state ?? record.clearance;
      if(label!==undefined)box.append(element("p","Imported label: "+(typeof label==="object"?JSON.stringify(label):humanize(label))));
      if(record.confidence!==undefined && record.confidence!==null)box.append(element("p","Confidence: "+String(record.confidence),"muted"));
      const rest=Object.fromEntries(Object.entries(record).filter(([key])=>!["source","kind","reason","assistant_reason","label","confidence"].includes(key)));
      if(Object.keys(rest).length)appendDetails(box,"Provenance details",rest);
      container.append(box);
    }
    $("detail-sources").replaceChildren();
    for(const source of image.sources || [])$("detail-sources").append(element("p",(source.kind?source.kind+" · ":"")+(source.path || source.filename || String(source)),"source-path"));
    if(!image.sources?.length)$("detail-sources").append(element("p","No source paths recorded.","muted"));
    $("detail-history").replaceChildren();
    for(const entry of image.history || []){
      const box=element("div",undefined,"provenance-item");box.append(element("strong",date(entry.updated_at || entry.at || entry.created_at)),element("p",JSON.stringify(entry,null,2)));$("detail-history").append(box);
    }
    if(!image.history?.length)$("detail-history").append(element("p","No saved review history yet.","muted"));
  }
  function populateDetail(image){
    state.selected=image;state.dirty=false;
    message("detail-audit-reason",image.audit_reason,"warning");
    $("detail-title").textContent=image.filename || "Recorded image";
    const media=safeMediaUrl(image.media_url,"/media/"+image.id);$("detail-image").src=media;$("open-original").href=media;
    $("detail-image").alt=`Recorded garage frame: ${DOOR[image.door_state] || "door state unknown"}, ${CLEARANCE[image.clearance] || "clearance uncertain"}.`;
    $("detail-dimensions").textContent=image.width && image.height?`${image.width} × ${image.height} pixels`:"Original image";
    $("detail-event").textContent=image.event_id || "No event group";$("detail-captured").textContent=date(image.captured_at);
    $("detail-reviewer").textContent=image.reviewed_by==="user"?"Reviewed by you":image.reviewed_by==="assistant"?"Assistant annotation":"No reviewer recorded";
    $("review-door").value=image.door_state || "unknown";$("review-clearance").value=image.clearance || "uncertain";
    $("review-status").value=image.review_status || "unreviewed";$("review-notes").value=image.notes || "";
    enforceClearanceOptions();$("discard-review").hidden=true;$("save-status").textContent="";renderProvenance(image);
    const index=state.items.findIndex(item=>item.id===image.id);$("previous-image").disabled=index<=0;$("next-image").disabled=index<0 || index>=state.items.length-1;
  }
  async function loadDetail(id){
    if(state.saving){if(!state.savePromise || !(await state.savePromise))return;}
    if(state.dirty && !(await saveReview()))return;
    const sequence=++state.detailSeq;state.detailLoading=true;setEditorBusy(true);message("detail-error","");
    state.selected=null;state.dirty=false;message("spot-detail-message","");message("detail-audit-reason","");$("spot-copy-text").hidden=true;$("spot-copy-text").value="";$("detail-image").removeAttribute("src");$("detail-image").alt="Loading selected image…";
    if(!$("image-dialog").open)$("image-dialog").showModal();
    $("detail-title").textContent="Loading image…";
    try{
      const image=await request("/api/images/"+encodeURIComponent(id));if(sequence!==state.detailSeq)return;
      populateDetail(image);
    }catch(error){if(sequence===state.detailSeq){$("detail-title").textContent="Image unavailable";message("detail-error",error.message);}}
    finally{if(sequence===state.detailSeq){state.detailLoading=false;setEditorBusy(false);$("save-review").disabled=!state.selected || state.selected.id!==id;}}
  }
  async function closeDetail(event){
    event?.preventDefault?.();state.closeRequested=true;clearTimeout(state.autosaveTimer);
    try{
      if(state.saving){if(!state.savePromise || !(await state.savePromise))return;}
      if(state.dirty && !(await saveReview()))return;
      ++state.detailSeq;state.detailLoading=false;$("image-dialog").close();setEditorBusy(false);
    }finally{state.closeRequested=false;}
  }
  function navigateImage(direction){if(!state.selected)return;const index=state.items.findIndex(image=>image.id===state.selected.id),target=state.items[index+direction];if(target)loadDetail(target.id);}
  function saveReview(event){
    event?.preventDefault();clearTimeout(state.autosaveTimer);
    if(state.saving)return state.savePromise || Promise.resolve(false);
    if(state.detailLoading || !state.selected)return Promise.resolve(false);
    let payload;try{payload=reviewPayload(state.selected,reviewValues());}catch(error){message("detail-error",error.message);return Promise.resolve(false);}
    state.saving=true;setEditorBusy(true);$("save-status").textContent="Saving…";message("detail-error","");
    const id=state.selected.id;
    state.savePromise=(async()=>{try{
      const data=await post("/api/images/"+id+"/review",payload),image=data.item;
      assertSaved(image,id);
      applySavedToGrid(image);
      populateDetail({...state.selected,...image});$("save-status").textContent="Saved locally · revision "+image.revision;
      await Promise.allSettled([loadSummary(),loadImages(state.requestedOffset)]);
      return true;
    }catch(error){
      $("save-status").textContent="Not saved";message("detail-error",error.message);
      if(error.status===409){
        const warning=$("detail-error");warning.append(element("p","Your edits are still in the form. Another review changed this image; load its latest revision before editing again."));
        const reload=element("button","Load latest review (discards these edits)","button secondary");reload.type="button";
        reload.addEventListener("click",()=>{clearTimeout(state.autosaveTimer);state.dirty=false;loadDetail(id);});warning.append(reload);
      }
      return false;
    }finally{state.saving=false;state.savePromise=null;setEditorBusy(false);}})();
    return state.savePromise;
  }
  async function saveDetailLabel(action){
    if(state.saving || state.detailLoading || !state.selected)return;
    clearTimeout(state.autosaveTimer);
    const before={...state.selected,...reviewValues()},index=state.items.findIndex(item=>item.id===before.id),next=state.items[index+1];
    $("review-door").value=action.door_state;$("review-clearance").value=action.clearance;$("review-status").value=action.review_status;
    enforceClearanceOptions();checkDirty();
    if(await saveReview()){
      showUndo(before,state.selected);$("quick-save-status").textContent="Saved: "+action.label+" · "+before.filename;
      if(state.view!=="spot-checks" && $("advance-after-label").checked && !state.closeRequested && $("image-dialog").open){
        let target=next || (!state.items.some(item=>item.id===before.id)?state.items[0]:null);
        if(!target && state.offset+state.items.length<state.total){if(!(await loadImages(state.offset+state.limit)))return;target=state.items[0];}
        if(!$("image-dialog").open || state.closeRequested)return;
        if(target)await loadDetail(target.id);
        else if(!state.items.length){$("image-dialog").close();$("quick-save-status").textContent="Saved. No images remain in this filtered view.";}
      }
    }
  }

  function valueText(value){return typeof value==="object" && value!==null?JSON.stringify(value,null,2):String(value ?? "Not recorded");}
  function definitionList(parent,rows){const dl=element("dl");for(const row of rows){dl.append(element("dt",row.label),element("dd",valueText(row.value)));}parent.append(dl);}
  function bulletList(parent,values){const list=element("ul",undefined,"label-list");for(const value of values || [])list.append(element("li",typeof value==="string"?value:JSON.stringify(value)));parent.append(list);}
  function renderModels(data){
    const cards=Array.isArray(data.items)?data.items:[];state.modelCards=cards;$("model-grid").replaceChildren();$("model-empty").hidden=cards.length>0;
    $("models-context").textContent=(data.note || "Selected artifacts reflect the last verified local deployment report, not a live Pi connection.")
      +(data.last_verified_at?" Deployment verified "+date(data.last_verified_at)+".":"");
    for(const card of cards){
      const box=element("article",undefined,"model-card"),tags=element("div",undefined,"model-tags");
      tags.append(badge(card.role || "Model",{}));
      if(card.id===data.active_model_id)tags.append(element("span","Last verified artifact","badge"));
      if(card.status)tags.append(element("span",humanize(card.status),"badge "+(/fail|disabled|experimental|offline/i.test(card.status)?"warning":"neutral")));
      box.append(tags,element("h3",card.title || card.name || card.id),element("p",card.summary || "Local model artifacts and training reports."));
      const buildName = modelBuildName(card.trained_at);
      if (buildName) box.append(element("p","Model name "+buildName));
      else if (card.trained_at) box.append(element("p","Trained "+date(card.trained_at)));
      const button=element("button","Explore training & results →","text-button");button.type="button";button.addEventListener("click",()=>loadModel(card.id));box.append(button);$("model-grid").append(box);
    }
  }
  function caseTable(cases,scope){
    const wrap=element("div",undefined,"data-table-wrap"),table=element("table",undefined,"data-table");
    const caption=element("caption",scope || "Case-level model outputs. Repeated frames are not independent trials.");table.append(caption);
    const head=element("thead"),header=element("tr");for(const label of ["Image / case","Expected / label","Model result","Details"])header.append(element("th",label));head.append(header);table.append(head);
    const body=element("tbody");
    for(const item of cases){
      // A report checksum also exists for synthetic/noncatalog images. Only
      // the adapter's explicit image_id establishes an annotatable catalog row.
      const row=element("tr"),name=element("td"),id=item.image_id;
      const caseImage=safeCaseImageUrl(item.image_url);
      if(caseImage){
        const link=element("a"),image=element("img");link.href=caseImage;link.target="_blank";link.rel="noopener";
        link.setAttribute("aria-label","Open evaluation frame "+(item.case_id || item.filename || ""));
        image.src=caseImage;image.alt="Evaluation frame";image.loading="lazy";link.append(image);name.append(link,element("br"));
      }
      if(typeof id==="string" && /^[a-f0-9]{64}$/.test(id)){
        const button=element("button",item.case_id || item.filename || id.slice(0,12),"text-button");button.type="button";button.addEventListener("click",()=>loadDetail(id));name.append(button);
      }else name.append(element("span",item.case_id || item.filename || item.id || "Recorded case"));
      const result=item.actual ?? item.predicted_state ?? item.state ?? item.prediction ?? item.result ?? item.assessment;
      const expected=item.expected ?? item.label ?? item.expected_state;
      const details=Object.fromEntries(Object.entries(item).filter(([key])=>!["id","image_id","case_id","filename","actual","predicted_state","state","prediction","assessment","expected","label","expected_state","image_url"].includes(key)));
      const extra=element("td");if(Object.keys(details).length)appendDetails(extra,"Scores & provenance",details);
      row.append(name,element("td",humanize(valueText(expected))),element("td",humanize(valueText(result))),extra);body.append(row);
    }
    table.append(body);wrap.append(table);return wrap;
  }
  function renderModel(detail){
    const container=$("model-detail");container.replaceChildren();container.hidden=false;
    const heading=element("div",undefined,"section-heading");heading.append(element("h2",detail.title || detail.id));const close=element("button","Close details","text-button");close.type="button";close.addEventListener("click",()=>{container.hidden=true;});heading.append(close);container.append(heading);
    if(detail.summary)container.append(element("p",detail.summary,"muted"));
    const buildName = modelBuildName(detail.trained_at);
    const rows = [
      {label:"Artifact role",value:detail.role}, {label:"Status",value:detail.status},
      {label:"Model name",value:buildName}, {label:"Model identifier",value:detail.model_id},
      {label:"Trained",value:!buildName && detail.trained_at ? date(detail.trained_at) : null}
    ];
    definitionList(container,rows.filter(row=>row.value!=null));
    if(detail.components?.length){
      container.append(element("h3","Independent stages in this bundle"),element("p","Door position is checked first. Clearance is considered only for a fresh, confidently open view; a closed or unconfirmed door never becomes an open-door clear decision.","muted"));
      const components=element("div",undefined,"model-components");
      for(const component of detail.components){
        const target=componentTarget(component,state.modelCards),door=/door/i.test(component.name || "");
        const card=element("section",undefined,"component-card");
        card.append(element("span",door?"STAGE 1 · DOOR POSITION":"STAGE 2 · CLEARANCE","eyebrow"),element("h3",target?.title || component.name || "Model component"));
        card.append(element("p",target?.summary || (door?"Recognizes door position independently of obstacle clearance.":"Assesses the open doorway; an unconfirmed result does not establish clearance."),"muted"));
        definitionList(card,[{label:"Model name",value:modelBuildName(target?.trained_at)},{label:"Model identifier",value:component.model_id},{label:"Features",value:component.features},
                             {label:"Thresholds",value:component.thresholds}].filter(row=>row.value!=null));
        if(target){const button=element("button","Open "+(door?"door-position":"clearance")+" report →","text-button");button.type="button";button.addEventListener("click",()=>loadModel(target.id));card.append(button);}
        else card.append(element("p","No separate component report is indexed.","muted"));
        components.append(card);
      }
      container.append(components);
    }
    container.append(element("h3","Training & split integrity"));
    if(detail.training && Object.keys(detail.training).length){
      const primary=[],remaining={};for(const [key,value] of Object.entries(detail.training)){
        if(["string","number","boolean"].includes(typeof value))primary.push({label:humanize(key),value});else remaining[key]=value;
      }definitionList(container,primary);if(Object.keys(remaining).length)appendDetails(container,"Training manifests, events & source provenance",remaining);
    }else container.append(element("p","Training details are not recorded for this artifact.","muted"));
    if(detail.parameters?.length){container.append(element("h3","Parameters & decision thresholds"));definitionList(container,detail.parameters);}
    container.append(element("h3","Evaluation evidence"));
    const caution=element("div","Training-fit scores describe images already used by a model. Development checks include previously inspected cases. Neither is an independent new-event safety test.","notice warning");container.append(caution);
    if(!detail.evaluations?.length)container.append(element("p","No evaluation report is available for this artifact.","muted"));
    for(const evaluation of detail.evaluations || []){
      const section=element("section");section.append(element("h3",evaluation.name || evaluation.id || "Evaluation"));
      const category=element("span",humanize(evaluation.kind || "Evidence category not recorded"),"badge neutral");section.append(category);
      if(evaluation.scope)section.append(element("p",evaluation.scope,"muted"));
      definitionList(section,(evaluation.metrics || []).map(metric=>({label:metric.label,value:valueText(metric.value)+(metric.description?" — "+metric.description:"")})));
      if(evaluation.cases?.length){const details=element("details"),summary=element("summary",number(evaluation.cases.length)+" case-level results");details.append(summary,caseTable(evaluation.cases,evaluation.scope));section.append(details);}container.append(section);
    }
    container.append(element("h3","Known limitations"));if(detail.limitations?.length)bulletList(container,detail.limitations);else container.append(element("p","No limitations were included in this report. That does not establish reliability.","muted"));
    if(detail.artifacts?.length){const artifacts=detail.artifacts.map(item=>({name:item.name,path:item.path_relative,sha256:item.sha256,bytes:item.bytes}));appendDetails(container,"Artifact files & checksums",artifacts);}
    container.scrollIntoView({behavior:"smooth",block:"start"});
  }
  async function loadModels(){
    $("model-loading").hidden=false;message("global-error","");
    try{const data=await request("/api/models");renderModels(data);state.modelsLoaded=true;}
    catch(error){message("global-error",error.message);}finally{$("model-loading").hidden=true;}
  }
  async function loadModel(id){
    const sequence=++state.modelSeq;message("global-error","");$("model-loading").hidden=false;
    try{const detail=await request("/api/models/"+encodeURIComponent(id));if(sequence===state.modelSeq)renderModel(detail);}
    catch(error){if(sequence===state.modelSeq)message("global-error",error.message);}finally{if(sequence===state.modelSeq)$("model-loading").hidden=true;}
  }
  const sendSpotLabel="Send photo to 2 OpenAI models";
  const spotStates={open_clear:"Open · clear",open_blocked:"Open · blocked",closed:"Closed",unknown:"Unsure",unsure:"Unsure",uncertain:"Unsure"};
  const activeCheck=check=>check.status==="queued" || check.status==="running";
  const photoId=id=>typeof id==="string" && /^[a-f0-9]{64}$/.test(id);
  const lookupCheck=id=>spot.data?.checks.find(item=>item.id===id);
  const spotTime=at=>modelBuildName(at) || date(at);
  const providerHelp="OpenAI photo review is offline. Set OPENAI_API_KEY for the desktop review server and restart it, or copy a request from an image to your garage project chat.";
  function updateDetailSpot(busy=false){
    const id=state.selected?.id,check=lookupCheck(id),button=$("detail-spot");
    const inspect=check && check.status!=="failed",unavailable=spot.data && !spot.data.available;
    $("detail-copy-spot").disabled=busy || state.detailLoading || !photoId(id);
    button.disabled=$("detail-copy-spot").disabled || state.saving || !spot.data || (unavailable && !inspect) || spot.sending.has(id);
    button.textContent=inspect?"View this spot check":sendSpotLabel;
    $("spot-detail-provider").textContent=unavailable?providerHelp:"";$("spot-detail-provider").hidden=!unavailable;
  }
  async function copySpotRequest(){
    const id=state.selected?.id;if(!photoId(id))return;
    const text="In the garage-door-lock project, independently review photo "+id+" with two vision models. Compare their answers to the recorded Pi state and ask me before changing a label or training.";
    if(window.navigator?.clipboard?.writeText){
      try{
        await window.navigator.clipboard.writeText(text);
        if(state.selected?.id===id)message("spot-detail-message","Review request copied. Paste it into your garage project chat.","success");
        return;
      }catch{/* The local HTTP page or browser may require manual copying. */}
    }
    if(state.selected?.id!==id)return;
    const box=$("spot-copy-text");box.value=text;box.hidden=false;box.focus();box.select();
    message("spot-detail-message","Select and copy the request below the buttons, then paste it into your garage project chat.");
  }
  function spotButton(label,onclick,classes="button secondary"){
    const button=element("button",label,classes);button.type="button";
    button.addEventListener("click",()=>{if(!button.disabled)return onclick(button);});
    return button;
  }
  function spotCard(item){
    const card=element("article",undefined,"spot-card"),body=element("div",undefined,"spot-body");
    const preview=spotButton("",()=>loadDetail(item.id),"spot-preview");
    preview.setAttribute("aria-label","Review photo from "+spotTime(item.captured_at));
    const image=element("img");image.alt="";image.loading="lazy";image.src="/thumbs/"+item.id;preview.append(image);
    body.append(element("h4",spotTime(item.captured_at)),element("p","Pi at capture · "+(spotStates[item.reported_state] || "Unavailable")));
    if(item.event_id)body.append(element("p",item.event_id,"field-help"));
    if(item.source==="import")body.append(element("p","Sampled on import","field-help"));
    card.append(preview,body);
    return {card,body};
  }
  function spotResult(check){
    const {card,body}=spotCard(check),actions=element("div",undefined,"spot-actions");
    card.id="spot-result-"+check.id;card.tabIndex=-1;
    const labels={queued:"Queued",running:"Reviewing photo…",failed:"Check failed"};
    const verdict=labels[check.status] || (check.verdict==="review"?"Needs your review":"Both reviewers agree with the Pi");
    body.append(element("strong",check.dismissed?"Dismissed · "+verdict:verdict,"spot-verdict"));
    for(const opinion of check.opinions || []){
      const line=element("div",undefined,"spot-opinion");
      line.append(element("strong",opinion.model),element("span",spotStates[opinion.state] || humanize(opinion.state)),element("p",opinion.reason));
      body.append(line);
    }
    if(check.error)body.append(element("p",check.error,"spot-error"));
    actions.append(spotButton("Review / correct label",()=>loadDetail(check.id)));
    if(check.status==="failed"){
      const retry=spotButton(sendSpotLabel,button=>sendSpot(check.id,button));
      retry.setAttribute("aria-describedby","spot-disclosure");retry.disabled=!spot.data.available;actions.append(retry);
    }
    if(check.status==="complete" && check.verdict==="review" && !check.dismissed){
      body.append(element("p","Finished reviewing? Queue retraining with your saved labels, or dismiss this check.","field-help"));
      actions.append(spotButton("Queue retraining",button=>spotAction(button,"/api/training/requests",{kind:"retrain"},"Retraining request queued with your saved labels.")));
      actions.append(spotButton("Dismiss check",button=>spotAction(button,"/api/spot-checks/"+check.id+"/dismiss",{},"Check dismissed."),"text-button"));
    }
    body.append(actions);return card;
  }
  function fillSpotList(id,items,render,emptyText){
    $(id).replaceChildren(...(items.length?items.map(render):[element("p",emptyText,"spot-empty")]));
  }
  function renderSpots(data){
    const inbox=data.checks.filter(check=>check.status==="complete" && check.verdict==="review" && !check.dismissed);
    $("spot-count").textContent=String(inbox.length);$("spot-count").hidden=!inbox.length;
    $("spot-checks-tab").setAttribute("aria-label","Spot checks, "+inbox.length+" needing review");
    $("spot-models").textContent=data.models.length?"Reviewers · "+data.models.join(" and "):"";
    message("spot-provider",data.available?"":providerHelp);
    if(!spot.writingSetting)$("spot-sampling").checked=data.sample_on_import===true;
    $("spot-sampling").disabled=spot.writingSetting || (!data.available && !data.sample_on_import);
    fillSpotList("spot-inbox",inbox,spotResult,"No spot checks need your review.");
    fillSpotList("spot-other",data.checks.filter(check=>!inbox.includes(check)),spotResult,"No other spot checks.");
    fillSpotList("spot-candidates",data.candidates.filter(item=>!lookupCheck(item.id)),item=>{
      const {card,body}=spotCard(item),button=spotButton(sendSpotLabel,control=>sendSpot(item.id,control));
      button.setAttribute("aria-describedby","spot-disclosure");button.disabled=!data.available || spot.sending.has(item.id);
      const actions=element("div",undefined,"spot-actions");actions.append(button,spotButton("Review photo",()=>loadDetail(item.id),"text-button"));body.append(actions);return card;
    },"No unchecked open-door captures are available. You can also choose a photo from Images.");
    updateDetailSpot();
  }
  function scheduleSpotRefresh(){
    clearTimeout(spot.timer);
    if(document.hidden || !spot.pending.size)return;
    spot.timer=setTimeout(loadSpotChecks,3500);spot.timer.unref?.();
  }
  async function loadSpotChecks(){
    const sequence=++spot.sequence;clearTimeout(spot.timer);
    try{
      const response=await request("/api/spot-checks");if(sequence!==spot.sequence)return;
      const data={...response,models:response.models || [],checks:(response.checks || []).filter(item=>photoId(item.id)),
        candidates:(response.candidates || []).filter(item=>photoId(item.id))};
      const finished=data.checks.filter(check=>spot.pending.has(check.id) && !activeCheck(check));
      spot.pending=new Set(data.checks.filter(activeCheck).map(check=>check.id));
      const changed=JSON.stringify(data)!==JSON.stringify(spot.data);
      spot.data=data;if(changed)renderSpots(data);
      message("spot-load-error","");
      if(finished.length){
        const review=finished.filter(check=>check.verdict==="review").length,failed=finished.filter(check=>check.status==="failed").length;
        const text=finished.length+" spot check"+(finished.length===1?"":"s")+" finished. "+(review?review+(review===1?" needs":" need")+" your review. ":"")+(failed?failed+" failed.":"");
        $("spot-notice-text").textContent=text.trim();$("spot-notice").hidden=false;
        if($("image-dialog").open && finished.some(check=>check.id===state.selected?.id))message("spot-detail-message","Spot check finished. View this spot check to read the results.");
      }
    }catch(error){if(sequence===spot.sequence)message("spot-load-error","Could not refresh spot checks. "+error.message,"error");}
    finally{if(sequence===spot.sequence)scheduleSpotRefresh();}
  }
  async function sendSpot(id,button){
    if(!spot.data?.available || !photoId(id) || spot.sending.has(id))return;
    spot.sending.add(id);button.disabled=true;
    const inDialog=$("image-dialog").open && state.selected?.id===id;
    const status=inDialog?"spot-detail-message":"spot-message";
    try{
      await post("/api/spot-checks",{image_id:id});spot.pending.add(id);
      message(status,"Spot check requested. Results will appear in Spot checks.","success");await loadSpotChecks();
    }catch(error){message(status,"Could not request the spot check. "+error.message,"error");}
    finally{spot.sending.delete(id);button.disabled=false;updateDetailSpot();}
  }
  async function spotAction(button,path,payload,success){
    button.disabled=true;
    try{await post(path,payload);message("spot-message",success,"success");await loadSpotChecks();}
    catch(error){message("spot-message","Request was not saved. "+error.message,"error");}
    finally{button.disabled=false;}
  }
  async function setSpotSampling(){
    const input=$("spot-sampling");if(spot.writingSetting || !spot.data)return;
    spot.writingSetting=true;input.disabled=true;
    try{
      const response=await post("/api/spot-checks/settings",{sample_on_import:input.checked});
      input.checked=response.sample_on_import===true;spot.data.sample_on_import=input.checked;
      message("spot-message",input.checked?"Sampling enabled for future imports.":"Sampling turned off.","success");
    }catch(error){input.checked=spot.data.sample_on_import===true;message("spot-message","Sampling setting was not saved. "+error.message,"error");}
    finally{spot.writingSetting=false;input.disabled=!spot.data.available && !spot.data.sample_on_import;}
  }
  function selectTab(name){
    state.view=name;
    for(const view of ["images","spot-checks","models","training"]){const active=name===view;$(view+"-view").hidden=!active;$(view+"-tab").classList.toggle("active",active);if(active)$(view+"-tab").setAttribute("aria-current","page");else $(view+"-tab").removeAttribute("aria-current");}
    if(window.history && window.location && (name==="spot-checks" || window.location.hash==="#spot-checks")){
      window.history.replaceState(null,"",window.location.pathname+window.location.search+(name==="spot-checks"?"#spot-checks":""));
    }
    clearTimeout(state.trainingTimer);
    if(name==="models" && !state.modelsLoaded)loadModels();
    if(name==="training")loadTraining();
    if(name==="spot-checks")return loadSpotChecks();
  }

  async function loadTraining(){
    if(state.trainingLoading)return;state.trainingLoading=true;clearTimeout(state.trainingTimer);
    try{
      const data=await request("/api/training"),schedule=data.schedule || {};
      $("schedule-current").textContent=schedule.available?(schedule.enabled?`${schedule.cadence} at ${schedule.time || "the configured time"} · Pacific · applied`:"Nightly training is paused · applied"):"Applied schedule is unavailable. Refresh after Codex reconnects.";
      if(!state.scheduleDraft){$("schedule-time").value=schedule.time || "02:00";$("schedule-enabled").checked=!!schedule.enabled;}
      $("training-worker").textContent="After queuing a run, ask Codex in the garage project chat to process it."+(data.last_checked?" Last checked "+date(data.last_checked)+".":"");
      $("training-jobs").replaceChildren();
      if(!data.jobs?.length)$("training-jobs").append(element("p","No requests yet. Your saved corrections are ready for the next training run.","empty-state"));
      for(const job of data.jobs || []){
        const row=element("article",undefined,"training-job"),info=element("div");
        info.append(element("strong",job.kind==="retrain"?"Train with latest reviews":`Schedule: ${job.payload.enabled?job.payload.time+" Pacific daily":"pause nightly training"}`),element("p",humanize(job.status)+(job.phase?" · "+humanize(job.phase):"")+" · "+date(job.updated_at),"muted"));
        if(job.message)info.append(element("p",job.message));row.append(info);
        if(job.status==="queued"){const cancel=element("button","Cancel","text-button");cancel.type="button";cancel.addEventListener("click",()=>trainingAction("/api/training/requests/"+job.id+"/cancel",{},"Request cancelled."));row.append(cancel);}
        $("training-jobs").append(row);
      }
    }catch(error){message("training-message",error.message,"error");}
    finally{state.trainingLoading=false;scheduleTrainingRefresh();}
  }
  function scheduleTrainingRefresh(){
    clearTimeout(state.trainingTimer);if(state.view!=="training")return;
    state.trainingTimer=setTimeout(()=>{if(!document.hidden)loadTraining();else scheduleTrainingRefresh();},5000);
    state.trainingTimer.unref?.();
  }
  async function trainingAction(path,payload,success){
    if(state.trainingBusy)return;state.trainingBusy=true;$("queue-training").disabled=true;$("queue-schedule").disabled=true;
    try{await post(path,payload);message("training-message",success,"success");await loadTraining();}
    catch(error){message("training-message","Request not saved: "+error.message,"error");}
    finally{state.trainingBusy=false;$("queue-training").disabled=false;$("queue-schedule").disabled=false;}
  }

  $("images-tab").addEventListener("click",()=>selectTab("images"));$("models-tab").addEventListener("click",()=>selectTab("models"));
  $("training-tab").addEventListener("click",()=>selectTab("training"));
  $("spot-checks-tab").addEventListener("click",()=>selectTab("spot-checks"));
  $("spot-refresh").addEventListener("click",loadSpotChecks);
  $("detail-copy-spot").addEventListener("click",copySpotRequest);
  $("spot-sampling").addEventListener("change",setSpotSampling);
  $("spot-notice-open").addEventListener("click",()=>{selectTab("spot-checks");$("spot-title").scrollIntoView({block:"center"});});
  $("spot-notice-close").addEventListener("click",()=>{$("spot-notice").hidden=true;});
  $("detail-spot").addEventListener("click",async()=>{
    const id=state.selected?.id;if(!photoId(id) || $("detail-spot").disabled)return;
    const check=lookupCheck(id);
    if(!check || check.status==="failed"){await sendSpot(id,$("detail-spot"));return;}
    await closeDetail();if($("image-dialog").open)return;
    await selectTab("spot-checks");
    const card=document.getElementById("spot-result-"+id);card?.focus();card?.scrollIntoView({block:"center"});
  });
  document.addEventListener("visibilitychange",()=>{
    if(document.hidden)clearTimeout(spot.timer);
    else if(spot.pending.size || state.view==="spot-checks")loadSpotChecks();
  });
  $("refresh-training").addEventListener("click",loadTraining);
  $("queue-training").addEventListener("click",()=>trainingAction("/api/training/requests",{kind:"retrain"},"Training queued for Codex. It has not started yet."));
  for(const id of ["schedule-time","schedule-enabled"])for(const event of ["input","change"])$(id).addEventListener(event,()=>{state.scheduleDraft=true;});
  $("schedule-form").addEventListener("submit",event=>{event.preventDefault();trainingAction("/api/training/requests",{kind:"schedule",time:$("schedule-time").value,enabled:$("schedule-enabled").checked},"Schedule change queued. The applied schedule stays in effect until Codex processes it.");});
  $("filter-form").addEventListener("submit",event=>{event.preventDefault();loadImages();});
  for(const id of ["filter-door","filter-clearance","filter-review","filter-event"])$(id).addEventListener("change",()=>{state.category="all";renderPiles();loadImages();});
  let searchTimer;$("filter-search").addEventListener("input",()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>loadImages(),250);});
  $("clear-filters").addEventListener("click",()=>{state.category="all";renderPiles();for(const id of ["filter-door","filter-clearance","filter-review","filter-event","filter-search"])$(id).value="";loadImages();});
  $("previous-page").addEventListener("click",()=>loadImages(Math.max(0,state.offset-state.limit)));
  $("next-page").addEventListener("click",()=>loadImages(state.offset+state.limit));
  $("review-door").addEventListener("change",()=>{enforceClearanceOptions();scheduleAutosave(0);});
  for(const id of ["review-clearance","review-status"])$(id).addEventListener("change",()=>scheduleAutosave(0));
  $("review-notes").addEventListener("input",()=>scheduleAutosave());
  $("review-form").addEventListener("input",checkDirty);$("review-form").addEventListener("change",checkDirty);$("review-form").addEventListener("submit",saveReview);
  $("discard-review").addEventListener("click",()=>{clearTimeout(state.autosaveTimer);if(state.selected){message("detail-error","");populateDetail(state.selected);}});
  for(const [index,action] of QUICK_LABELS.entries()){
    const button=element("button",(index+1)+"  "+action.label,"quick-label "+action.tone);button.type="button";
    button.addEventListener("click",()=>saveDetailLabel(action));$("detail-quick-actions").append(button);
  }
  $("undo-quick-review").addEventListener("click",undoQuickReview);
  $("detail-undo-review").addEventListener("click",undoQuickReview);
  $("close-detail").addEventListener("click",closeDetail);$("image-dialog").addEventListener("cancel",closeDetail);
  $("previous-image").addEventListener("click",()=>navigateImage(-1));$("next-image").addEventListener("click",()=>navigateImage(1));
  $("refresh-models").addEventListener("click",()=>loadModels());
  $("reindex-button").addEventListener("click",async()=>{
    const button=$("reindex-button");button.disabled=true;button.textContent="Scanning local files…";message("global-error","");
    try{const result=await post("/api/reindex");message("global-message",`Local scan complete. ${number(result.added ?? 0)} new images; ${number(result.total_images ?? 0)} indexed in total. Existing reviews preserved.`);if(result.spot_check_warning)message("global-error",result.spot_check_warning,"error");await Promise.all([loadSummary(),loadImages(),loadSpotChecks()]);state.modelsLoaded=false;}
    catch(error){message("global-error",error.message);}finally{button.disabled=false;button.textContent="Scan local files";}
  });
  $("export-button").addEventListener("click",()=>{const link=element("a");link.href="/api/export?format=jsonl&reviewed_only=true";link.download="garage-reviewed-labels.jsonl";document.body.append(link);link.click();link.remove();message("global-message","Export requested: labels marked Reviewed, including imported assistant reviews, in JSONL format. Original images stay on this computer.");});
  document.addEventListener("keydown",event=>{
    if(!$("image-dialog").open)return;
    if((event.ctrlKey || event.metaKey) && event.key.toLowerCase()==="s"){event.preventDefault();saveReview();}
    if(event.altKey && ["ArrowLeft","ArrowRight"].includes(event.key)){event.preventDefault();navigateImage(event.key==="ArrowLeft"?-1:1);}
    if(!event.ctrlKey && !event.metaKey && !event.altKey && !event.repeat && !["INPUT","TEXTAREA","SELECT"].includes(event.target?.tagName) && /^[1-4]$/.test(event.key)){
      event.preventDefault();saveDetailLabel(QUICK_LABELS[Number(event.key)-1]);
    }
  });
  if(typeof window!=="undefined")window.addEventListener("beforeunload",event=>{
    if(state.dirty || state.saving){event.preventDefault();event.returnValue="";}
  });
  const landing = new URLSearchParams(window.location?.search || "");
  if(landing.get("category")==="audit_flags")state.category="audit_flags";
  loadSummary().then(async()=>{
    await Promise.all([loadImages(),window.location?.hash==="#spot-checks"?selectTab("spot-checks"):loadSpotChecks()]);
    const directImage=landing.get("image");
    if(photoId(directImage) && state.view==="images")await loadDetail(directImage);
  }).catch(error=>{message("global-error",error.message+" Refresh this page to reconnect.");$("image-loading").hidden=true;});
})();
