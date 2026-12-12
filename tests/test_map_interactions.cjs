// Run with: node tests/test_map_interactions.cjs
// Exercise the renderer's public controls with a minimal DOM, without student data.
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
let viewport={width:900,height:520},frames=[],observers=[];
class Element {
 constructor(tag){this.tag=tag;this.children=[];this.attrs={};this.events={};this.isConnected=true;}
 append(...items){this.children.push(...items);}
 replaceChildren(...items){this.children=items;}
 setAttribute(key,value){this.attrs[key]=String(value);}
 addEventListener(name,callback,options){this.events[name]={callback,options};}
 getBoundingClientRect(){return {...viewport,left:0,top:0};}
 getScreenCTM(){throw new Error('Marker sizing must not depend on an SVG matrix read');}
 setPointerCapture(){}
 scrollIntoView(){}
}
const context={window:{},document:{createElement:tag=>new Element(tag),createElementNS:(_,tag)=>new Element(tag)},requestAnimationFrame:fn=>frames.push(fn),ResizeObserver:class {constructor(callback){this.callback=callback;observers.push(this);}observe(){}disconnect(){}}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../backend/web/map.js'),'utf8'),context);
const summary={total:1,met_at_bus:{JK:1,SK:0,OTHER:0}};  // the browser only ever gets counts
const run={stops:[{seq:1,name:'Example Road AT Demo Road',time:'07:00',load:1,student_summary:summary,map:{coordinates:[-76,45]}},{seq:2,name:'Example Road AT Test Road',time:'07:05',load:0,students:[],map:{coordinates:[-75.99,45.01]}}],map:{located_stops:2,total_stops:2,context:[],segments:[]}};
const section=context.window.routeMap(run,'zh');frames.forEach(fn=>fn());
function descendants(root){return [root,...root.children.flatMap(descendants)];}
const all=descendants(section),svg=all.find(n=>n.tag==='svg'),markers=all.filter(n=>n.attrs.class==='stop-marker'),controls=all.find(n=>n.className==='map-controls');
const box=()=>svg.attrs.viewBox.split(' ').map(Number);
function fixedMarkers(){
 const view=box(),screenScale=Math.min(viewport.width/view[2],viewport.height/view[3]);
 for(const marker of markers){
   const compensation=Number(marker.attrs.transform.match(/scale\(([^)]+)\)/)[1]);
   const circle=marker.children.find(n=>n.tag==='circle');
   assert(Math.abs(screenScale*compensation*Number(circle.attrs.r)-14)<1e-8,'circle radius must remain 14 CSS pixels');
   assert(Math.abs(screenScale*compensation*13-13)<1e-8,'number text must remain 13 CSS pixels');
 }
}
function wheel(deltaY){let prevented=false;svg.events.wheel.callback({deltaY,preventDefault(){prevented=true;}});assert(prevented);fixedMarkers();}
assert.equal(svg.events.wheel.options.passive,false);
fixedMarkers();
for(let i=0;i<8;i++)wheel(-1);
for(let i=0;i<12;i++)wheel(1);
for(let i=0;i<5;i++){controls.children[0].onclick();fixedMarkers();}
controls.children[1].onclick();fixedMarkers();controls.children[2].onclick();fixedMarkers();
assert.deepEqual(box(),[0,0,900,520]);
for(const size of [{width:375,height:400},{width:844,height:360}]){
 viewport=size;observers.forEach(observer=>observer.callback());fixedMarkers();wheel(-1);controls.children[0].onclick();fixedMarkers();
 const before=box(),scale=Math.max(before[2]/viewport.width,before[3]/viewport.height);
 svg.onpointerdown({target:{closest:()=>null},clientX:50,clientY:50,pointerId:1});
 svg.onpointermove({pointerId:1,clientX:90,clientY:70});const after=box();
 assert(Math.abs(after[0]-(before[0]-40*scale))<1e-8);assert(Math.abs(after[1]-(before[1]-20*scale))<1e-8);fixedMarkers();svg.onpointerup();
}
markers[0].onclick();const popup=all.find(n=>n.className==='map-popup');
assert.equal(popup.hidden,false);assert(descendants(popup).some(n=>/JK 1/.test(n.textContent||'')));
console.log('PASS: wheel, buttons, reset, pan, portrait/landscape marker sizing and student popup');
// Two fingers spread to zoom, then one remaining finger pans without a jump.
viewport={width:375,height:440};controls.children[2].onclick();observers.forEach(o=>o.callback());
const target={closest:()=>null};
svg.onpointerdown({target,pointerId:11,clientX:100,clientY:200,button:0});
svg.onpointerdown({target,pointerId:12,clientX:200,clientY:200,button:0});
svg.onpointermove({pointerId:11,clientX:50,clientY:200});
svg.onpointermove({pointerId:12,clientX:250,clientY:200});
assert(Math.abs(box()[2]-450)<1e-8,'spreading fingers doubles map magnification');fixedMarkers();
svg.onpointerup({pointerId:12});const afterPinch=box();svg.onpointermove({pointerId:11,clientX:70,clientY:210});
assert.equal(box()[2],afterPinch[2]);assert.notEqual(box()[0],afterPinch[0]);fixedMarkers();svg.onpointerup({pointerId:11});
for(let i=0;i<30;i++){controls.children[0].onclick();fixedMarkers();}
assert(box()[2]<1,'zoom reaches far beyond the old width=60 cap');
controls.children[2].onclick();assert.deepEqual(box(),[0,0,900,520]);
console.log('PASS: pinch zoom, pinch-to-pan transition, deeper zoom and fixed-size labels');
run.stops[0].map.status='distance_inferred_candidate';
run.stops[0].map.inference={anchor_stop:2,backwards:true,evidence:[{road:'Example Road',distance_raw:'404.14 m',direction:'SE'}]};
const inferred=context.window.routeMap(run,'zh'),inferredNodes=descendants(inferred);
inferredNodes.find(n=>n.attrs.class==='stop-marker distance-inferred').onclick();
const inferredPopup=inferredNodes.find(n=>n.className==='map-popup');
assert(descendants(inferredPopup).some(n=>n.textContent==='按路书距离和走向推算 · 待人工确认'));
assert(descendants(inferredPopup).some(n=>n.textContent==='Example Road · 404.14 m · SE'));
console.log('PASS: inferred stop popup keeps the student counts and displays source distances/direction');

