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
 const schoolLabels={zh:{pending:'学校入口或校内停靠点尚未确定，不采用停车场旧坐标，也不默认停在教学楼门口。',partial:'仅显示有路书依据的校外路段；剩余学校进出与停靠位置待核对。'},en:{pending:'School access or stopping point is unconfirmed. A legacy parking point or building entrance is not used as the stop.',partial:'Only supported public-road approach is shown. The remaining school approach and stop require review.'},fr:{pending:'Accès ou arrêt scolaire non confirmé. Aucun ancien point de stationnement ni entrée du bâtiment utilisé comme arrêt.',partial:'Seule la partie étayée sur voie publique est affichée. Accès scolaire et arrêt à vérifier.'}}[lang];
 const approachLabels={zh:{title:'学校路线为待核对候选：部分道路距离与路书不一致，不代表已确认停靠点。',book:'路书',map:'地图路网',delta:'差异',total:'校外累计距离'},en:{title:'School approach is a review candidate: some road distances differ from the route book. The stop is not confirmed.',book:'Route book',map:'Map geometry',delta:'Difference',total:'Public-road total'},fr:{title:'Accès scolaire candidat à vérifier : certaines distances diffèrent du carnet. Arrêt non confirmé.',book:'Carnet',map:'Carte',delta:'Écart',total:'Total sur voie publique'}}[lang];
 const schoolReasons=new Set(['school_stop_distance_needed','school_access_not_verified','school_stop_or_access_not_verified']);
 const reasonText=reason=>schoolReasons.has(reason)?schoolLabels.pending:reason||'map_unavailable';
 const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
 const svgNode=(tag,attrs)=>{const n=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [k,v] of Object.entries(attrs||{}))n.setAttribute(k,v);return n;};
 const section=node('section',undefined,'route-map');section.append(node('h3',labels.title));
 const mapping=run.map||{located_stops:0,total_stops:run.stops.length,segments:[],context:[]};
 section.append(node('p',`${labels.summary}: ${mapping.located_stops}/${mapping.total_stops}. ${labels.candidate} ${labels.gap}`,'map-note'));
 for(const stop of run.stops.filter(s=>s.map?.distance_review_required)){
   const evidence=stop.map.school_approach,notice=node('details',undefined,'inference-note');notice.append(node('summary',`${stop.seq}. ${approachLabels.title}`));
   for(const row of evidence.distance_warnings)notice.append(node('p',`${row.road}: ${approachLabels.book} ${row.expected_m} m · ${approachLabels.map} ${row.matched_m} m · ${approachLabels.delta} ${row.deviation_m} m`));
   notice.append(node('p',`${approachLabels.total}: ${approachLabels.book} ${evidence.expected_m} m · ${approachLabels.map} ${evidence.matched_m} m · ${approachLabels.delta} ${evidence.deviation_m} m`));section.append(notice);
 }
 const controls=node('div',undefined,'map-controls');section.append(controls);
 const frame=node('div',undefined,'map-frame');section.append(frame);
 const svg=svgNode('svg',{viewBox:'0 0 900 520',role:'img','aria-label':labels.title,tabindex:'0'});frame.append(svg);
 const popup=node('div',undefined,'map-popup');popup.hidden=true;popup.setAttribute('role','region');popup.setAttribute('aria-label',labels.students);frame.append(popup);
 const inferenceLabel={zh:'按路书距离和走向推算 · 待人工确认',en:'Inferred from route-book distance and direction · Review required',fr:'Déduit des distances et directions · À confirmer'}[lang];
 const noBookLabel={zh:'尚无可采用的路书候选；地图点仅作为参考，不作为默认停靠点。',en:'No usable route-book candidate yet. The map point remains a reference, not the default stop.',fr:'Aucun candidat exploitable du document ; le point cartographique reste une référence.'}[lang];
 const comparisonLabels={zh:{title:'定位不一致',reference:'地图／门牌参考点',plan:'路书推算候选点',distance:'两点相距',policy:'计划以路书为准；地图参考点不默认作为停靠点。候选仍待人工核对。',ambiguous:'地图几何下存在多个路书推算候选，待核对。',legend:'空心点＝地图参考（黄／红表示偏差等级）；棕色编号点＝路书候选。',refShort:'参考'},en:{title:'Location discrepancy',reference:'Map/address reference',plan:'Route-book candidate',distance:'Separation',policy:'The route book is the plan authority; map references are not default stops. Review required.',ambiguous:'Multiple route-book candidates on map geometry require review.',legend:'Hollow: map reference (amber/red discrepancy); brown: route-book candidate.',refShort:'Ref'},fr:{title:'Écart de localisation',reference:'Référence cartographique',plan:'Candidat du document',distance:'Distance',policy:'Le document définit le trajet ; la référence cartographique ne remplace pas l’arrêt. À vérifier.',ambiguous:'Plusieurs candidats nécessitent une vérification.',legend:'Cercle vide : référence (jaune/rouge) ; brun : candidat du document.',refShort:'Réf'}}[lang];
 const limits=mapping.comparison_thresholds||{match_m:30,high_m:100};
 const comparisonLevel=c=>Number.isFinite(c?.distance_m)?(c.distance_m<=limits.match_m?'match':c.distance_m<=limits.high_m?'review':'large'):'unknown';
 const needsNotice=c=>['route_book_ambiguous','route_book_unavailable'].includes(c?.state)||comparisonLevel(c)==='review'||comparisonLevel(c)==='large';
 const toleranceLabels={zh:{match:`定位相符（${limits.match_m}米内）`,review:`${limits.match_m}–${limits.high_m}米，建议核对`,large:`超过${limits.high_m}米，重点核对`,alternative:'棕色虚线为未确定的道路方案，等待核对，不代表已选定路线。',legend:`${limits.match_m}米内视为相符；${limits.match_m}–${limits.high_m}米提示核对；超过${limits.high_m}米红色提示。`},en:{match:`Within ${limits.match_m} m tolerance`,review:`${limits.match_m}–${limits.high_m} m: review`,large:`Over ${limits.high_m} m: significant discrepancy`,alternative:'Dashed brown paths are unconfirmed alternatives, not a selected route.',legend:`Within ${limits.match_m} m: match; ${limits.match_m}–${limits.high_m} m: review; over ${limits.high_m} m: red alert.`},fr:{match:`Concordant à ${limits.match_m} m`,review:`${limits.match_m}–${limits.high_m} m : à vérifier`,large:`Plus de ${limits.high_m} m : écart important`,alternative:'Les tracés bruns pointillés sont des options non confirmées.',legend:`À ${limits.match_m} m : concordant ; ${limits.match_m}–${limits.high_m} m : à vérifier ; au-delà : alerte rouge.`}}[lang];
 const coordinate=p=>`${p[1].toFixed(6)}, ${p[0].toFixed(6)}`;
 const showStop=stop=>{if(typeof run.onStopSelect==='function')run.onStopSelect(stop);popup.hidden=false;popup.replaceChildren();const close=node('button','×','popup-close');close.type='button';close.setAttribute('aria-label',labels.close);close.onclick=()=>{popup.hidden=true;};popup.append(close,node('h4',`${stop.seq}. ${stop.name}`),node('p',`${labels.time}: ${stop.time||'—'} · ${stop.load??'—'}`));
   if(typeof run.onReviewStop==='function'){const action=node('button',run.reviewStopLabel(stop),'review-stop-action');action.type='button';action.onclick=()=>{popup.hidden=true;run.onReviewStop(stop);};popup.append(action);}
   const comparison=stop.map?.location_comparison;
   if(comparison && ['positions_close','positions_differ','route_book_ambiguous','route_book_unavailable'].includes(comparison.state)){
     const level=comparisonLevel(comparison),box=node('section',undefined,'location-conflict '+level);box.append(node('strong',comparison.state==='route_book_unavailable'||comparison.state==='route_book_ambiguous'?labels.reason:level==='match'?toleranceLabels.match:comparisonLabels.title));if(level==='review'||level==='large')box.append(node('p',toleranceLabels[level]));if(comparison.state==='route_book_unavailable')box.append(node('p',noBookLabel));
     if(comparison.reference_coordinates)box.append(node('p',`${comparisonLabels.reference}: ${coordinate(comparison.reference_coordinates)}`));
     if(comparison.route_book_coordinates)box.append(node('p',`${comparisonLabels.plan}: ${coordinate(comparison.route_book_coordinates)}`));
     if(comparison.distance_m!=null)box.append(node('p',`${comparisonLabels.distance}: ${comparison.distance_m} m`));
     if(comparison.state==='route_book_ambiguous'){box.append(node('p',comparisonLabels.ambiguous));for(const [index,point] of comparison.route_book_candidates.entries())box.append(node('p',`${comparisonLabels.plan} ${index+1}: ${coordinate(point)}`));}
     box.append(node('p',comparisonLabels.policy));popup.append(box);
   }
   if(stop.review)popup.append(node('p',({CONFIRMED:{zh:'人工已确认',en:'Confirmed by a person',fr:'Confirmé par une personne'},AUTO_NORMAL:{zh:'自动核对正常，无需确认',en:'Automatically normal; no confirmation needed',fr:'Normal automatiquement ; aucune confirmation requise'},NEEDS_REVIEW:{zh:'需要处理',en:'Needs handling',fr:'À traiter'},NOT_CHECKED:{zh:'等待自动核对',en:'Waiting for the automatic check',fr:'Vérification automatique en attente'}}[stop.review.state]||{})[lang]||'','inference-note'));
   if(stop.map?.status==='distance_inferred_candidate'){
     if(!stop.review)popup.append(node('p',stop.location_state==='CONFIRMED'?({zh:'此站点位置已确认',en:'This stop position is confirmed',fr:'Position de cet arrêt confirmée'})[lang]:inferenceLabel,'inference-note'));
     const proof=stop.map.inference;
     if(proof){popup.append(node('p',`${proof.backwards?'←':'→'} ${proof.anchor_type==='turn_intersection'?proof.anchor_roads.join(' × '):'#'+proof.anchor_stop}`));for(const step of proof.evidence)popup.append(node('p',`${step.road} · ${step.distance_raw||step.expected_m+' m'} · ${step.direction||'—'}`,'inference-evidence'));}
   }
   if(stop.map?.school_approach){
     const evidence=stop.map.school_approach;popup.append(node('p',approachLabels.title,'inference-note'));
     for(const row of evidence.per_road)popup.append(node('p',`${row.road}: ${approachLabels.book} ${row.expected_m} m · ${approachLabels.map} ${row.matched_m} m · ${approachLabels.delta} ${row.deviation_m} m`));
   }
   if(Array.isArray(stop.students)){if(!stop.students.length)popup.append(node('p',labels.none));
   for(const student of stop.students)popup.append(window.routeStudentCard(student,lang));}else if(typeof run.loadStudents==='function'){const box=node('div',undefined,'student-slot');box.setAttribute('aria-busy','true');popup.append(box);Promise.resolve(run.loadStudents(stop)).then(list=>{box.removeAttribute('aria-busy');if(!list.length)box.append(node('p',labels.none));for(const student of list)box.append(window.routeStudentCard(student,lang));}).catch(()=>{box.removeAttribute('aria-busy');box.append(node('p',labels.none,'error'));});}
   if(!stop.map?.coordinates)popup.append(node('p',`${labels.reason}: ${reasonText(stop.map?.reason)}`,'error'));
 };
 const points=run.stops.filter(s=>s.map?.coordinates);const references=run.stops.filter(s=>s.map?.location_comparison?.reference_coordinates && needsNotice(s.map.location_comparison));const alternatives=run.stops.filter(s=>s.map?.location_comparison?.state==='route_book_ambiguous');const locations=[...points.map(s=>s.map.coordinates),...references.map(s=>s.map.location_comparison.reference_coordinates),...alternatives.flatMap(s=>s.map.location_comparison.route_book_candidates),...mapping.segments.flatMap(s=>s.partial_coordinates||[]),...(run.review?.locations||[])];
 if(locations.length){
   const lat=locations.reduce((n,p)=>n+p[1],0)/locations.length,cos=Math.cos(lat*Math.PI/180);
   let xmin=Math.min(...locations.map(p=>p[0]*cos)),xmax=Math.max(...locations.map(p=>p[0]*cos)),ymin=Math.min(...locations.map(p=>p[1])),ymax=Math.max(...locations.map(p=>p[1]));
   const scale=Math.min(780/Math.max(xmax-xmin,.001),400/Math.max(ymax-ymin,.001)),cx=(xmin+xmax)/2,cy=(ymin+ymax)/2;
   const xy=p=>[450+(p[0]*cos-cx)*scale,260-(p[1]-cy)*scale];
   const layer=svgNode('g');svg.append(layer);
   const line=(coords,cls)=>{const path=svgNode('polyline',{points:coords.map(p=>xy(p).join(',')).join(' '),class:cls,fill:'none','vector-effect':'non-scaling-stroke'});layer.append(path);return path;};
   for(const coords of mapping.context)line(coords,'context-road');
   for(const segment of mapping.segments){if(segment.coordinates)line(segment.coordinates,segment.check_current===false&&segment.check_state&&segment.check_state!=='NOT_CHECKED'?'candidate-road stale-road':'candidate-road');else if(segment.partial_coordinates)line(segment.partial_coordinates,'candidate-road partial-school-road');else for(const option of segment.candidate_paths||[]){const path=line(option.coordinates,'ambiguous-road');const title=svgNode('title');title.textContent=`${option.from_candidate} → ${option.to_candidate} · ${toleranceLabels.alternative}`;path.append(title);path.onclick=()=>{const stop=run.stops.find(s=>s.seq===Number.parseInt(option.to_candidate,10));if(stop)showStop(stop);};}}
   const markers=[],reviewMarkers=[];
   for(const stop of points){const [x,y]=xy(stop.map.coordinates),group=svgNode('g',{class:'stop-marker'+(stop.review?({CONFIRMED:' confirmed-stop',AUTO_NORMAL:' confirmed-stop auto-normal',NEEDS_REVIEW:' distance-inferred',NOT_CHECKED:' not-checked'}[stop.review.state]||''):stop.location_state==='CONFIRMED'?' confirmed-stop':stop.map.status==='distance_inferred_candidate'?' distance-inferred':''),role:'button',tabindex:'0','aria-label':`${stop.seq}. ${stop.name}`});const circle=svgNode('circle',{cx:0,cy:0,r:14});const text=svgNode('text',{x:0,y:5,'text-anchor':'middle'});text.textContent=stop.seq;group.append(circle,text);group.onclick=()=>showStop(stop);group.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();showStop(stop);}};layer.append(group);markers.push({group,x,y});}
   function comparisonMarker(point,stop,label,cls,radius){const [x,y]=xy(point),group=svgNode('g',{class:cls,role:'button',tabindex:'0','aria-label':`${label}. ${stop.name}`});group.append(svgNode('circle',{r:radius}));const text=svgNode('text',{x:cls.startsWith('reference-marker')?10:0,y:4,'text-anchor':cls.startsWith('reference-marker')?'start':'middle'});text.textContent=label;group.append(text);group.onclick=()=>showStop(stop);group.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();showStop(stop);}};layer.append(group);markers.push({group,x,y});}
   for(const stop of references)comparisonMarker(stop.map.location_comparison.reference_coordinates,stop,`${comparisonLabels.refShort} ${stop.seq}`,'reference-marker '+comparisonLevel(stop.map.location_comparison),7);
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
     for(const {group,x,y} of [...markers,...reviewMarkers])group.setAttribute('transform',`translate(${x} ${y}) scale(${markerScale})`);
   };
   requestAnimationFrame(()=>{
     if(!svg.isConnected)return;
     update();
     const observer=new ResizeObserver(()=>{if(!svg.isConnected){observer.disconnect();return;}update();});
     observer.observe(svg);
   });
   const minWidth=900/65536,maxWidth=900*128;
   function screenPoint(clientX,clientY,view=box){const rect=svg.getBoundingClientRect(),units=Math.max(view[2]/rect.width,view[3]/rect.height);return [view[0]+(clientX-rect.left-(rect.width-view[2]/units)/2)*units,view[1]+(clientY-rect.top-(rect.height-view[3]/units)/2)*units];}
   function zoom(k,clientX,clientY){const rect=svg.getBoundingClientRect();clientX=Number.isFinite(clientX)?clientX:rect.left+rect.width/2;clientY=Number.isFinite(clientY)?clientY:rect.top+rect.height/2;const anchor=screenPoint(clientX,clientY),width=Math.max(minWidth,Math.min(maxWidth,box[2]*k)),ratio=width/box[2];const next=[box[0],box[1],width,box[3]*ratio],at=screenPoint(clientX,clientY,next);box=[next[0]+anchor[0]-at[0],next[1]+anchor[1]-at[1],next[2],next[3]];update();}
   for(const [label,factor] of [['+',.75],['−',1.333],[labels.reset,0]]){const button=node('button',label);button.type='button';button.onclick=()=>{if(factor)zoom(factor);else{box=[0,0,900,520];update();}};controls.append(button);}
   svg.addEventListener('wheel',e=>{e.preventDefault();zoom(e.deltaY>0?1.12:.89,e.clientX,e.clientY);},{passive:false});
   const pointers=new Map();let gesture=null,ignoreClickUntil=0;
   const markerTarget=e=>e.target.closest('.stop-marker,.reference-marker,.book-candidate-marker,.review-marker');
   function startGesture(){const points=[...pointers.values()];if(points.length>=2){const [a,b]=points,middle=[(a.x+b.x)/2,(a.y+b.y)/2];gesture={kind:'pinch',distance:Math.max(1,Math.hypot(a.x-b.x,a.y-b.y)),anchor:screenPoint(...middle),view:box.slice()};ignoreClickUntil=Date.now()+400;}else if(points.length===1){gesture={kind:'pan',x:points[0].x,y:points[0].y,view:box.slice()};}else gesture=null;}
   svg.onpointerdown=e=>{if(e.button!==undefined&&e.button!==0)return;pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});if(pointers.size===1&&run.review?.picking&&e.target.closest('.review-marker.draft')){gesture={kind:'drag',group:e.target.closest('.review-marker.draft')};svg.setPointerCapture(e.pointerId);return;}if(pointers.size===1&&markerTarget(e)){gesture=null;return;}svg.setPointerCapture(e.pointerId);if(pointers.size>=2)for(const id of pointers.keys())svg.setPointerCapture(id);startGesture();};
   svg.onpointermove=e=>{if(!pointers.has(e.pointerId))return;pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});if(!gesture)return;
     if(gesture.kind==='drag'){const at=screenPoint(e.clientX,e.clientY);gesture.at=at;const m=reviewMarkers.find(r=>r.group===gesture.group);if(m){m.x=at[0];m.y=at[1];update();}ignoreClickUntil=Date.now()+400;return;}
     if(gesture.kind==='pinch'&&pointers.size>=2){const [a,b]=[...pointers.values()],distance=Math.max(1,Math.hypot(a.x-b.x,a.y-b.y)),middle=[(a.x+b.x)/2,(a.y+b.y)/2],width=Math.max(minWidth,Math.min(maxWidth,gesture.view[2]*gesture.distance/distance)),ratio=width/gesture.view[2];const next=[gesture.view[0],gesture.view[1],width,gesture.view[3]*ratio],at=screenPoint(...middle,next);box=[next[0]+gesture.anchor[0]-at[0],next[1]+gesture.anchor[1]-at[1],next[2],next[3]];ignoreClickUntil=Date.now()+400;update();
     }else if(gesture.kind==='pan'){const rect=svg.getBoundingClientRect(),scale=Math.max(gesture.view[2]/rect.width,gesture.view[3]/rect.height);box=[gesture.view[0]-(e.clientX-gesture.x)*scale,gesture.view[1]-(e.clientY-gesture.y)*scale,gesture.view[2],gesture.view[3]];if(Math.hypot(e.clientX-gesture.x,e.clientY-gesture.y)>5)ignoreClickUntil=Date.now()+400;update();}
   };
   svg.onpointerup=svg.onpointercancel=e=>{if(gesture?.kind==='drag'&&gesture.at&&e?.type==='pointerup')run.review.onPick(lonlat(gesture.at));if(e&&e.pointerId!==undefined)pointers.delete(e.pointerId);else pointers.clear();startGesture();};
   // Point review layer: candidate / reference / draft markers and explicit placement mode.
   const lonlat=([x,y])=>[((x-450)/scale+cx)/cos,cy-(y-260)/scale];
   const reviewLayer=svgNode('g',{class:'review-layer'});layer.append(reviewLayer);
   const drawReview=()=>{reviewLayer.replaceChildren();reviewMarkers.length=0;frame.className='map-frame'+(run.review?.picking?' picking':'');for(const mark of run.review?.marks||[]){const [x,y]=xy(mark.coordinates),group=svgNode('g',{class:`review-marker ${mark.kind}${mark.selected?' selected':''}`,role:'button',tabindex:'0','aria-label':mark.title||mark.label});group.append(svgNode('circle',{r:mark.kind==='draft'?11:9}));const t=svgNode('text',{x:mark.kind==='reference'?12:0,y:4,'text-anchor':mark.kind==='reference'?'start':'middle'});t.textContent=mark.label;group.append(t);const pick=()=>{if(mark.onSelect)mark.onSelect();};group.onclick=e=>{e.stopPropagation();pick();};group.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();pick();}};reviewLayer.append(group);reviewMarkers.push({group,x,y});}update();};
   svg.addEventListener('click',e=>{if(!run.review?.picking||markerTarget(e))return;run.review.onPick(lonlat(screenPoint(e.clientX,e.clientY)));});
   section.updateReview=review=>{run.review=review;drawReview();};section.canPlace=true;requestAnimationFrame(drawReview);
   svg.addEventListener('click',e=>{if(Date.now()<ignoreClickUntil){e.preventDefault();e.stopPropagation();}},true);
 }else{const text=svgNode('text',{x:25,y:80});text.textContent=labels.empty;svg.append(text);}
 const credit=node('a',labels.source);credit.href='https://www.openstreetmap.org/copyright';credit.target='_blank';credit.rel='noopener';section.append(credit,node('p',labels.choose,'map-note'));if(run.stops.some(s=>s.map?.status==='distance_inferred_candidate'))section.append(node('p',inferenceLabel,'inference-note'));section.append(node('p',toleranceLabels.legend,'comparison-tolerance'));if(references.length||alternatives.length)section.append(node('p',comparisonLabels.legend,'location-legend'));if(mapping.segments.some(s=>s.candidate_paths?.length))section.append(node('p',toleranceLabels.alternative,'inference-note'));
 const list=node('div',undefined,'map-stop-list');for(const stop of run.stops){const button=node('button',`${stop.seq}. ${stop.name}${stop.map?.coordinates?'':` · ${labels.missing}`}`);button.type='button';button.className=stop.map?.coordinates?'':'unlocated';if(needsNotice(stop.map?.location_comparison)){button.className+=' location-mismatch '+comparisonLevel(stop.map.location_comparison);button.append(node('span',' · '+(stop.map.location_comparison.state==='route_book_unavailable'?labels.reason:comparisonLabels.title)));}button.onclick=()=>{showStop(stop);frame.scrollIntoView({behavior:'smooth',block:'nearest'});};list.append(button);}section.append(list);
 if(run.stops.some(s=>schoolReasons.has(s.map?.reason)))section.append(node('p',schoolLabels.pending,'inference-note'));
 if(mapping.segments.some(s=>s.partial_coordinates))section.append(node('p',schoolLabels.partial,'inference-note'));
 const gaps=mapping.segments.filter(s=>!s.coordinates);if(gaps.length){const details=node('details');details.append(node('summary',`${labels.reason}: ${gaps.length}`));for(const leg of gaps)details.append(node('p',`${leg.from_stop} → ${leg.to_stop}: ${leg.candidate_paths?.length?toleranceLabels.alternative:reasonText(leg.reason)}`));section.append(details);}
 if(!section.updateReview){section.updateReview=review=>{run.review=review;};section.canPlace=false;}
 return section;
};
