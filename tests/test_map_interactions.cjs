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
const student={name:'Example Student',school:'TEST',grade:'JK',flags:['met_at_bus'],notes:[]};
const run={stops:[{seq:1,name:'Example Road AT Demo Road',time:'07:00',load:1,students:[student],map:{coordinates:[-76,45]}},{seq:2,name:'Example Road AT Test Road',time:'07:05',load:0,students:[],map:{coordinates:[-75.99,45.01]}}],map:{located_stops:2,total_stops:2,context:[],segments:[]}};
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
 svg.onpointermove({clientX:90,clientY:70});const after=box();
 assert(Math.abs(after[0]-(before[0]-40*scale))<1e-8);assert(Math.abs(after[1]-(before[1]-20*scale))<1e-8);fixedMarkers();svg.onpointerup();
}
markers[0].onclick();const popup=all.find(n=>n.className==='map-popup');
assert.equal(popup.hidden,false);assert(descendants(popup).some(n=>n.textContent==='Example Student'));
console.log('PASS: wheel, buttons, reset, pan, portrait/landscape marker sizing and student popup');
run.stops[0].map.status='distance_inferred_candidate';
run.stops[0].map.inference={anchor_stop:2,backwards:true,evidence:[{road:'Example Road',distance_raw:'404.14 m',direction:'SE'}]};
const inferred=context.window.routeMap(run,'zh'),inferredNodes=descendants(inferred);
inferredNodes.find(n=>n.attrs.class==='stop-marker distance-inferred').onclick();
const inferredPopup=inferredNodes.find(n=>n.className==='map-popup');
assert(descendants(inferredPopup).some(n=>n.textContent==='按路书距离和走向推算 · 待人工确认'));
assert(descendants(inferredPopup).some(n=>n.textContent==='Example Road · 404.14 m · SE'));
console.log('PASS: inferred stop popup preserves student details and displays source distances/direction');

run.stops[0].map.location_comparison={state:'positions_differ',reference_coordinates:[-76.001,45.001],route_book_coordinates:run.stops[0].map.coordinates,distance_m:143.6,policy:'route_book_is_plan_authority'};
const comparison=context.window.routeMap(run,'zh'),comparisonNodes=descendants(comparison);
comparisonNodes.find(n=>n.attrs.class==='stop-marker distance-inferred').onclick();
const comparisonPopup=comparisonNodes.find(n=>n.className==='map-popup');
assert(descendants(comparisonPopup).some(n=>n.textContent==='定位不一致'));
assert(descendants(comparisonPopup).some(n=>n.textContent==='两点相距: 143.6 m'));
assert(comparisonNodes.some(n=>n.attrs.class==='reference-marker'));
console.log('PASS: source mismatch, separate map reference marker and distance are visible');
run.stops[0].map.status='ambiguous';delete run.stops[0].map.coordinates;
run.stops[0].map.location_comparison={state:'route_book_ambiguous',reference_coordinates:[-76.001,45.001],route_book_candidates:[[-76,45],[-75.999,45.001]],policy:'route_book_is_plan_authority'};
const multi=context.window.routeMap(run,'zh'),multiNodes=descendants(multi);
assert.equal(multiNodes.filter(n=>n.attrs.class==='book-candidate-marker').length,2);
assert.equal(multiNodes.filter(n=>n.attrs.class==='reference-marker').length,1);
console.log('PASS: multiple book candidates and reference are separately visible without default GPS selection');