run.stops[0].map.location_comparison={state:'positions_differ',reference_coordinates:[-76.001,45.001],route_book_coordinates:run.stops[0].map.coordinates,distance_m:143.6,policy:'route_book_is_plan_authority'};
const comparison=context.window.routeMap(run,'zh'),comparisonNodes=descendants(comparison);
comparisonNodes.find(n=>n.attrs.class==='stop-marker distance-inferred').onclick();
const comparisonPopup=comparisonNodes.find(n=>n.className==='map-popup');
assert(descendants(comparisonPopup).some(n=>n.textContent==='定位不一致'));
assert(descendants(comparisonPopup).some(n=>n.textContent==='两点相距: 143.6 m'));
assert(comparisonNodes.some(n=>n.attrs.class?.startsWith('reference-marker')));
console.log('PASS: source mismatch, separate map reference marker and distance are visible');
run.stops[0].map.status='ambiguous';delete run.stops[0].map.coordinates;
run.stops[0].map.location_comparison={state:'route_book_ambiguous',reference_coordinates:[-76.001,45.001],route_book_candidates:[[-76,45],[-75.999,45.001]],policy:'route_book_is_plan_authority'};
const multi=context.window.routeMap(run,'zh'),multiNodes=descendants(multi);
assert.equal(multiNodes.filter(n=>n.attrs.class==='book-candidate-marker').length,2);
assert.equal(multiNodes.filter(n=>n.attrs.class?.startsWith('reference-marker')).length,1);
console.log('PASS: multiple book candidates and reference are separately visible without default GPS selection');

