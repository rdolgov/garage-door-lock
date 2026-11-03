const {test} = require('node:test');
const assert = require('node:assert/strict');
const {decide,observe} = require('./static/model-explorer.js');
const {convolve,poolQuadrants} = require('./static/model-guide.js');
const d = {door:{min_confidence:.95,max_reference_rms_by_class:{open:.8683986796164493,closed:.720777990722852}},thresholds:{fusion:.689489135839266,veto:.3,clear_max:.5,blocked_min:.500001},policy:{clear_samples:3,max_frame_age_seconds:3}};
const clear = {open:.99,distance:.2,fusion:.1,guard:.1,age:.5,valid:true};
test('Closed and unconfirmed door skip clearance, regardless of forest values',()=>{
  assert.equal(decide({...clear,open:.01,fusion:1,guard:1},d).state,'closed');
  assert.equal(decide({...clear,open:.8},d).state,'unknown');
  assert.equal(decide({...clear,distance:.9},d).state,'unknown');
  assert.equal(decide({...clear,open:.01,distance:.8},d).state,'unknown');
  assert.equal(decide({...clear,valid:false},d).state,'unknown');
});
test('Both exact boundaries, tiny unconfirmed interval and veto are preserved',()=>{
  assert.equal(decide({...clear,fusion:d.thresholds.fusion},d).state,'open_clear');
  assert.equal(decide({...clear,guard:.3},d).state,'open_blocked');
  assert.equal(decide({...clear,fusion:1},d).state,'open_blocked');
  const tiny=decide({...clear,fusion:d.thresholds.fusion*1.000001},d);
  assert.equal(tiny.state,'unknown');
  assert.equal(observe(tiny,.5,2,d.policy).state,'open_blocked');
});
test('Freshness and three successive accepted Clear frames match policy',()=>{
  const raw=decide(clear,d);let out={count:0};
  for(let i=1;i<=3;i++){out=observe(raw,.5,out.count,d.policy);assert.equal(out.count,i);assert.equal(out.state,i===3?'open_clear':'unknown');}
  const stale=observe(raw,3.001,out.count,d.policy);
  assert.equal(stale.state,'unknown');assert.equal(stale.count,0);
  assert.equal(observe(raw,3,2,d.policy).state,'open_clear');
  for(const state of ['closed','unknown','open_blocked']) assert.equal(observe({state,skipped:true},.5,2,d.policy).count,0);
  assert.equal(observe(decide({...clear,guard:.3},d),.5,2,d.policy).state,'open_blocked');
});
test('Non-finite evidence never produces Clear',()=>{
  for(const field of ['open','distance','fusion','guard','age'])assert.equal(decide({...clear,[field]:NaN},d).state,'unknown');
});
test('The illustrative sliding filter responds to the matching edge direction',()=>{
  const picture=Array.from({length:6},()=>[0,0,0,1,1,1]);
  const vertical=[[-1,0,1],[-1,0,1],[-1,0,1]],horizontal=[[-1,-1,-1],[0,0,0],[1,1,1]];
  assert.deepEqual(convolve(picture,vertical),Array.from({length:4},()=>[0,3,3,0]));
  assert.deepEqual(convolve(picture,horizontal),Array.from({length:4},()=>[0,0,0,0]));
  assert.deepEqual(convolve(Array.from({length:6},()=>Array(6).fill(.5)),vertical),Array.from({length:4},()=>[0,0,0,0]));
});
test('The pooling illustration keeps quadrant position, average and peak distinct',()=>{
  assert.deepEqual(poolQuadrants([[0,0,1,1],[0,4,1,3],[2,2,0,0],[2,6,0,8]]),[{mean:1,max:4},{mean:1.5,max:3},{mean:3,max:6},{mean:2,max:8}]);
});
