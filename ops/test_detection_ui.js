"use strict";

// Execute the actual dashboard against synthetic detector responses. No Pi or
// speaker is contacted, and the fixture checks every requested DOM identifier.
const assert = require("node:assert/strict");
const test = require("node:test");
const {app,flush}=require("./ui_test_harness");

function status(state="unknown", overrides={}) {
  return {csrf_token:"test-token", camera:{connected:true,width:720,height:1280},
    capture:{running:false,mode:"motion",total_images:0},settings:{mode:"motion",rotation_degrees:90},
    storage:{},speaker:{available:true},announcements:{available:true,enabled:true},
    detection:{operation_mode:"detect",state,can_close:state==="open_clear" ? true : state==="open_blocked" ? false : null,
      confidence:.97,frame_age_seconds:.4,inference_ms:26,audio_enabled:true,
      model:{available:true,model_id:"test-prototype"},...overrides}};
}


test("four door states have distinct text and closed is announced once",async()=>{
  const page=app();
  for (const [value,label] of [["closed","Door closed"],["open_clear","Open · appears clear"],
    ["open_blocked","Open · blocked"],["unknown","Unable to assess"]]) {
    await page.show(status(value));
    assert.equal(page.element("detection-state").textContent,label);
    assert.equal(page.element("detection-result")["data-state"],value);
    assert.equal(page.element("start-button").disabled,true);
  }
  await page.show(status("closed"));
  assert.match(page.element("detection-audio-status").textContent,/announced once, then quiet/);
  assert.match(page.element("detection-model").textContent,/test-prototype/);
  assert.match(page.element("detection-timing").textContent,/26 ms inference/);
  await page.show(status("closed", {model:{available:true,model_id:"test-prototype",
    trained_at:"2026-11-05T06:48:08.314529Z",display_name:"2026-11-05-06-48-08 UTC"}}));
  assert.equal(page.element("detection-model").textContent,"Model: 2026-11-04 22:48:08 PST");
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

test("a contrast assumption is distinct from a fresh model-confirmed Closed", async () => {
  const page = app();
  const model = {available: true, pipeline: "visibility_then_joint_scene"};
  await page.show(status("closed", {model, door_state: "closed",
    pipeline_stage: "low_contrast_assumed_closed", confidence: null}));
  assert.equal(page.element("detection-state").textContent, "Assumed closed · low contrast");
  assert.match(page.element("detection-description").textContent, /model was skipped/);
  await page.show(status("closed", {model, door_state: "closed",
    pipeline_stage: "low_contrast_assumed_closed", frame_age_seconds: 4}));
  assert.equal(page.element("detection-state").textContent, "Unable to assess");
  await page.show(status("closed", {model, door_state: "closed", pipeline_stage: "joint_scene"}));
  assert.equal(page.element("detection-state").textContent, "Door closed");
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
  assert.match(page.element("detection-audio-status").textContent,/spoken warning once, then quiet/);
  assert.doesNotMatch(page.element("detection-audio-status").textContent,/beeps|music|repeating/);
  await page.show(status("closed"));
  assert.equal(page.element("run-state").classes.has("needs-attention"),false);
  assert.equal(page.element("run-state-text").textContent,"Detection running");
});

test("losing the Pi immediately replaces the previous clear assessment",async()=>{
  const page=app();await page.show(status("open_clear"));await page.disconnect();
  assert.equal(page.element("detection-state").textContent,"Assessment unavailable");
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
  assert.deepEqual({url:page.posts[0].url,payload:page.posts[0].payload},{url:"/api/operation",payload:{mode:"detect"}});
  await page.show(status("closed"));
  assert.equal(page.element("mode").value,"motion");
  assert.equal(page.element("motion-threshold").value,"7");
  assert.equal(page.element("detect-mode-button")["aria-pressed"],"true");
});

test("detection sound toggle sends only its boolean and shows persisted mute",async()=>{
  const page=app();await page.show(status("closed"));
  page.element("detection-audio-enabled").checked=false;
  page.element("detection-audio-enabled").fire("change");await flush();
  assert.deepEqual({url:page.posts[0].url,payload:page.posts[0].payload},{url:"/api/detection/settings",payload:{audio_enabled:false}});
  await page.show(status("closed",{audio_enabled:false}));
  assert.equal(page.element("detection-audio-enabled").checked,false);
  assert.equal(page.element("detection-audio-status").textContent,"Detection sounds are muted.");
});

test("failed clearance verification remains visible in collection mode without changing that mode",async()=>{
  const page=app();
  const data=status("unknown",{operation_mode:"collect",clearance_enabled:false,
    clearance_disabled_reason:"Verification missed test obstacles.",
    model:{available:true,door_model:{available:true,thresholds:{min_confidence:.9}}}});
  data.capture.running=true;
  await page.show(data);
  assert.equal(page.element("clearance-disabled-warning").hidden,false);
  assert.equal(page.element("clearance-disabled-title").textContent,"Obstacle detection failed verification.");
  assert.equal(page.element("clearance-disabled-summary").textContent,"Collecting more data. Clearance cues disabled.");
  assert.equal(page.element("clearance-disabled-reason").textContent,"Verification missed test obstacles.");
  assert.equal(page.element("detection-state").textContent,"Obstacle detection unavailable");
  assert.equal(page.element("collect-mode-button")["aria-pressed"],"true");
  assert.equal(page.element("door-position-state").textContent,"Not currently checking door position");
  assert.equal(page.element("stop-button").disabled,false);
  assert.equal(page.posts.length,0);
});

test("disabled clearance prevents clear but still permits muting state speech",async()=>{
  const page=app();
  await page.show(status("open_clear",{clearance_enabled:false,door_state:"open",door_confidence:.99,door_view_match:true,
    model:{available:true,door_model:{available:true,thresholds:{min_confidence:.9}}}}));
  assert.equal(page.element("detection-result")["data-state"],"unknown");
  assert.equal(page.element("clearance-disabled-summary").textContent,"More training data is needed. Clearance cues disabled.");
  assert.equal(page.element("detection-state").textContent,"Obstacle detection unavailable");
  assert.equal(page.element("detection-confidence").textContent,"Clearance cues disabled");
  assert.match(page.element("detection-audio-status").textContent,/Assessment unavailable/);
  assert.doesNotMatch(page.element("detection-audio-status").textContent,/Happy cue/);
  assert.equal(page.element("detection-audio-enabled").disabled,false);
  assert.equal(page.element("detection-audio-enabled").checked,true);
  assert.equal(page.element("detect-mode-button").textContent,"Door position only");
  assert.equal(page.element("door-position-state").textContent,"Door open");
  page.element("detection-audio-enabled").checked=false;
  page.element("detection-audio-enabled").fire("change");await flush();
  assert.equal(page.posts.length,1);
  assert.deepEqual(page.posts[0].payload,{audio_enabled:false});
});

test("independent closed-door status is separate from disabled obstacle assessment and expires on disconnect",async()=>{
  const page=app();
  await page.show(status("closed",{clearance_enabled:false,door_state:"closed",door_confidence:.99,door_view_match:true,
    model:{available:true,door_model:{available:true,thresholds:{min_confidence:.9}}}}));
  assert.equal(page.element("door-position-state").textContent,"Door closed");
  assert.equal(page.element("detection-state").textContent,"Obstacle detection unavailable");
  assert.equal(page.element("detection-result")["data-state"],"unknown");
  await page.disconnect();
  assert.equal(page.element("clearance-disabled-warning").hidden,false);
  assert.equal(page.element("door-position-state").textContent,"Door position unavailable");
});

test("model-level disabled metadata also blocks clear rendering and stale door position",async()=>{
  const page=app();
  await page.show(status("open_clear",{clearance_enabled:true,door_state:"closed",door_confidence:.99,door_view_match:true,
    frame_age_seconds:4,model:{available:true,clearance_enabled:false,
      clearance_disabled_reason:"Not verified.",door_model:{available:true,thresholds:{min_confidence:.9}}}}));
  assert.equal(page.element("clearance-disabled-warning").hidden,false);
  assert.equal(page.element("door-position-state").textContent,"Door position uncertain");
  assert.equal(page.element("detection-result")["data-state"],"unknown");
});

test("missing or corrupt model is unavailable without claiming failed verification",async()=>{
  const page=app();
  for (const reason of ["No trained model is installed.","Model could not be loaded: invalid JSON."]) {
    await page.show(status("open_clear",{clearance_enabled:false,
      model:{available:false,error:reason}}));
    assert.equal(page.element("clearance-disabled-warning").hidden,false);
    assert.equal(page.element("clearance-disabled-title").textContent,"Obstacle detection unavailable.");
    assert.equal(page.element("clearance-disabled-summary").textContent,"Clearance cues disabled.");
    assert.equal(page.element("clearance-disabled-reason").textContent,reason);
    assert.ok(page.element("detection-description").textContent.includes(reason));
    assert.doesNotMatch(page.element("detection-description").textContent,/failed verification|More training/);
    assert.equal(page.element("detection-result")["data-state"],"unknown");
    assert.equal(page.element("detection-audio-enabled").disabled,false);
    assert.equal(page.element("detection-audio-enabled").checked,true);
  }
});

test("door-first status shows clearance skipped until the door is confirmed open",async()=>{
  const page=app();
  const model={available:true,pipeline:"door_position_then_clearance",door_model:{available:true,thresholds:{min_confidence:.9}},
    clearance_model:{available:true,approach:"clear_only"}};
  const overrides={model,door_state:"closed",door_confidence:.99,door_view_match:true,clearance_evaluated:false};
  await page.show(status("closed",overrides));
  assert.equal(page.element("clearance-stage").hidden,false);
  assert.match(page.element("clearance-stage").textContent,/skipped: door closed/);
  assert.equal(page.element("detection-confidence").textContent,"Door-position model only");
  await page.show(status("unknown",{...overrides,door_state:"unknown",door_view_match:false}));
  assert.equal(page.element("clearance-stage").textContent,"Waiting for confirmed open door");
  await page.show(status("open_clear",{...overrides,door_state:"open",clearance_evaluated:true,clearance_assessment:"clear"}));
  assert.equal(page.element("clearance-stage").textContent,"Matches learned clear scenes");
  assert.equal(page.element("detection-confidence").textContent,"Learned clear-scene match");
  assert.doesNotMatch(page.element("detection-confidence").textContent,/%/);
  await page.disconnect();
  assert.equal(page.element("clearance-stage").textContent,"Clear-path check unavailable");
});