// Agreement tolerance changes presentation, never the planned coordinate source.
run.stops[0].map.coordinates=[-76,45];run.stops[0].map.status='distance_inferred_candidate';
for(const [distance,level] of [[25,'match'],[80,'review'],[120,'large']]){
 run.stops[0].map.location_comparison={state:'positions_differ',reference_coordinates:[-76,45+distance/111195],route_book_coordinates:[-76,45],distance_m:distance,policy:'route_book_is_plan_authority'};
 const result=context.window.routeMap(run,'zh'),nodes=descendants(result);
 nodes.find(n=>n.attrs.class==='stop-marker distance-inferred').onclick();
 assert(nodes.find(n=>n.className==='map-popup').children.some(n=>n.className==='location-conflict '+level));
 assert.equal(nodes.filter(n=>n.attrs.class?.startsWith('reference-marker')).length,level==='match'?0:1);
}
run.map.segments=[{from_stop:1,to_stop:2,candidate_paths:[{coordinates:[[-76,45],[-75.99,45.01]],from_candidate:'1a',to_candidate:'2'}]}];
assert(descendants(context.window.routeMap(run,'zh')).some(n=>n.attrs.class==='ambiguous-road'));
console.log('PASS: 30/100 metre classifications and unconfirmed dashed road alternatives');
const schoolPending={stops:[run.stops[0],{seq:7,name:'Example School ACC',students:[],map:{status:'school_access_pending',reason:'school_stop_distance_needed'}}],map:{located_stops:1,total_stops:2,context:[],segments:[{from_stop:1,to_stop:7,status:'partial_school_approach',reason:'school_stop_or_access_not_verified',partial_coordinates:[[-76,45],[-75.99,45.01]]}]}};
const schoolView=context.window.routeMap(schoolPending,'zh'),schoolElements=descendants(schoolView);
assert.equal(schoolElements.filter(e=>e.attrs.class?.includes('stop-marker')).length,1);
assert.equal(schoolElements.filter(e=>e.attrs.class==='candidate-road partial-school-road').length,1);
assert(schoolElements.some(e=>String(e.textContent||'').includes('不采用停车场旧坐标')));
assert(schoolElements.some(e=>String(e.textContent||'').includes('仅显示有路书依据的校外路段')));
assert(schoolElements.some(e=>String(e.textContent||'').includes('需核对: 1')));
console.log('PASS: unconfirmed school stop has no guessed marker, public-road prefix remains visible and campus gap is explained');
const schoolWithEvidence={stops:[{seq:7,name:'Example School ACC',students:[],map:{coordinates:[-76,45],status:'distance_inferred_candidate',distance_review_required:true,school_approach:{expected_m:200,matched_m:201,deviation_m:1,per_road:[{road:'Example Road',expected_m:90,matched_m:124,deviation_m:34}],distance_warnings:[{road:'Example Road',expected_m:90,matched_m:124,deviation_m:34}]}}}],map:{located_stops:1,total_stops:1,context:[],segments:[]}};
const schoolEvidenceView=context.window.routeMap(schoolWithEvidence,'zh');
assert(descendants(schoolEvidenceView).some(e=>String(e.textContent||'').includes('部分道路距离与路书不一致')));
assert(descendants(schoolEvidenceView).some(e=>String(e.textContent||'').includes('路书 90 m · 地图路网 124 m')));
const schoolMarker=descendants(schoolEvidenceView).find(e=>e.attrs.class?.startsWith('stop-marker'));
schoolMarker.onclick();
assert(descendants(schoolEvidenceView).some(e=>String(e.textContent||'').includes('路书 90 m · 地图路网 124 m')));
console.log('PASS: school candidate preserves marker and exposes per-road distance mismatches rather than hiding them behind a matching total');
// PM run: the school is located from the next stop. Failed junctions are explained, never silently dropped.
const has=(root,text)=>descendants(root).some(e=>String(e.textContent||'').includes(text));
const noSchool={stops:[{seq:1,name:'Example School ACC',students:[],map:{status:'school_access_pending',reason:'school_stop_distance_needed',school_inference:{kind:'departure',reason:'no_candidate',candidates:[],attempts:[
 {exit_coordinates:[-76,45],expected_m:2225,matched_m:2228,tolerance_m:49.5,reason:'entrance_only'},
 {exit_coordinates:[-76.001,45],expected_m:2225,matched_m:2304,tolerance_m:49.5,reason:'distance_far'}]}}}],map:{located_stops:0,total_stops:1,context:[],segments:[]}};
const noSchoolView=context.window.routeMap(noSchool,'zh');
assert(has(noSchoolView,'学校位置没有推算出来'));
assert(has(noSchoolView,'校内道路在这里是单向入口，校车不能从这里出校'));
assert(has(noSchoolView,'地图 2304 米，路书 2225 米，相差 79 米（容差 ±49.5 米）'));
const departure={stops:[{seq:1,name:'Example School ACC',students:[],map:{coordinates:[-76,45],status:'distance_inferred_candidate',distance_review_required:true,school_inference:{kind:'departure',reason:'outside_tolerance',attempts:[{exit_coordinates:[-76,45],expected_m:2225,matched_m:2304,tolerance_m:49.5,reason:'distance'}]},
 school_departure:{expected_m:2225,matched_m:2304,deviation_m:79,outside_tolerance:true,per_road:[],distance_warnings:[]}}}],map:{located_stops:1,total_stops:1,context:[],segments:[]}};
