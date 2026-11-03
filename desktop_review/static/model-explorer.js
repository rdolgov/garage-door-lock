/* Private recorded-model explainer. No network requests, inference or controls. */
(function () {
  'use strict';
  function decide(v, d) {
    const t = d.thresholds;
    if (![v.open, v.distance, v.fusion, v.guard, v.age].every(Number.isFinite) || !v.valid)
      return {state:'unknown', reason:'Image quality or calibrated camera geometry is unsupported.', skipped:true};
    const candidate = v.open >= .5 ? 'open' : 'closed';
    if (v.distance > d.door.max_reference_rms_by_class[candidate])
      return {state:'unknown', reason:'The door crop is too far from candidate-class references.', skipped:true};
    if (Math.max(v.open, 1-v.open) < d.door.min_confidence)
      return {state:'unknown', reason:'Door position has not passed the confidence gate.', skipped:true};
    if (candidate === 'closed') return {state:'closed', reason:'Confirmed Closed. The clearance model is skipped.', skipped:true};
    let score = Math.min(1, Math.max(v.fusion/t.fusion*.5, v.guard/t.veto*.5));
    if (v.guard >= t.veto) score = Math.max(score,t.blocked_min);
    const state = score <= t.clear_max ? 'open_clear' : score >= t.blocked_min ? 'open_blocked' : 'unknown';
    return {state, score, skipped:false, reason:state === 'open_clear' ? 'Both evidence checks accept Clear for this frame.' :
      state === 'open_blocked' ? (v.guard >= t.veto ? 'The edge/grayscale veto withdraws Clear.' : 'The fusion forest has enough blocked evidence.') : 'The normalized score lies in the tiny unconfirmed interval.'};
  }
  function observe(raw, age, count, policy) {
    if (age > policy.max_frame_age_seconds || age < -.5 || !Number.isFinite(age))
      return {state:'unknown', count:0, reason:'The frame is stale. Wait for a fresh observation.'};
    if (raw.state === 'unknown' && !raw.skipped)
      return {state:'open_blocked', count:0, reason:'Door is confirmed Open, but clearance is unconfirmed. Live policy warns Blocked.'};
    if (raw.state !== 'open_clear') return {state:raw.state, count:0, reason:raw.reason};
    const next = Math.min(count+1,policy.clear_samples);
    return {state:next >= policy.clear_samples ? 'open_clear' : 'unknown', count:next,
      reason:next >= policy.clear_samples ? 'Three accepted fresh observations confirm Clear.' : 'Confirming a clear doorway with fresh frames.'};
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {decide,observe};
  if (typeof document === 'undefined') return;
  function boot() {
    const D = JSON.parse(document.getElementById('model-data').textContent);
    const $ = id => document.getElementById(id);
    const all = selector => Array.from(document.querySelectorAll(selector));
    const esc = value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const fmt = (v,places=3) => Number.isFinite(v) ? v.toFixed(places) : 'unavailable';
    const names = {closed:'Closed',open_clear:'Open · clear',open_blocked:'Open · blocked',unknown:'Unknown'};
    const stateClass = state => ({open_clear:'clear',open_blocked:'blocked',closed:'closed',unknown:'unknown'}[state] || 'unknown');
    if ($('snapshot-version')) $('snapshot-version').textContent='DEPLOYED '+(D.display_version || 'MODEL')+' · RECORDED SNAPSHOT';
    const shape = v => v.join(' × ');
    let exampleIndex=1, layerIndex=0, cropIndex=0, overlay='cnn', stage='cnn', count=0, guide=null;
    const sample = () => D.examples[exampleIndex];
    function switchTab(name) {
      all('[data-tab]').forEach(b => b.setAttribute('aria-selected',String(b.dataset.tab === name)));
      ['guide','pipeline','layers','lab'].forEach(v => { $('view-'+v).hidden=v !== name; });
    }
    all('[data-tab]').forEach(b => b.addEventListener('click', () => switchTab(b.dataset.tab)));
    // Tabs remain keyboard-accessible, with arrow keys moving focus and selection.
    all('[data-tab]').forEach((b,i,buttons) => b.addEventListener('keydown',e => {
      if (!['ArrowLeft','ArrowRight','Home','End'].includes(e.key)) return;
      e.preventDefault();const n=e.key==='Home'?0:e.key==='End'?buttons.length-1:(i+(e.key==='ArrowRight'?1:buttons.length-1))%buttons.length;
      buttons[n].focus();switchTab(buttons[n].dataset.tab);
    }));
    function overlayView() {
      const svgNS='http://www.w3.org/2000/svg', g=$('roi-overlay');g.replaceChildren();
      const list = overlay === 'cnn' ? D.cnn.rois.map((r,i) => ({box:r,name:['Full','Doorway','Hatch'][i]})) :
        overlay === 'door' ? [{box:D.door.roi.map((v,i) => Math.round(v*(i%2?1280:720))),name:'Door position'}] :
        D.edges.map(r => ({box:r.roi,name:r.name}));
      list.forEach((r,i) => {
        const [x,y,x1,y1]=r.box, color=['#5df0ce','#ffc857','#d9a8ff'][i%3];
        const rect=document.createElementNS(svgNS,'rect');
        Object.entries({x:x+3,y:y+3,width:x1-x-6,height:y1-y-6,fill:'none',stroke:color,'stroke-width':5}).forEach(([k,v]) => rect.setAttribute(k,String(v)));
        g.append(rect);const text=document.createElementNS(svgNS,'text');
        Object.entries({x:x+14,y:y+35,fill:color,'font-size':25,'font-family':'sans-serif','font-weight':700,stroke:'#151b20','stroke-width':5,'paint-order':'stroke'}).forEach(([k,v])=>text.setAttribute(k,String(v)));
        text.textContent=r.name;g.append(text);
      });
      $('roi-caption').textContent=overlay==='cnn'?'Three overlapping views share one neural encoder.':overlay==='door'?'Only this fixed upper-left crop decides Open versus Closed.':'Three fixed regions preserve detailed edges and grayscale structure.';
      all('[data-overlay]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.overlay===overlay)));
    }
    all('[data-overlay]').forEach(b=>b.addEventListener('click',()=>{overlay=b.dataset.overlay;overlayView();}));
    const explanations={
      input:['Start with one fixed view.','The NexiGo supplies a 1280 × 720 frame. Rotation makes a 720 × 1280 portrait JPEG. The dimensions, rotation and camera position must match calibration. The three CNN inputs are crops of this same frame, not three moments in time.'],
      door:['425 measurements, one door estimate.','The 10 × 15 grayscale crop is normalized using its 5th and 95th percentiles. Its 150 pixel values, 135 horizontal differences and 140 vertical differences become 425 standardized features. Logistic regression computes sigmoid(weighted sum + bias), estimating P(Open). This head has no CNN.'],
      gate:['Do we trust the door position?','The candidate is Open when P(Open) ≥ 0.5. Confidence must reach 0.95, and RMS distance to the nearest candidate-class reference must pass its class limit. Uniform or unfamiliar views become Unknown. Confirmed Closed skips clearance; confirmed Open continues.'],
      cnn:['Learned visual responses, not an object list.','Three RGB views are letterboxed to 192 × 320 and normalized by ImageNet channel mean and standard deviation. A shared MobileNetV3-Small encoder transforms each view into 576 channels on a 10 × 6 grid. Blocks 0–8 retain pretrained weights; blocks 9–12 were fine-tuned on garage examples.'],
      pool:['Keep some information about where.','Each 10 × 6 feature map is split into four quadrants. Mean and maximum are taken per channel in each quadrant: 4 × 2 × 576 = 4,608 values per crop, or 13,824 across three crops. This keeps coarse position; it does not reconstruct physical depth.'],
      edges:['A parallel path for local detail.','The closing band, floor and hatch crops are normalized, then represented by HOG (histograms of gradient orientations) and coarse gray cells. Together they produce 5,292 edge features + 784 gray values = 6,076. These are hand-designed measurements, not learned convolution filters.'],
      fusion:['Trees turn the descriptors into evidence.','The 13,824 neural values join 6,076 detail values. Each of 128 ExtraTrees classifiers follows feature-threshold branches through the standardized 19,900-value vector. The final blocked-evidence value is the average of the leaves’ blocked proportions. The original ImageNet classifier and temporary neural training classifier are removed.'],
      veto:['A second forest can withdraw Clear.','A separate 128-tree model reads only the 6,076 edge/grayscale features. Its evidence at or above 0.300000 forces Blocked. The fusion threshold is 0.689489. These are two related models using overlapping evidence, not independent confirmations or calibrated safety probabilities.'],
      policy:['A fresh Clear must persist.','The runtime rejects frames older than three seconds, including inference time. It requires three accepted fresh Clear observations before showing Clear. Blocked warns immediately; Closed, Blocked and Unknown reset the Clear count. This installation provides status and sound; it is not connected to the door’s controls.']
    };
    function inspectStage() {
      const [title,body]=explanations[stage];
      all('[data-stage]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.stage===stage)));
      $('stage-inspector').innerHTML='<span class="eyebrow">SELECTED STAGE</span><h3>'+esc(title)+'</h3><p>'+esc(body)+'</p><button type="button" id="read-guide-stage">Read the expanded explanation →</button>'+(stage==='cnn'?'<button type="button" id="open-cnn">Explore all 13 encoder stages →</button>':'');
      const jump=$('open-cnn');if(jump)jump.addEventListener('click',()=>switchTab('layers'));
      $('read-guide-stage').addEventListener('click',()=>{switchTab('guide');guide.showChapter({input:1,door:2,gate:2,cnn:4,pool:5,edges:5,fusion:6,veto:6,policy:6}[stage]);});
    }
    all('[data-stage]').forEach(b=>b.addEventListener('click',()=>{stage=b.dataset.stage;inspectStage();}));
    function renderLayer() {
      const s=sample(), l=D.cnn.layers[layerIndex], active=Boolean(s.prediction.clearance_evaluated);
      $('skipped-cnn').hidden=active;
      $('cnn-content').classList.toggle('is-skipped',!active && !$('counterfactual').checked);
      $('layer-position').textContent='Stage '+String(layerIndex+1).padStart(2,'0')+' / 13';
      $('layer-name').textContent=l.name;
      $('layer-shape').textContent=shape(l.input)+'  →  '+shape(l.output);
      $('layer-description').textContent=l.parameters.toLocaleString()+' encoder parameters. '+(l.fine_tuned?'Fine-tuned on garage images.':'Frozen pretrained ImageNet weights.')+' The leading 3 is the number of image crops; '+l.output[1]+' is the output channel count, followed by spatial height and width.';
      $('layer-reading').innerHTML='<h3>Read this stage in plain English</h3><p>'+(layerIndex===0?'This is the first transformation of the red, green and blue image channels. A bank of learned 3 × 3 filters looks at local neighborhoods and produces 16 response maps. Moving the filters with stride 2 reduces 320 rows to 160 and 192 columns to 96.':layerIndex===12?'This 1 × 1 convolution mixes the 96 incoming channel values at each grid position to produce 576 output channels. It does not make the grid finer: it stays 10 rows by 6 columns. These 576 maps feed spatial pooling rather than an ImageNet object-classification layer.':'This block takes '+l.input[1]+' incoming response maps and returns '+l.output[1]+'. Its smaller operations are shown in order below. A pointwise operation mixes channels, a depthwise operation measures spatial patterns within channels, and an SE operation adjusts the importance of channels. '+(l.input[2]!==l.output[2]?'The stride-2 spatial operation also reduces the grid from '+l.input[2]+' × '+l.input[3]+' to '+l.output[2]+' × '+l.output[3]+'.':'The spatial grid stays '+l.output[2]+' rows by '+l.output[3]+' columns.'))+'</p><div class="guide-shape-key">'+[['Views',l.output[0],'crops from one photo'],['Channels',l.output[1],'response maps per view'],['Height',l.output[2],'rows in each map'],['Width',l.output[3],'columns in each map']].map(([label,value,note])=>'<div><span>'+label+'</span><strong>'+value+'</strong><small>'+note+'</small></div>').join('')+'</div>';
      $('operation-chain').innerHTML=l.operations.map(op=>'<div class="operation"><strong>'+esc(op.kind)+'</strong><span>'+esc(op.kind==='Channel gate (SE)'?op.in+' → '+op.squeeze+' → '+op.out+' channels':op.kernel.join(' × ')+' · stride '+op.stride.join(' × ')+' · '+op.in+' → '+op.out+' channels')+'</span><small>'+esc((op.normalization?op.normalization+' → ':'')+(op.activation || 'Global summary → channel reweighting'))+'</small></div>').join('<span class="op-arrow">→</span>');
      $('residual-note').textContent=l.residual?'Residual shortcut: add the block input to its output.':'No residual addition at this stage: the shape changes or this is a simple convolution.';
      $('selected-crop').src=s.cnn_crops[cropIndex];$('activation-atlas').src=s.maps[layerIndex][cropIndex];
      $('activation-channels').textContent='Channels '+l.channels.join(', ')+' · original map '+l.output[3]+' × '+l.output[2];
      all('[data-layer]').forEach(b=>b.setAttribute('aria-pressed',String(Number(b.dataset.layer)===layerIndex)));
    }
    const maxParams=Math.max(...D.cnn.layers.map(l=>l.parameters));
    $('layer-list').innerHTML=D.cnn.layers.map(l=>'<button type="button" data-layer="'+l.index+'" aria-pressed="false"'+(l.fine_tuned?' class="fine-tuned"':'')+'><span class="index">'+String(l.index).padStart(2,'0')+'</span><span class="layer-label">'+esc(l.name)+'<small class="layer-size">'+shape(l.output.slice(1))+'</small></span><span class="layer-params">'+l.parameters.toLocaleString()+'<br>'+ (l.fine_tuned?'fine-tuned':'frozen')+'</span></button>').join('');
    all('[data-layer]').forEach(b=>b.style.setProperty('--parameter-width',Math.max(2,D.cnn.layers[Number(b.dataset.layer)].parameters/maxParams*100)+'%'));
    all('[data-layer]').forEach(b=>b.addEventListener('click',()=>{layerIndex=Number(b.dataset.layer);renderLayer();}));
    $('crop-picker').addEventListener('change',()=>{cropIndex=Number($('crop-picker').value);renderLayer();});
    $('counterfactual').addEventListener('change',renderLayer);
    $('inspect-cnn').addEventListener('click',()=>{layerIndex=0;renderLayer();document.querySelector('[data-layer="0"]').focus();});
    function values() {return {open:Number($('door-prob').value),distance:Number($('reference-distance').value),fusion:Number($('fusion-score').value),guard:Number($('guard-score').value),age:Number($('frame-age').value),valid:$('frame-valid').checked};}
    function renderLab(advance=false) {
      const v=values(), raw=decide(v,D);
      const policy=observe(raw,v.age,advance?count:Math.max(0,count-1),D.policy);
      if(advance) count=policy.count;
      // Zero observations is distinct from one; editing evidence resets confirmation.
      if(!advance && count===0 && raw.state==='open_clear' && v.age<=D.policy.max_frame_age_seconds){policy.state='unknown';policy.count=0;policy.reason='Observe three fresh frames to confirm Clear.';}
      $('door-prob-value').textContent=fmt(v.open,6);$('reference-value').textContent=fmt(v.distance)+' / '+fmt(D.door.max_reference_rms_by_class[v.open>=.5?'open':'closed']);
      $('fusion-value').textContent=fmt(v.fusion,6);$('guard-value').textContent=fmt(v.guard,6);$('frame-age-value').textContent=fmt(v.age,1)+' s';
      $('raw-result').textContent=names[raw.state];$('raw-result').className='state '+stateClass(raw.state);
      $('lab-reason').textContent=raw.reason+(raw.skipped?' Fusion and veto sliders are ignored on this route.':'');
      $('fusion-bar').style.width=Math.min(100,v.fusion/D.thresholds.fusion*100)+'%';
      $('guard-bar').style.width=Math.min(100,v.guard/D.thresholds.veto*100)+'%';
      $('policy-result').textContent=names[policy.state];$('policy-result').className='policy-result '+stateClass(policy.state);
      $('policy-note').textContent=policy.reason;
      $('confirmation-dots').innerHTML=Array.from({length:D.policy.clear_samples},(_,i)=>'<i'+(i<policy.count?' class="filled"':'')+'></i>').join('');
      $('confirmation-dots').setAttribute('aria-label',policy.count+' of '+D.policy.clear_samples+' Clear observations');
    }
    function loadEvidence() {
      const s=sample();
      [['door-prob',s.door.probabilities.open],['reference-distance',s.door.reference_rms],['fusion-score',s.fusion.average],['guard-score',s.guard.average]].forEach(([id,v])=>{$(id).value=Number.isFinite(v)?v:0;});
      $('frame-valid').checked=s.door.rejection_reason!=='invalid_frame' && !s.assessment.error;
      $('frame-age').value=.5;count=0;renderLab();
    }
    ['door-prob','reference-distance','fusion-score','guard-score','frame-age','frame-valid'].forEach(id=>$(id).addEventListener('input',()=>{count=0;renderLab();}));
    $('observe-frame').addEventListener('click',()=>renderLab(true));$('load-evidence').addEventListener('click',loadEvidence);
    $('fusion-formula').textContent='s = min(1, max(fusion / '+D.thresholds.fusion+' × 0.5, veto / '+D.thresholds.veto+' × 0.5)). If veto ≥ '+D.thresholds.veto+', force s ≥ '+D.thresholds.blocked_min+'. Clear: s ≤ '+D.thresholds.clear_max+'. Blocked: s ≥ '+D.thresholds.blocked_min+'.';
    function renderTree() {
      const tree=sample().fusion.paths[Number($('tree-picker').value)||0];
      $('tree-path').innerHTML=tree.path.map(p=>'<div class="tree-step"><small>NODE '+p.node+' · FEATURE '+p.feature+'</small><strong>'+esc(p.name)+'</strong><span>'+fmt(p.value,5)+(p.branch==='left'?' ≤ ':' > ')+fmt(p.threshold,5)+' → '+p.branch+'</span></div>').join('')+'<div class="tree-step leaf"><small>LEAF '+tree.leaf+'</small><strong>'+fmt(tree.vote,4)+' blocked proportion</strong><span>One contribution to the ensemble average</span></div>';
    }
    $('tree-picker').addEventListener('change',renderTree);
    function renderExample() {
      const s=sample(), p=s.prediction, active=Boolean(p.clearance_evaluated);
      all('[data-example]').forEach(b=>b.setAttribute('aria-pressed',String(Number(b.dataset.example)===exampleIndex)));
      $('input-image').setAttribute('href',s.image);$('door-pixels').src=s.door_crop;
      $('recorded-state').textContent=names[p.state] || p.state;$('recorded-result').className='result-box '+stateClass(p.state);
      $('recorded-detail').textContent=active?'Door confirmed Open · clearance evaluated':s.door.state==='closed'?'Door confirmed Closed · clearance skipped':'Door not confirmed · clearance skipped';
      $('door-gate-value').textContent=s.door.state==='open'?'Open → continue':s.door.state==='closed'?'Closed → stop':'Unknown → stop';
      $('open-gate-route').textContent=active?'↓ Confirmed Open · run clearance':'↓ Clearance skipped for this frame';
      $('clearance-lanes').classList.toggle('skipped',!active);
      ['fusion','veto'].forEach(name=>document.querySelector('[data-stage="'+name+'"]').classList.toggle('skipped',!active));
      $('fusion-evidence').textContent=active?fmt(s.fusion.average,4)+' / '+fmt(D.thresholds.fusion,4):'Skipped; explore offline below';
      $('veto-evidence').textContent=active?fmt(s.guard.average,4)+' / '+fmt(D.thresholds.veto,4):'Skipped; explore offline below';
      $('counterfactual').checked=false;
      $('tree-picker').innerHTML=s.fusion.paths.map((t,i)=>'<option value="'+i+'">Tree '+(t.tree+1)+' / '+D.fusion_trees+'</option>').join('');
      $('vote-average').textContent='Average '+fmt(s.fusion.average,6)+(active?'':' · offline counterfactual');
      $('vote-strip').innerHTML=s.fusion.votes.map((v,i)=>'<i title="Tree '+(i+1)+': '+fmt(v,4)+'"></i>').join('');
      Array.from($('vote-strip').children).forEach((b,i)=>{b.style.height=Math.max(2,s.fusion.votes[i]*100)+'%';});
      overlayView();inspectStage();renderLayer();loadEvidence();renderTree();
      if(guide)guide.updateExample(s);
    }
    $('example-picker').innerHTML=D.examples.map((s,i)=>'<button type="button" data-example="'+i+'" aria-pressed="false"><img src="'+s.image+'" alt=""><span>'+esc(s.title)+'</span></button>').join('');
    all('[data-example]').forEach(b=>b.addEventListener('click',()=>{exampleIndex=Number(b.dataset.example);renderExample();}));
    $('encoder-summary').textContent=D.encoder_parameters.toLocaleString()+' encoder parameters · '+D.cnn.layers.length+' stages';
    $('provenance').textContent='Snapshot built '+D.generated_at+'. Model '+D.model_id+'. Model SHA-256: '+D.model_sha256+'. Encoder SHA-256: '+D.encoder_sha256+'. Feature-map extraction matches deployed ONNX descriptors within '+D.activation_max_abs_error.toExponential(3)+' maximum absolute error across these five frames. Neural fine-tuning: '+D.training.encoder_sources+' source images; final forest fitting: '+D.training.final_open_sources+' open source images. These counts are development fitting data, not independent validation results.';
    if(location.protocol==='file:'){document.querySelector('.download').hidden=true;document.querySelector('.brand').removeAttribute('href');}
    renderExample();
    guide=window.GarageModelGuide.mount({data:D,onExplore:switchTab});
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',boot,{once:true});else boot();
})();
