/* A reader-first explanation. Examples are frozen; the small math demos are illustrations. */
(function () {
  'use strict';
  function convolve(image, kernel) {
    return Array.from({length:image.length-2},(_,y)=>Array.from({length:image[0].length-2},(_,x)=>
      kernel.reduce((sum,row,dy)=>sum+row.reduce((part,w,dx)=>part+w*image[y+dy][x+dx],0),0)));
  }
  function poolQuadrants(grid) {
    const h=grid.length/2,w=grid[0].length/2,result=[];
    for(let y=0;y<2;y++)for(let x=0;x<2;x++){
      const values=grid.slice(y*h,(y+1)*h).flatMap(row=>row.slice(x*w,(x+1)*w));
      result.push({mean:values.reduce((a,b)=>a+b,0)/values.length,max:Math.max(...values)});
    }
    return result;
  }
  const chapterTitles=['The two questions','What enters the model','The small door check','What a convolution does','What the layers change','Keeping useful detail','From numbers to a decision','How learning works—and fails'];
  const esc=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const pct=v=>(v*100).toFixed(2)+'%';
  const number=v=>Number.isFinite(v)?v.toFixed(4):'unavailable';
  const states={closed:'Closed',open_clear:'Open · clear',open_blocked:'Open · blocked',unknown:'Unknown'};
  function mount({data:D,onExplore}) {
    const $=id=>document.getElementById(id);
    let chapter=0,example=D.examples[1],demoScene='vertical',demoFilter='vertical',position=6,depth=0;
    const takeaway=[
      'First establish the door position. Only a confirmed Open door needs the separate clearance check.',
      'All three neural inputs are different views of the same photo, prepared in the same way every time.',
      'The door check is a small learned numerical comparison, with rejection rules for uncertain or unfamiliar views.',
      'A convolution turns a local pattern into a number, and repeats that calculation across the picture.',
      'Deeper layers trade a fine spatial grid for more channels of learned responses. They do not produce named objects here.',
      'Pooling keeps summaries of where responses occurred; a parallel edge path retains additional local detail.',
      'Two forests judge the measurements. Separate live rules then require fresh, repeated Clear observations.',
      'Running the camera does not change the model. Better learning needs trustworthy, varied examples and honest evaluation.'
    ];
    function sceneNote() {
      const p=example.prediction;
      return `<div class="guide-case"><img src="${example.image}" alt="Selected recorded garage scene"><div><span class="eyebrow">YOUR SELECTED EXAMPLE</span><h3>${esc(example.title)}</h3><p>The recorded single-frame result is <strong>${esc(states[p.state])}</strong>. ${p.clearance_evaluated?'The door check accepted Open, so clearance was evaluated.':example.door.state==='closed'?'The door check accepted Closed. The clearance model was not run.':'The door position was not confirmed. The clearance model was not run.'}</p></div></div>`;
    }
    function twoQuestions() {
      return `<p class="guide-lead">Think of the system as two specialists asking different questions about one photograph.</p>
        <div class="guide-question-pair"><div><span>QUESTION 1</span><h3>Is the door open or closed?</h3><p>Look at the door itself. If it is already closed, there is no open doorway to assess.</p></div><div><span>QUESTION 2 · ONLY IF OPEN</span><h3>Does the doorway look clear?</h3><p>Look at the vehicle, hatch and closing area. Decide whether this resembles the Clear or Blocked scenes learned from examples.</p></div></div>
        <p>Your parked car can appear in both a clear scene and a blocked scene. The useful difference might be a raised hatch, a person near the threshold, or a changed position. That is why “detect a car” alone would not answer the question you care about.</p>
        <p>In this project, the first specialist is a small statistical model. The second combines a <strong>neural network</strong>—a sequence of learned image transformations—with detailed edge measurements and <strong>decision trees</strong>, which ask a sequence of numerical yes/no questions. We will unpack each part.</p>
        ${sceneNote()}
        <h3>Read the four statuses this way</h3>
        <div class="guide-status-grid"><div><span class="state closed">Closed</span><p>The door-position check accepted Closed. Clearance was skipped; this is not an Open/Clear assessment.</p></div><div><span class="state clear">Open · clear</span><p>The door is accepted as Open and the view passes both clearance checks. Live status also needs three fresh Clear observations.</p></div><div><span class="state blocked">Open · blocked</span><p>The open view fails a clearance check. This includes a suspected obstacle or an open doorway whose clearance cannot be confirmed.</p></div><div><span class="state unknown">Unknown</span><p>Door position, camera validation, freshness or Clear confirmation is unresolved. It does not mean the doorway is clear.</p></div></div>
        <p>The model classifies the appearance of this fixed camera view. It does not measure the distance between a hatch and the moving door, and it does not draw a box around each obstacle. The current installation reports status and sound rather than operating the opener.</p>`;
    }
    function inputs() {
      const captions=['Full view: the overall arrangement.','Doorway detail: a closer look at the opening.','Hatch region: a closer look at the vehicle area.'];
      return `<p class="guide-lead">The starting point is an ordinary color photo: a grid of tiny red, green and blue measurements.</p>
        <p>The camera delivers a wide 1280 × 720 image. Rotating it 90° gives the <strong>720-pixel-wide, 1280-pixel-tall</strong> portrait image used here. This is useful for covering the height of the garage opening.</p>
        <p>Instead of squeezing all that detail into one small picture, the clearance model takes three overlapping <strong>crops</strong>. A crop is simply a selected rectangle from the photo. It gives the model both context and closer views.</p>
        <div class="guide-crops">${example.cnn_crops.map((src,i)=>`<figure><img src="${src}" alt="${esc(captions[i])}"><figcaption><strong>View ${i+1}</strong>${esc(captions[i])}</figcaption></figure>`).join('')}</div>
        <p>Each crop is resized to fit inside a <strong>192 × 320</strong> canvas without changing its proportions. Any unused space is padded. This is called <strong>letterboxing</strong>—similar to the bars around a movie with a different aspect ratio.</p>
        <p>Then the red, green and blue values are shifted and scaled using fixed ImageNet averages and standard deviations. This <strong>normalization</strong> puts the input on the numerical scale expected by the pretrained network. It is not automatic relighting and cannot recover detail hidden in darkness.</p>
        <div class="guide-key"><strong>Three views, not three moments.</strong><p>The three crops come from one photo. The same neural network processes each crop with the same learned weights. A later fresh photo is a separate observation.</p></div>
        <h3>Why the mounting position matters</h3><p>The crop rectangles are tied to this camera position. If the bracket moves, the same rectangle may show a wall instead of the closing area. Correct pixel dimensions do not prove that the physical view is still calibrated. A changed mounting position needs a fresh review of the view and crop placement.</p>
        <button type="button" data-guide-jump="pipeline">See the crop outlines on the full photo →</button>`;
    }
    function doorCheck() {
      const door=example.door,prob=door.probabilities.open,candidate=door.candidate_state;
      const limit=D.door.max_reference_rms_by_class[candidate];
      return `<p class="guide-lead">Before doing the larger image calculation, the system looks at a small region containing the door.</p>
        <div class="guide-door-example"><img src="${example.door_crop}" alt="Actual selected door crop reduced to ten by fifteen gray pixels"><div><h3>This small grid is enough to be useful</h3><p>The upper-left door crop becomes a <strong>10 × 15 grayscale grid</strong>: 150 brightness measurements. Large door panels can create a different pattern from an open doorway even at this small size.</p><p>The model also receives the differences between neighboring pixels: 135 horizontal differences and 140 vertical differences. Altogether, that is <strong>425 numbers</strong>.</p></div></div>
        <p>First, the crop’s brightness range is normalized to reduce sensitivity to a uniform lighting change. The 425 measurements are then standardized using values saved during training. Neither step guarantees that shadows, glare or an almost black scene will behave like the training examples.</p>
        <h3>How 425 numbers become one estimate</h3><p>The model multiplies each measurement by a learned <strong>weight</strong>, adds the results and a constant, then passes the sum through a sigmoid. A sigmoid is a smooth conversion to a number between 0 and 1. The result estimates <strong>P(Open)</strong>: how strongly this learned door model favors Open.</p>
        <p>This is called <strong>logistic regression</strong>. There are no convolutional layers in this door-position head. Its weights were fitted to labeled Open and Closed examples rather than written as rules about specific hinges or panels.</p>
        <div class="guide-real-evidence"><span>REAL EVIDENCE · ${esc(example.title)}</span><dl><div><dt>Estimated P(Open)</dt><dd>${pct(prob)}</dd></div><div><dt>Candidate position</dt><dd>${esc(candidate || 'Unconfirmed')}</dd></div><div><dt>Model confidence</dt><dd>${pct(door.confidence)} / ${pct(D.door.min_confidence)} required</dd></div><div><dt>Nearest-reference distance</dt><dd>${number(door.reference_rms)} / ${number(limit)} maximum</dd></div><div><dt>Accepted door position</dt><dd>${esc(door.state)}</dd></div></dl></div>
        <h3>Why not always pick the larger number?</h3><p>A 60/40 estimate is not convincing enough. The confidence must reach <strong>95%</strong>. There is also a second question: does this crop resemble a saved example of the candidate class? The system compares it with ${D.door.references} saved reference vectors and rejects an excessive numerical distance. These references contain standardized measurements, not a second live camera image.</p>
        <p>If accepted Closed, stop here. If accepted Open, run clearance. If rejected or uninformative, report Unknown and skip clearance. A high confidence value still describes this model’s estimate—not the chance that physical door movement is safe.</p>`;
    }
    function convolutionChapter() {
      return `<p class="guide-lead">A convolution is a small calculation repeated across an image. You can understand it without knowing the whole network.</p>
        <p>Imagine sliding a tiny 3 × 3 window over the picture. At each position, multiply the nine pixel values by nine filter weights and add the products. Save that answer at the corresponding position in a new grid.</p>
        <p>The new grid is a <strong>feature map</strong>: a map of responses to that filter. A filter with negative weights on the left and positive weights on the right responds to a dark-to-light vertical edge. A different filter can respond to a horizontal edge.</p>
        <section class="guide-demo"><div class="guide-demo-heading"><span class="eyebrow">TRY A TINY CONVOLUTION</span><p>Illustration only: invented pixels and hand-chosen filters, not weights from your garage model.</p></div><div class="guide-demo-controls"><label>Picture<select id="guide-demo-scene"><option value="vertical">Vertical edge</option><option value="horizontal">Horizontal edge</option><option value="flat">Flat gray picture</option></select></label><label>Filter<select id="guide-demo-filter"><option value="vertical">Respond to vertical edges</option><option value="horizontal">Respond to horizontal edges</option></select></label></div><div class="guide-matrix-row"><figure><div id="guide-pixel-grid" class="guide-matrix"></div><figcaption>6 × 6 image<br>0 = dark, 1 = bright</figcaption></figure><span class="guide-math-sign">×</span><figure><div id="guide-filter-grid" class="guide-matrix"></div><figcaption>3 × 3 filter<br>Multiply matching cells, then add</figcaption></figure><span class="guide-math-sign">→</span><figure><div id="guide-response-grid" class="guide-matrix"></div><figcaption>4 × 4 response map<br>One answer per window position</figcaption></figure></div><label class="guide-window-control">Move the filter across the picture<input type="range" id="guide-window" min="0" max="15" step="1" value="6"></label><p id="guide-demo-equation" class="guide-equation" aria-live="polite"></p><p id="guide-demo-explanation"></p></section>
        <h3>What changes in the real network?</h3><p>The filters are learned from training, rather than chosen by hand like this one. They can read multiple input channels—initially red, green and blue—and create many output channels. Later filters work on earlier feature maps instead of directly on camera pixels.</p>
        <p>Terms you will see in the layer diagram: <strong>kernel size</strong> is the filter’s footprint, such as 3 × 3; <strong>stride</strong> is how far the window moves each step. Stride 2 usually makes the output grid smaller. Padding around a grid can let filters reach its boundary. This tiny illustration uses stride 1 and no padding, so six input cells produce four output positions along each side.</p>
        <p>A CNN is a <strong>convolutional neural network</strong>: many such learned transformations, combined with other operations. The point is to turn raw pixel values into a representation that is useful for the eventual decision.</p>`;
    }
    function layersChapter() {
      return `<p class="guide-lead">The network gradually changes how the image is represented: fewer spatial positions, but more kinds of learned responses at each position.</p>
        <p>A <strong>channel</strong> is one response grid. The input has three channels—red, green and blue. Inside the network there are many learned channels. Their numbers are just identifiers; channel 54 does not have a predefined meaning such as “raised hatch.”</p>
        <p>The notation <strong>[3, 16, 160, 96]</strong> means: 3 image views, 16 channels per view, with each channel containing 160 rows and 96 columns. This is a <strong>tensor</strong>, which simply means a multi-dimensional array of numbers.</p>
        <section class="guide-actual-maps"><div class="guide-depth-buttons" role="group" aria-label="Compare encoder depth"><button type="button" data-guide-depth="0">Early · stage 0</button><button type="button" data-guide-depth="5">Middle · stage 5</button><button type="button" data-guide-depth="12">Late · stage 12</button></div><h3 id="guide-depth-title"></h3><p id="guide-depth-description"></p><div class="guide-feature-pair"><figure><img src="${example.cnn_crops[0]}" alt="Full-view input to the actual encoder"><figcaption>Selected scene’s full-view input</figcaption></figure><figure><img id="guide-depth-map" alt="Eight actual response channels at the selected encoder stage"><figcaption id="guide-depth-caption"></figcaption></figure></div><p class="guide-figure-note">Actual stored checkpoint responses for this photo. Each displayed channel is scaled separately; brightness cannot be compared directly between tiles. These are not attention maps or obstacle masks.</p></section>
        <p>Early transformations often retain recognizable edges and textures. Later transformations combine information from more of the earlier representation and use a coarser grid. A late tile may look abstract because it is a learned numerical response, not a miniature photograph. We cannot tell what a particular channel “means” just from a bright patch.</p>
        <h3>What is inside one MobileNet block?</h3><p><strong>MobileNetV3-Small</strong> was designed for limited computing resources. It uses efficient building blocks instead of making every spatial filter mix every channel at once. Your encoder has 13 displayed stages; each stage can contain several smaller operations.</p>
        <dl class="guide-glossary"><dt>1 × 1 / pointwise convolution</dt><dd>Mixes channel values at the same location. It can expand the number of working channels or compress them again.</dd><dt>Depthwise convolution</dt><dd>Applies a separate spatial filter to each working channel. Channel mixing is handled by other operations.</dd><dt>Batch normalization</dt><dd>Shifts and scales responses using saved inference statistics and fitted values. It is different from normalizing the original photograph.</dd><dt>Activation, such as Hardswish</dt><dd>Applies a nonlinear transformation to each response. This lets a stack of operations represent more than a single linear calculation.</dd><dt>Squeeze-and-excitation / SE</dt><dd>Summarizes responses and reweights channels. It is a learned channel adjustment, not an obstacle-location detector.</dd><dt>Residual connection / skip</dt><dd>Adds a block’s original input to its transformed output when their dimensions match, preserving a direct route through the block.</dd></dl>
        <p>The encoder has <strong>${D.encoder_parameters.toLocaleString()} parameters</strong>—learned filter and normalization values, not that many separate garage examples. Stages 0–8 kept pretrained ImageNet weights; stages 9–12 were fine-tuned on garage images. We explain what fine-tuning means in the final chapter.</p>
        <button type="button" data-guide-jump="layers">Inspect every stage and its exact dimensions →</button>`;
    }
    function poolingChapter() {
      const grid=[[0,0,1,1],[0,4,1,3],[2,2,0,0],[2,6,0,8]],summaries=poolQuadrants(grid);
      return `<p class="guide-lead">The CNN ends with 576 response maps per crop, each only 10 rows by 6 columns. The next step summarizes them.</p>
        <p>Each map is divided into four regions: top-left, top-right, bottom-left and bottom-right. In each region the model keeps two numbers: the <strong>mean</strong> (average response) and the <strong>maximum</strong> (strongest response). This is called <strong>spatial pooling</strong>.</p>
        <div class="guide-pooling-example"><div><span class="eyebrow">SMALL INVENTED EXAMPLE</span><div class="guide-pool-grid">${grid.flatMap((r,y)=>r.map((v,x)=>`<span class="quadrant-${Math.floor(y/2)*2+Math.floor(x/2)}">${v}</span>`)).join('')}</div><p>A 4 × 4 illustration. The real maps are 10 × 6.</p></div><div><table><caption>Keep two values per region</caption><thead><tr><th>Region</th><th>Mean</th><th>Max</th></tr></thead><tbody>${summaries.map((s,i)=>`<tr><th>${['Top-left','Top-right','Bottom-left','Bottom-right'][i]}</th><td>${s.mean}</td><td>${s.max}</td></tr>`).join('')}</tbody></table></div></div>
        <p>Notice the bottom-right region: its average is 2, but its peak is 8. The average describes the general level; the peak preserves a strong local response that averaging would soften. Keeping four regions also preserves a little information about <em>where</em> a response occurred.</p>
        <div class="guide-arithmetic"><strong>4 regions × 2 summaries × 576 channels × 3 views</strong><span>= 13,824 learned-image measurements</span></div>
        <h3>Why also keep an edge-based path?</h3><p>Repeated resizing and pooling lose fine detail. A parallel path measures more local structure in fixed closing-band, floor and hatch crops. <strong>HOG</strong> means “histograms of oriented gradients”: count how strongly edges point in different directions within small areas. It is a way to describe shapes and textures numerically without a neural network.</p>
        <p>This path adds <strong>5,292 edge-orientation values</strong> and <strong>784 coarse grayscale values</strong>, for a total of 6,076. They are concatenated—placed end to end—with the 13,824 neural measurements.</p>
        <div class="guide-arithmetic"><strong>13,824 neural values + 6,076 edge / gray values</strong><span>= one vector of 19,900 measurements</span></div>
        <p>A <strong>feature vector</strong> is just this list of measurements. It does not yet say Clear or Blocked. The tree classifiers read the vector next. More measurements do not guarantee better decisions: shadows can create edges too, and a sufficiently small or unfamiliar obstacle can still be poorly represented.</p>`;
    }
    function decisionsChapter() {
      const active=example.prediction.clearance_evaluated,open=example.door.state==='open';
      const blocked=example.prediction.state==='open_blocked',clear=example.prediction.state==='open_clear';
      return `<p class="guide-lead">The neural encoder creates measurements. The tree classifiers turn those measurements into a clearance assessment.</p>
        <p>A <strong>decision tree</strong> asks one yes/no question at a time: “Is measurement 18,307 below this threshold?” The answer selects a branch and leads to another question. Eventually it reaches a <strong>leaf</strong>, the end of the path. That leaf stores a blocked-class proportion learned from the training data and weights that reached it.</p>
        <p>One tree can be sensitive to a particular split. An <strong>ensemble</strong> combines many trees. Here, 128 ExtraTrees classifiers each read the standardized 19,900-value vector. Their leaf values are averaged to produce the <strong>fusion blocked-evidence score</strong>. “Fusion” just means it combines neural and edge-based measurements.</p>
        <p>There is also a separate 128-tree <strong>veto</strong> model using only the 6,076 edge and grayscale values. Veto means it can reject Clear. It cannot make a scene Clear when the main forest rejects it. Both models share some evidence and development data, so they are not independent witnesses.</p>
        <div class="guide-forest-comparison"><div><span>MAIN / FUSION FOREST</span><strong>${active?number(example.fusion.average):'Skipped'}</strong><p>Clear requires evidence ≤ ${number(D.thresholds.fusion)}.</p></div><div><span>EXTRA / VETO FOREST</span><strong>${active?number(example.guard.average):'Skipped'}</strong><p>Clear requires evidence &lt; ${number(D.thresholds.veto)}. At the boundary, the veto warns Blocked.</p></div></div>
        <p>${active?'These are the actual recorded values for “'+esc(example.title)+'.”':'For “'+esc(example.title)+'” the door check stopped the route. The real pipeline did not calculate clearance; offline counterfactual values in the advanced views are clearly marked.'} A value of 0.8 is not “an 80% chance of a collision.” These scores are model evidence used with chosen thresholds, not calibrated physical-risk probabilities.</p>
        <h3>A single frame and a live status are different</h3><p>A camera could send an old photo, or one frame might briefly resemble Clear. The live policy requires a frame no older than <strong>3 seconds</strong>, including inference time. It also requires <strong>three accepted fresh Clear observations</strong>. A Blocked, Closed or Unknown observation resets the Clear count. No fixed number of seconds is promised by the three-frame rule; it depends on fresh-frame and inference timing.</p>
        <ol class="guide-timeline"><li><strong>Door check</strong><span>${example.door.state==='closed'?'Closed accepted → stop.':open?'Open accepted → run clearance.':'Door position unconfirmed → Unknown; stop.'}</span></li><li><strong>Clearance check</strong><span>${!active?'Skipped for this recorded scene.':blocked?'A clearance check rejects Clear → Blocked.':clear?'Both checks accept this frame as Clear.':'Clearance is unconfirmed; live policy warns Blocked after confirmed Open.'}</span></li><li><strong>Fresh live observations</strong><span>${clear?'Clear frame 1 → confirming; frame 2 → confirming; frame 3 → Open · clear.':blocked?'A fresh Blocked observation warns immediately; no three-frame wait.':'Clear is not granted.'}</span></li><li><strong>Sound</strong><span>${clear?'Confirmed Clear plays a happy chime and its voice status.':blocked?'Blocked repeats warning beeps, with a voice status on transition.':example.door.state==='closed'?'Closed is announced once, then quiet.':'Unknown is announced once, then stays quiet.'}</span></li></ol>
        <p>Three observations reduce brief flicker; they do not fix a systematic mistake. Three similar shadowed photos can all produce the same wrong answer. That is why the training data and evaluation still matter.</p>
        <button type="button" data-guide-jump="lab">Try changing the evidence and confirming three frames →</button>`;
    }
    function trainingChapter() {
      return `<p class="guide-lead">Training changes the model. Inference uses the saved model. These are separate activities.</p>
        <p>During <strong>training</strong>, a desktop computer compares model outputs with reviewed labels and adjusts learned values to reduce mistakes. During <strong>inference</strong>, the Pi follows the saved calculations for a new photo. Its weights do not change just because the camera keeps running.</p>
        <div class="guide-question-pair"><div><span>TRAINING · DESKTOP</span><h3>Change the learned values</h3><p>Review images → keep event groups together → fit and compare candidates → validate a useful improvement.</p></div><div><span>INFERENCE · PI</span><h3>Use the saved values</h3><p>New photo → door check → conditional clearance → fresh/stable status. No online learning happens here.</p></div></div>
        <h3>What did this deployed model learn from?</h3><p>The CNN began with <strong>ImageNet-pretrained weights</strong>: values learned from a broad image-classification dataset. Transfer learning reuses that starting representation rather than learning all image filters from a small garage dataset.</p>
        <p>For this deployed encoder, stages 0–8 were <strong>frozen</strong>: their weights stayed fixed. Stages 9–12 were <strong>fine-tuned</strong> on <strong>${D.training.encoder_sources} original garage images</strong>. A temporary neural classification layer helped train the encoder, but it is not part of the deployed decision path. The final system uses spatial features and the tree ensembles instead.</p>
        <p>The final fusion forest was fitted on <strong>${D.training.final_open_sources} original open-door images</strong> (${D.training.fit_counts.clear} Clear and ${D.training.fit_counts.blocked} Blocked). The veto was separately fitted${D.training.veto_sources?' on <strong>'+D.training.veto_sources+' original open-door images</strong>':''}. These counts refer to different fitting stages; they should not be added together as if they were distinct new tests. Updating the veto does not retrain the CNN or the fusion forest. Its feature path overlaps the fusion model’s edge measurements.</p>
        <h3>Why can it still make mistakes?</h3><ul class="guide-readable-list"><li><strong>Lighting can resemble an obstacle.</strong> A hard shadow or reflection changes edges, brightness and neural responses even when nothing moved.</li><li><strong>Darkness can remove evidence.</strong> If pixels contain almost no useful detail, a larger network cannot recover the missing scene information.</li><li><strong>Position and visibility matter.</strong> A shifted camera, an occluded closing area or a shape outside the fixed crops can undermine the learned comparison.</li><li><strong>Examples can be too similar.</strong> Many adjacent photos of one parked car are less varied than genuinely different vehicle positions, hatch states and lighting events.</li><li><strong>The representation is a shortcut.</strong> Small crops, coarse maps and summaries omit information. The model learns correlations in labeled views, not the mechanics of the garage door.</li></ul>
        <h3>What makes an improvement believable?</h3><p>Labels must come from a person or an attributed visual review, not from the detector’s own guesses. Exposure, gamma and directional-light variations can broaden fitting, but they are transformed copies—not new physical events.</p>
        <p>Related photos and all their transformed copies must stay in the same <strong>event partition</strong>. A partition separates fitting, threshold calibration and evaluation. If near-identical frames from one event appear on both sides, a model may seem to generalize when it is mostly recognizing a familiar view.</p>
        <p>A useful candidate needs paired comparison with the active model: missed obstacles, false warnings, door-position mistakes, lighting behavior and ordered Clear/closing sequences. It also needs acceptable Pi runtime. A larger CNN is an experiment, not an automatic upgrade; the project’s larger-model trials did not qualify to replace the Small encoder used here.</p>
        <div class="guide-key"><strong>How to interpret the examples in this explorer</strong><p>They are real recorded development scenes, some used during fitting or model selection. They explain the computation. Correct answers here are not an independent accuracy estimate, and the displayed feature maps do not prove which pixels caused a decision.</p></div>
        <p>You now have the full route: pixels become measurements; measurements feed learned classifiers; explicit rules turn the result into a live status. The technical tabs show the exact stages and evidence behind that explanation.</p>
        <div class="guide-further-links"><button type="button" data-guide-jump="pipeline">See the whole diagram →</button><button type="button" data-guide-jump="layers">Inspect the real CNN →</button><button type="button" data-guide-jump="lab">Try the decision rules →</button></div>`;
    }
    const bodies=[twoQuestions,inputs,doorCheck,convolutionChapter,layersChapter,poolingChapter,decisionsChapter,trainingChapter];
    function renderDemo() {
      const image=Array.from({length:6},(_,y)=>Array.from({length:6},(_,x)=>demoScene==='flat'?.5:demoScene==='vertical'?(x>=3?1:0):(y>=3?1:0)));
      const kernel=demoFilter==='vertical'?[[-1,0,1],[-1,0,1],[-1,0,1]]:[[-1,-1,-1],[0,0,0],[1,1,1]];
      const responses=convolve(image,kernel),row=Math.floor(position/4),col=position%4;
      function matrix(id,grid,highlight){
        const el=$(id);el.style.gridTemplateColumns='repeat('+grid[0].length+',1fr)';
        el.innerHTML=grid.flatMap((r,y)=>r.map((v,x)=>`<span${highlight(y,x)?' class="selected"':''} title="Row ${y+1}, column ${x+1}">${v}</span>`)).join('');
        Array.from(el.children).forEach((cell,i)=>{const v=grid.flat()[i];if(id==='guide-pixel-grid'){const gray=Math.round(30+v*190);cell.style.backgroundColor='rgb('+gray+','+gray+','+gray+')';cell.style.color=v<.5?'#fff':'#153f35';}else cell.style.backgroundColor=v<0?'#e4eafa':v===0?'#f1f3ed':v<=1?'#d7eadd':'#7ebda2';});
      }
      matrix('guide-pixel-grid',image,(y,x)=>y>=row&&y<row+3&&x>=col&&x<col+3);
      matrix('guide-filter-grid',kernel,()=>false);matrix('guide-response-grid',responses,(y,x)=>y===row&&x===col);
      const products=kernel.flatMap((r,dy)=>r.map((v,dx)=>image[row+dy][col+dx]*v));
      $('guide-demo-equation').textContent='Window row '+(row+1)+', column '+(col+1)+':  '+products.map(v=>v<0?'('+v+')':String(v)).join(' + ')+' = '+responses[row][col];
      $('guide-demo-explanation').textContent=responses[row][col]===0?'At this position, the positive and negative contributions cancel. This filter has no net response here.':'The positive and negative contributions do not cancel. This filter responds to the change in brightness inside this window.';
    }
    function renderDepth() {
      const l=D.cnn.layers[depth],active=example.prediction.clearance_evaluated;
      $('guide-depth-title').textContent=l.name+' · ['+l.output.join(', ')+']';
      $('guide-depth-description').textContent=(depth===0?'The first stage makes 16 response channels, each 160 rows × 96 columns.':depth===5?'By this middle stage, the representation has 40 channels on a 20-row × 12-column grid.':'The last stage expands to 576 channels on a 10-row × 6-column grid. It is a visual descriptor, not a Clear/Blocked label.')+(!active?' This scene skips the encoder in the real route; the maps below are an offline “what if we ran it?” illustration.':'');
      $('guide-depth-map').src=example.maps[depth][0];
      $('guide-depth-caption').textContent='Eight of '+l.output[1]+' channels · original grid '+l.output[2]+' rows × '+l.output[3]+' columns'+(!active?' · offline counterfactual':'');
      document.querySelectorAll('[data-guide-depth]').forEach(b=>b.setAttribute('aria-pressed',String(Number(b.dataset.guideDepth)===depth)));
    }
    function render() {
      $('guide-progress-label').textContent='Chapter '+(chapter+1)+' of '+chapterTitles.length;
      $('guide-progress-fill').style.width=((chapter+1)/chapterTitles.length*100)+'%';
      $('guide-article').innerHTML=`<header class="guide-chapter-heading"><p class="eyebrow">${String(chapter+1).padStart(2,'0')} / UNDERSTANDING THE MODEL</p><h2 id="guide-title" tabindex="-1">${esc(chapterTitles[chapter])}</h2></header><div class="guide-prose">${bodies[chapter]()}</div><aside class="guide-takeaway"><span>THE IDEA TO KEEP</span><p>${esc(takeaway[chapter])}</p></aside>`;
      document.querySelectorAll('[data-guide-chapter]').forEach(b=>{if(Number(b.dataset.guideChapter)===chapter)b.setAttribute('aria-current','step');else b.removeAttribute('aria-current');});
      $('guide-chapter-select').value=String(chapter);$('guide-previous').disabled=chapter===0;
      $('guide-next').textContent=chapter===chapterTitles.length-1?'Explore the diagram →':'Next chapter →';
      $('guide-next-name').textContent=chapter===chapterTitles.length-1?'You have completed the walkthrough.':'Up next: '+chapterTitles[chapter+1];
      document.querySelectorAll('[data-guide-jump]').forEach(b=>b.addEventListener('click',()=>{onExplore(b.dataset.guideJump);document.getElementById('tab-'+b.dataset.guideJump).focus();}));
      if(chapter===3){
        $('guide-demo-scene').value=demoScene;$('guide-demo-filter').value=demoFilter;$('guide-window').value=String(position);
        $('guide-demo-scene').addEventListener('change',e=>{demoScene=e.target.value;renderDemo();});
        $('guide-demo-filter').addEventListener('change',e=>{demoFilter=e.target.value;renderDemo();});
        $('guide-window').addEventListener('input',e=>{position=Number(e.target.value);renderDemo();});renderDemo();
      }
      if(chapter===4){document.querySelectorAll('[data-guide-depth]').forEach(b=>b.addEventListener('click',()=>{depth=Number(b.dataset.guideDepth);renderDepth();}));renderDepth();}
    }
    function select(index) {chapter=index;render();$('guide-title').focus({preventScroll:true});$('view-guide').scrollIntoView({block:'start'});}
    $('guide-chapters').innerHTML=chapterTitles.map((title,i)=>`<button type="button" data-guide-chapter="${i}"><span>${String(i+1).padStart(2,'0')}</span>${esc(title)}</button>`).join('');
    $('guide-chapter-select').innerHTML=chapterTitles.map((title,i)=>`<option value="${i}">${i+1}. ${esc(title)}</option>`).join('');
    document.querySelectorAll('[data-guide-chapter]').forEach(b=>b.addEventListener('click',()=>select(Number(b.dataset.guideChapter))));
    $('guide-chapter-select').addEventListener('change',e=>select(Number(e.target.value)));
    $('guide-previous').addEventListener('click',()=>select(Math.max(0,chapter-1)));
    $('guide-next').addEventListener('click',()=>{if(chapter<chapterTitles.length-1)select(chapter+1);else{onExplore('pipeline');$('tab-pipeline').focus();}});
    render();
    return {updateExample(value){example=value;render();},showChapter:select};
  }
  if(typeof module!=='undefined' && module.exports)module.exports={convolve,poolQuadrants};
  if(typeof window!=='undefined')window.GarageModelGuide={mount};
})();