const departureView=context.window.routeMap(departure,'en');
assert(has(departureView,'outside the tolerance; the school position is a review candidate only'));
assert(descendants(departureView).some(e=>e.attrs.class?.startsWith('stop-marker')));
console.log('PASS: school back-inference keeps a candidate outside the tolerance and lists why each junction was not used');
const library={stops:[{seq:1,name:'Example School ACC',students:[],map:{coordinates:[-76,45],status:'fixed_position',source:'library',reason:'point_not_on_route_book_road',confirmed_at:'2026-12-01 10:00:00'}}],map:{located_stops:1,total_stops:1,context:[],segments:[]}};
const libraryView=context.window.routeMap(library,'zh'),libraryMarker=descendants(libraryView).find(e=>e.attrs.class?.startsWith('stop-marker'));
assert(libraryMarker);libraryMarker.onclick();
assert(has(libraryView,'位置库中人工确认过的位置（候选）'));
assert(has(libraryView,'这个位置不在本次路书写的道路上'));
console.log('PASS: a library position in the upload preview stays visible as a candidate even when it does not fit the route book');
// Street names appear as the map is zoomed in: a label shows once its road piece is long enough on screen.
{
 viewport={width:900,height:520};frames.length=0;
 const labelled={stops:[{seq:1,name:'A',students:[],map:{coordinates:[-76,45]}},{seq:2,name:'B',students:[],map:{coordinates:[-75.9,45.05]}}],
  map:{located_stops:2,total_stops:2,context:[],segments:[],labels:[{name:"Shirley's Brook Drive",coordinates:[-75.9995,45.0002],along:[[-76,45],[-75.999,45.0004]]}]}};
 const view=context.window.routeMap(labelled,'zh');frames.forEach(fn=>fn());
 const els=descendants(view),text=els.find(e=>e.attrs.class==='road-label'),plus=els.find(e=>e.className==='map-controls').children[0];
 assert.equal(text.textContent,"Shirley's Brook Drive");
 assert.equal(text.attrs.visibility,'hidden');                  // whole route: too short to read
 for(let i=0;i<20;i++)plus.onclick();
 assert.equal(text.attrs.visibility,'visible');                 // zoomed in: the name is shown along the road
 assert(/rotate\(/.test(text.attrs.transform));
 console.log('PASS: street names appear along their roads when zoomed in');
}
// The line legend lists only the line styles drawn on this map.
{
 frames.length=0;
 const bridged={stops:[{seq:1,name:'A',students:[],map:{coordinates:[-76,45]}},{seq:2,name:'B',students:[],map:{coordinates:[-75.99,45.01]}}],
  map:{located_stops:2,total_stops:2,context:[],segments:[{from_stop:1,to_stop:2,coordinates:[[-76,45],[-75.99,45.01]],bridge:{coordinates:[[-76,45],[-75.995,45.005]]}}]}};
 const view=context.window.routeMap(bridged,'zh');frames.forEach(fn=>fn());
 const legend=descendants(view).find(e=>e.className==='line-legend');
 const items=legend.children.map(li=>li.children[1].textContent);
 assert.equal(items.length,2);
 assert(items[0].startsWith('按路书走通'));
 assert(items[1].startsWith('导航补齐'));
 const plain=context.window.routeMap({stops:[],map:{located_stops:0,total_stops:0,context:[],segments:[]}},'zh');
 assert(!descendants(plain).some(e=>e.className==='line-legend'));
 console.log('PASS: the legend lists only the line styles on the map');
}

// Same place (PRD 7.4.5): two school stops with no driving step between them are one marker.
{
 frames.length=0;
 const at=[-76,45];
 const schools={stops:[{seq:1,name:'SAMPLE HIGH SCHOOL ACC',load:9,students:[],map:{coordinates:at}},
   {seq:2,name:'SAMPLE INTERMEDIATE SCHOOL ACC',load:33,students:[],map:{coordinates:at,same_place_as:1}},
   {seq:3,name:'1 EXAMPLE RD',load:1,students:[],map:{coordinates:[-75.99,45.01]}}],
  map:{located_stops:3,total_stops:3,context:[],segments:[]}};
 const view=context.window.routeMap(schools,'zh');frames.forEach(fn=>fn());
 const all=descendants(view),marks=all.filter(n=>(n.attrs.class||'').startsWith('stop-marker'));
 assert.equal(marks.length,2);
 const shared=marks.find(m=>m.attrs.class.includes('same-place'));
 assert.equal(shared.children.find(n=>n.tag==='text').textContent,'1·2');
 assert.match(shared.attrs['aria-label'],/同一地点 · 第 1、2 站 · 共 42 人/);
 shared.onclick();
 const popup=all.find(n=>n.className==='map-popup');
 assert(descendants(popup).some(n=>n.textContent==='同一地点 · 第 1、2 站 · 共 42 人'));
 assert(descendants(popup).some(n=>n.textContent==='2. SAMPLE INTERMEDIATE SCHOOL ACC · 33'));
 assert(all.some(n=>n.tag==='button'&&/^2\. SAMPLE INTERMEDIATE SCHOOL ACC · 同一地点 \(1\)$/.test(n.textContent||'')));
 console.log('PASS: same-place stops share one marker that lists every stop and the riders together');
}
