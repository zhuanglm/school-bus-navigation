'use strict';
// Source strings always use textContent. No remote geocoder or map tiles receive rider data.
window.routeStudentCard=function(student,lang){
 const labels={zh:{school:'学校',grade:'年级',flags:'接送标记'},en:{school:'School',grade:'Grade',flags:'Pickup flags'},fr:{school:'École',grade:'Niveau',flags:'Indications'}}[lang]||{school:'School',grade:'Grade',flags:'Pickup flags'};
 const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
 const highlight=text=>{const span=node('span');for(const part of String(text).split(/(\b(?:JK|SK|Met\s+at\s+(?:the\s+)?Bus)\b)/gi)){if(!part)continue;span.append(node('span',part,/^(?:JK|SK|Met\s+at\s+(?:the\s+)?Bus)$/i.test(part)?'student-alert':undefined));}return span;};
 const box=node('div',undefined,'student-card');box.append(node('strong',student.name));
 const info=node('p',`${labels.school}: ${student.school||'—'} · ${labels.grade}: `);info.append(highlight(student.grade||'—'));box.append(info);
 if(student.flags?.length){const line=node('p',`${labels.flags}: `);student.flags.forEach((flag,index)=>{if(index)line.append(node('span',', '));const text=flag==='met_at_bus'?'* Met at Bus':flag==='bus_patroller'?'^ Bus Patroller':flag;line.append(node('span',text,flag==='met_at_bus'?'student-alert':undefined));});box.append(line);}
 for(const note of student.notes||[]){const line=node('p',undefined,'student-note');line.append(highlight(note));box.append(line);}
 return box;
};
window.routeMap=function(run,lang){
 const labels={zh:{title:'站点与路书候选路线',summary:'已定位',missing:'未定位',candidate:'候选路线，待人工核对；转向限制和校车通行条件尚未完整验证。',gap:'无法还原的路段不会用直线连接。',empty:'当前本地地图中没有可定位站点。请核对站名及地图覆盖范围。',students:'学生列表',none:'该站没有学生明细',close:'关闭',name:'姓名',grade:'年级',school:'学校',notes:'备注',flags:'接送标记',reset:'全线',choose:'选择站点查看学生列表',source:'© OpenStreetMap contributors · ODbL',reason:'需核对',time:'计划时间'},en:{title:'Stops and route-book candidates',summary:'Located',missing:'Unlocated',candidate:'Candidate only. Turn and bus-access restrictions are not fully verified.',gap:'Unresolved legs are not joined by straight lines.',empty:'No stops located in the local map. Check names and coverage.',students:'Students',none:'No student details at this stop',close:'Close',name:'Name',grade:'Grade',school:'School',notes:'Notes',flags:'Pickup flags',reset:'Fit route',choose:'Select a stop to view students',source:'© OpenStreetMap contributors · ODbL',reason:'Review needed',time:'Scheduled time'},fr:{title:'Arrêts et tracé candidat',summary:'Localisés',missing:'Non localisés',candidate:'Tracé à vérifier. Restrictions de virage et accès des autobus non entièrement vérifiés.',gap:'Les tronçons non résolus ne sont pas reliés par des lignes droites.',empty:'Aucun arrêt localisé. Vérifier les noms et la couverture.',students:'Élèves',none:'Aucun détail élève à cet arrêt',close:'Fermer',name:'Nom',grade:'Niveau',school:'École',notes:'Remarques',flags:'Indications',reset:'Tout voir',choose:'Sélectionner un arrêt pour voir les élèves',source:'© OpenStreetMap contributors · ODbL',reason:'À vérifier',time:'Heure prévue'}}[lang];
 const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
 const svgNode=(tag,attrs)=>{const n=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [k,v] of Object.entries(attrs||{}))n.setAttribute(k,v);return n;};
 const section=node('section',undefined,'route-map');section.append(node('h3',labels.title));
 const mapping=run.map||{located_stops:0,total_stops:run.stops.length,segments:[],context:[]};
 section.append(node('p',`${labels.summary}: ${mapping.located_stops}/${mapping.total_stops}. ${labels.candidate} ${labels.gap}`,'map-note'));
 const controls=node('div',undefined,'map-controls');section.append(controls);
 const frame=node('div',undefined,'map-frame');section.append(frame);
 const svg=svgNode('svg',{viewBox:'0 0 900 520',role:'img','aria-label':labels.title,tabindex:'0'});frame.append(svg);
 const popup=node('div',undefined,'map-popup');popup.hidden=true;popup.setAttribute('role','region');popup.setAttribute('aria-label',labels.students);frame.append(popup);
 const inferenceLabel={zh:'按路书距离和走向推算 · 待人工确认',en:'Inferred from route-book distance and direction · Review required',fr:'Déduit des distances et directions · À confirmer'}[lang];
 const noBookLabel={zh:'尚无可采用的路书候选；地图点仅作为参考，不作为默认停靠点。',en:'No usable route-book candidate yet. The map point remains a reference, not the default stop.',fr:'Aucun candidat exploitable du document ; le point cartographique reste une référence.'}[lang];
 const comparisonLabels={zh:{title:'定位不一致',reference:'地图／门牌参考点',plan:'路书推算候选点',distance:'两点相距',policy:'计划以路书为准；地图参考点不默认作为停靠点。候选仍待人工核对。',ambiguous:'地图几何下存在多个路书推算候选，待核对。',legend:'红色空心点＝地图参考；棕色点＝路书推算候选。',refShort:'参考'},en:{title:'Location discrepancy',reference:'Map/address reference',plan:'Route-book candidate',distance:'Separation',policy:'The route book is the plan authority; map references are not default stops. Review required.',ambiguous:'Multiple route-book candidates on map geometry require review.',legend:'Red hollow: map reference; brown: route-book candidate.',refShort:'Ref'},fr:{title:'Écart de localisation',reference:'Référence cartographique',plan:'Candidat du document',distance:'Distance',policy:'Le document définit le trajet ; la référence cartographique ne remplace pas l’arrêt. À vérifier.',ambiguous:'Plusieurs candidats nécessitent une vérification.',legend:'Cercle rouge : référence ; brun : candidat du document.',refShort:'Réf'}}[lang];
 const coordinate=p=>`${p[1].toFixed(6)}, ${p[0].toFixed(6)}`;
 const showStop=stop=>{popup.hidden=false;popup.replaceChildren();const close=node('button','×','popup-close');close.type='button';close.setAttribute('aria-label',labels.close);close.onclick=()=>{popup.hidden=true;};popup.append(close,node('h4',`${stop.seq}. ${stop.name}`),node('p',`${labels.time}: ${stop.time||'—'} · ${stop.load??'—'}`));
   const comparison=stop.map?.location_comparison;
   if(comparison && ['positions_differ','route_book_ambiguous','route_book_unavailable'].includes(comparison.state)){
     const box=node('section',undefined,'location-conflict');box.append(node('strong',comparison.state==='route_book_unavailable'?labels.reason:comparisonLabels.title));if(comparison.state==='route_book_unavailable')box.append(node('p',noBookLabel));
     if(comparison.reference_coordinates)box.append(node('p',`${comparisonLabels.reference}: ${coordinate(comparison.reference_coordinates)}`));
     if(comparison.route_book_coordinates)box.append(node('p',`${comparisonLabels.plan}: ${coordinate(comparison.route_book_coordinates)}`));
     if(comparison.distance_m!=null)box.append(node('p',`${comparisonLabels.distance}: ${comparison.distance_m} m`));
     if(comparison.state==='route_book_ambiguous'){box.append(node('p',comparisonLabels.ambiguous));for(const [index,point] of comparison.route_book_candidates.entries())box.append(node('p',`${comparisonLabels.plan} ${index+1}: ${coordinate(point)}`));}
     box.append(node('p',comparisonLabels.policy));popup.append(box);
   }
   if(stop.map?.status==='distance_inferred_candidate'){
     popup.append(node('p',inferenceLabel,'inference-note'));
     const proof=stop.map.inference;
     if(proof){popup.append(node('p',`${proof.backwards?'←':'→'} ${proof.anchor_type==='turn_intersection'?proof.anchor_roads.join(' × '):'#'+proof.anchor_stop}`));for(const step of proof.evidence)popup.append(node('p',`${step.road} · ${step.distance_raw||step.expected_m+' m'} · ${step.direction||'—'}`,'inference-evidence'));}
   }
   if(!stop.students.length)popup.append(node('p',labels.none));
   for(const student of stop.students)popup.append(window.routeStudentCard(student,lang));
   if(!stop.map?.coordinates)popup.append(node('p',`${labels.reason}: ${stop.map?.reason||'map_unavailable'}`,'error'));
 };
 const points=run.stops.filter(s=>s.map?.coordinates);const references=run.stops.filter(s=>s.map?.location_comparison?.reference_coordinates && ['positions_differ','route_book_ambiguous','route_book_unavailable'].includes(s.map.location_comparison.state));const alternatives=run.stops.filter(s=>s.map?.location_comparison?.state==='route_book_ambiguous');const locations=[...points.map(s=>s.map.coordinates),...references.map(s=>s.map.location_comparison.reference_coordinates),...alternatives.flatMap(s=>s.map.location_comparison.route_book_candidates)];
 if(locations.length){
   const lat=locations.reduce((n,p)=>n+p[1],0)/locations.length,cos=Math.cos(lat*Math.PI/180);
   let xmin=Math.min(...locations.map(p=>p[0]*cos)),xmax=Math.max(...locations.map(p=>p[0]*cos)),ymin=Math.min(...locations.map(p=>p[1])),ymax=Math.max(...locations.map(p=>p[1]));
   const scale=Math.min(780/Math.max(xmax-xmin,.001),400/Math.max(ymax-ymin,.001)),cx=(xmin+xmax)/2,cy=(ymin+ymax)/2;
   const xy=p=>[450+(p[0]*cos-cx)*scale,260-(p[1]-cy)*scale];
   const layer=svgNode('g');svg.append(layer);
   const line=(coords,cls)=>{const path=svgNode('polyline',{points:coords.map(p=>xy(p).join(',')).join(' '),class:cls,fill:'none','vector-effect':'non-scaling-stroke'});layer.append(path);};
   for(const coords of mapping.context)line(coords,'context-road');
   for(const segment of mapping.segments)if(segment.coordinates)line(segment.coordinates,'candidate-road');
   const markers=[];
   for(const stop of points){const [x,y]=xy(stop.map.coordinates),group=svgNode('g',{class:'stop-marker'+(stop.map.status==='distance_inferred_candidate'?' distance-inferred':''),role:'button',tabindex:'0','aria-label':`${stop.seq}. ${stop.name}`});const circle=svgNode('circle',{cx:0,cy:0,r:14});const text=svgNode('text',{x:0,y:5,'text-anchor':'middle'});text.textContent=stop.seq;group.append(circle,text);group.onclick=()=>showStop(stop);group.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();showStop(stop);}};layer.append(group);markers.push({group,x,y});}
   function comparisonMarker(point,stop,label,cls,radius){const [x,y]=xy(point),group=svgNode('g',{class:cls,role:'button',tabindex:'0','aria-label':`${label}. ${stop.name}`});group.append(svgNode('circle',{r:radius}));const text=svgNode('text',{x:cls==='reference-marker'?10:0,y:4,'text-anchor':cls==='reference-marker'?'start':'middle'});text.textContent=label;group.append(text);group.onclick=()=>showStop(stop);group.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();showStop(stop);}};layer.append(group);markers.push({group,x,y});}
   for(const stop of references)comparisonMarker(stop.map.location_comparison.reference_coordinates,stop,`${comparisonLabels.refShort} ${stop.seq}`,'reference-marker',7);
   for(const stop of alternatives)stop.map.location_comparison.route_book_candidates.forEach((point,index)=>comparisonMarker(point,stop,`${stop.seq}${String.fromCharCode(97+index)}`,'book-candidate-marker',12));
   frame.append(node('div','N ↑','map-north'));
   let box=[0,0,900,520];
   const update=()=>{
     svg.setAttribute('viewBox',box.join(' '));
     // Ported from prototype/viewer.html render(): derive marker compensation
     // directly from the view, rather than reading the SVG transformation matrix.
     // Use the viewport dimensions so circles and text also stay fixed on mobile.
     const rect=svg.getBoundingClientRect();
     const markerScale=Math.max(box[2]/(rect.width||900),box[3]/(rect.height||520));
     for(const {group,x,y} of markers)group.setAttribute('transform',`translate(${x} ${y}) scale(${markerScale})`);
   };
   requestAnimationFrame(()=>{
     if(!svg.isConnected)return;
     update();
     const observer=new ResizeObserver(()=>{if(!svg.isConnected){observer.disconnect();return;}update();});
     observer.observe(svg);
   });
   // Reuse the prototype's centred zoom and non-passive wheel handling.
   function zoom(k){const [x,y,w,h]=box;const width=w*k;if(width<60||width>7200)return;box=[x+w*(1-k)/2,y+h*(1-k)/2,width,h*k];update();}
   for(const [label,factor] of [['+',.75],['−',1.333],[labels.reset,0]]){const button=node('button',label);button.type='button';button.onclick=()=>{if(factor)zoom(factor);else{box=[0,0,900,520];update();}};controls.append(button);}
   svg.addEventListener('wheel',e=>{e.preventDefault();zoom(e.deltaY>0?1.12:.89);},{passive:false});
   let drag=null;
   svg.onpointerdown=e=>{if(e.target.closest('.stop-marker,.reference-marker,.book-candidate-marker'))return;drag=[e.clientX,e.clientY,...box];svg.setPointerCapture(e.pointerId);};
   svg.onpointermove=e=>{if(!drag)return;const rect=svg.getBoundingClientRect(),scale=Math.max(drag[4]/rect.width,drag[5]/rect.height);box=[drag[2]-(e.clientX-drag[0])*scale,drag[3]-(e.clientY-drag[1])*scale,drag[4],drag[5]];update();};
   svg.onpointerup=svg.onpointercancel=()=>{drag=null;};
 }else{const text=svgNode('text',{x:25,y:80});text.textContent=labels.empty;svg.append(text);}
 const credit=node('a',labels.source);credit.href='https://www.openstreetmap.org/copyright';credit.target='_blank';credit.rel='noopener';section.append(credit,node('p',labels.choose,'map-note'));if(run.stops.some(s=>s.map?.status==='distance_inferred_candidate'))section.append(node('p',inferenceLabel,'inference-note'));if(references.length||alternatives.length)section.append(node('p',comparisonLabels.legend,'location-legend'));
 const list=node('div',undefined,'map-stop-list');for(const stop of run.stops){const button=node('button',`${stop.seq}. ${stop.name}${stop.map?.coordinates?'':` · ${labels.missing}`}`);button.type='button';button.className=stop.map?.coordinates?'':'unlocated';if(['positions_differ','route_book_ambiguous','route_book_unavailable'].includes(stop.map?.location_comparison?.state)){button.className+=' location-mismatch';button.append(node('span',' · '+(stop.map.location_comparison.state==='route_book_unavailable'?labels.reason:comparisonLabels.title)));}button.onclick=()=>{showStop(stop);frame.scrollIntoView({behavior:'smooth',block:'nearest'});};list.append(button);}section.append(list);
 const gaps=mapping.segments.filter(s=>!s.coordinates);if(gaps.length){const details=node('details');details.append(node('summary',`${labels.reason}: ${gaps.length}`));for(const leg of gaps)details.append(node('p',`${leg.from_stop} → ${leg.to_stop}: ${leg.reason}`));section.append(details);}
 return section;
};
