"""Local OSM candidate matching. No rider data or home address leaves the server."""
import collections
import heapq
import json
import math
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from prototype.road_geometry import meters, ordered_path, walk_distance
from .location_quality import classify_distance

ALIASES={'ST':'STREET','RD':'ROAD','DR':'DRIVE','AVE':'AVENUE','CRES':'CRESCENT','CIR':'CIRCLE','CRT':'COURT','CT':'COURT','BLVD':'BOULEVARD','LN':'LANE','PKWY':'PARKWAY','PKY':'PARKWAY','PL':'PLACE','TER':'TERRACE','TERR':'TERRACE','HWY':'HIGHWAY',
         'GDNS':'GARDENS','HTS':'HEIGHTS','SQ':'SQUARE','PVT':'PRIVATE','PROM':'PROMENADE'}
# Street types a route book may leave off a stop name ("HANSEN AT BURGER" for Burger Gate). Canada Post
# street types seen in Ottawa; a short name still has to match exactly one map road.
STREET_TYPES=set(ALIASES.values())|{'WAY','WALK','TRAIL','PRIVATE','LINE','GATE','RIDGE','GROVE','HEIGHTS','PATH','ROW',
             'MEWS','SQUARE','LANDING','GARDENS','POINT','GREEN','CROSSING','CLOSE','CIRCUIT','HOLLOW','GLEN','RISE',
             'LINK','LOOP','HEATH','PROMENADE','ESPLANADE','CHASE','COMMON','QUAY','RUN','VALE','SIDEROAD'}

def norm(value):
    # A possessive apostrophe joins the word (SHIRLEY'S = SHIRLEYS: route books print both); other marks split.
    words=re.sub(r'[^A-Z0-9 ]',' ',re.sub(r"['\u2019`]",'',value.upper())).split()
    return ' '.join(ALIASES.get(w,w) for w in words)

class RoadMap:
    def __init__(self,folder):
        self.nodes={};self.roads=collections.defaultdict(set);self.edges=collections.defaultdict(list);self.known={};self.context=[];self.addresses=[];self.schools=[];self.service_roads=set();self.service_subtypes={};self.way_access={};self.named_lines=[];self.service_oneway=set();self.way_roads={};self.edge_sources={};self.access_aliases={};self.road_cache={};self.comparison_reverse=None;self.access_groups={};self.reference_access_way=None;self.snapshot_sources=[]
        elements={}
        # Preserve the full feasibility road snapshot, including unnamed service ways.
        # Later area data replaces matching OSM objects, not the entire old coverage.
        for filename in ['osm-roads.json','osm-area.json','osm-north.json']:
            raw=Path(folder)/filename
            if raw.exists():
                data=json.loads(raw.read_text())
                self.snapshot_sources.append(dict(file=filename,osm_timestamp=data.get('osm3s',{}).get('timestamp_osm_base')))
                for item in data['elements']:elements[(item['type'],item['id'])]=item
        self.nodes={item['id']:[item['lon'],item['lat']] for item in elements.values() if item['type']=='node'}
        self.raw_nodes=set(self.nodes)
        for item in elements.values():
            tags=item.get('tags',{});point=item.get('center',item)
            if 'lon' not in point:continue
            coords=[point['lon'],point['lat']]
            if tags.get('addr:housenumber') and tags.get('addr:street'):self.addresses.append((norm(tags['addr:housenumber']),norm(tags['addr:street']),coords))
            if tags.get('amenity')=='school':
                for key in ['name','name:en','short_name']:
                    if tags.get(key):self.schools.append((norm(tags[key]),coords))
        for w in elements.values():
            if w['type']!='way':continue
            tags=w.get('tags',{})
            if not tags.get('highway') or tags['highway'] in {'footway','path','steps','cycleway','construction','proposed'}:continue
            ns=[n for n in w.get('nodes',[]) if n in self.nodes]
            if len(ns)<2:continue
            self.context.append([self.nodes[n] for n in ns])
            if tags.get('name'):self.named_lines.append((tags['name'],[self.nodes[n] for n in ns]))
            # Anonymous ways remain real directed roads, not straight-line connectors.
            name=norm(tags.get('name','')) or '__OSM_WAY_'+str(w['id'])
            self.way_roads[w['id']]=name
            if tags.get('access'):self.way_access[name]=tags['access']
            if tags.get('highway')=='service':
                self.service_roads.add(name);self.service_subtypes[name]=tags.get('service','')
                if tags.get('oneway') in {'yes','1','true','-1'}:self.service_oneway.add(name)
            self.roads[name].update(ns)
            for a,b in zip(ns,ns[1:]):
                distance=meters(self.nodes[a],self.nodes[b])
                if tags.get('oneway')!='-1':
                    self.edges[a].append((b,distance,name,[self.nodes[a],self.nodes[b]]));self.edge_sources[(a,b,name)]=w['id']
                if tags.get('oneway') not in {'yes','true','1'}:
                    self.edges[b].append((a,distance,name,[self.nodes[b],self.nodes[a]]));self.edge_sources[(b,a,name)]=w['id']
        # Existing public-road cache broadens the covered Ottawa corridor.
        graph=Path(folder)/'corridor.graphml'
        if graph.exists():self.add_graphml(graph)
        reference=Path(folder)/'reference-route.json'
        if reference.exists():
            reference_data=json.loads(reference.read_text())
            self.reference_access_way=reference_data.get('school_entrance_way')
            for stop in reference_data.get('stops',[]):
                self.known[norm(re.sub(r'\bACC\b','ACCESS',stop['label'],flags=re.I))]=dict(coordinates=[stop['longitude'],stop['latitude']],status='previous_candidate',reference_status=stop.get('status'),basis='Previous unapproved prototype candidate; manual review required')

    def add_graphml(self,path):
        tree=ET.parse(path);ns={'g':'http://graphml.graphdrawing.org/xmlns'}
        keys={x.attrib['id']:x.attrib.get('attr.name','') for x in tree.findall('g:key',ns)}
        def attrs(e):return {keys.get(x.attrib['key'],''):x.text for x in e.findall('g:data',ns)}
        for node in tree.findall('.//g:node',ns):
            d=attrs(node);self.nodes.setdefault(int(node.attrib['id']),[float(d['x']),float(d['y'])])
        for edge in tree.findall('.//g:edge',ns):
            d=attrs(edge);a=int(edge.attrib['source']);b=int(edge.attrib['target']);names=d.get('name','')
            if a in self.raw_nodes and b in self.raw_nodes:continue
            if names.startswith('['):
                import ast
                try:names=ast.literal_eval(names)
                except (ValueError,SyntaxError):names=[]
            else:names=[names]
            line=[self.nodes[a],self.nodes[b]]
            if d.get('geometry','').startswith('LINESTRING'):
                pairs=re.findall(r'(-?[\d.]+)\s+(-?[\d.]+)',d['geometry']);line=[[float(x),float(y)] for x,y in pairs]
                if meters(line[0],self.nodes[a])>meters(line[-1],self.nodes[a]):line.reverse()
            self.context.append(line)
            if names and names[0]:self.named_lines.append((str(names[0]),line))
            for name in names:
                name=norm(name)
                if name:
                    self.roads[name].update([a,b]);self.edges[a].append((b,float(d.get('length',meters(self.nodes[a],self.nodes[b]))),name,line))

    def labels_within(self,xmin,xmax,ymin,ymax,spacing_m=250):
        """Street-name labels for the map: the middle of a long straight piece of each named way in the box.

        One label per name every spacing_m; the browser shows a label only when the road is long enough on
        screen for its text, so more names appear as the map is zoomed in.
        """
        out=[]
        for name,line in self.named_lines:
            if max(p[0] for p in line)<xmin or min(p[0] for p in line)>xmax or max(p[1] for p in line)<ymin or min(p[1] for p in line)>ymax:continue
            pieces=[(meters(a,b),a,b) for a,b in zip(line,line[1:]) if xmin<=(a[0]+b[0])/2<=xmax and ymin<=(a[1]+b[1])/2<=ymax]
            if not pieces:continue
            length,a,b=max(pieces,key=lambda x:x[0])
            if length<15:continue
            middle=[(a[0]+b[0])/2,(a[1]+b[1])/2]
            if any(o['name']==name and meters(o['coordinates'],middle)<spacing_m for o in out):continue
            out.append(dict(name=name,coordinates=middle,along=[a,b],length_m=round(length,1)))
        return out

    def road(self,name):
        key=norm(name)
        if key in self.access_aliases:return self.access_aliases[key]
        if key in self.road_cache:return self.road_cache[key]
        if key in self.roads:
            self.road_cache[key]=key;return key
        # Route books omit suffixes. Accept only a unique exact base-name match.
        found=[road for road in self.roads if road.split()[-1] in STREET_TYPES and ' '.join(road.split()[:-1])==key]
        result=found[0] if len(found)==1 else None
        self.road_cache[key]=result
        return result

    def attach(self,point,road,max_offset=100):
        choices=[]
        for a,edges in list(self.edges.items()):
            for edge in edges:
                b,distance,name,line=edge
                if name!=road:continue
                travelled=0
                for index,(p,q) in enumerate(zip(line,line[1:])):
                    cos=math.cos(point[1]*math.pi/180);dx=(q[0]-p[0])*cos;dy=q[1]-p[1]
                    fraction=max(0,min(1,(((point[0]-p[0])*cos)*dx+(point[1]-p[1])*dy)/(dx*dx+dy*dy))) if dx*dx+dy*dy else 0
                    projection=[p[j]+fraction*(q[j]-p[j]) for j in [0,1]]
                    choices.append((meters(point,projection),a,b,index,fraction,projection,line,distance,travelled))
                    travelled+=meters(p,q)
        if not choices:return None
        nearest=min(choices,key=lambda x:x[0])
        gap,a,b,index,fraction,projected,line,distance,travelled=nearest
        if gap>max_offset:return None
        for node in [a,b]:
            if meters(projected,self.nodes[node])<1:return node,self.nodes[node],gap
        virtual=min(min(self.nodes),0)-1;self.nodes[virtual]=projected;self.roads[road].add(virtual)
        # Split both directions at the projected point, preserving existing directed access.
        for source,edges in list(self.edges.items()):
            for edge in list(edges):
                target,length,name,coords=edge
                if name!=road or {source,target}!={a,b}:continue
                if source==a:cut=index;ratio=fraction
                else:cut=len(coords)-2-index;ratio=1-fraction
                if cut<0 or cut>=len(coords)-1:continue
                p,q=coords[cut:cut+2];candidate=[p[j]+ratio*(q[j]-p[j]) for j in [0,1]]
                if meters(candidate,projected)>2:continue
                left=coords[:cut+1]+[projected];right=[projected]+coords[cut+1:]
                left_m=sum(meters(x,y) for x,y in zip(left,left[1:]));right_m=sum(meters(x,y) for x,y in zip(right,right[1:]))
                source_id=self.edge_sources.get((source,target,name))
                edges.remove(edge);edges.append((virtual,left_m,name,left));self.edges[virtual].append((target,right_m,name,right))
                if source_id is not None:self.edge_sources[(source,virtual,name)]=source_id;self.edge_sources[(virtual,target,name)]=source_id
        return virtual,projected,gap

    def access_group(self,way_id,point,radius=250,allow_parking=False,oneway_only=False):
        cache_key=(way_id,allow_parking,oneway_only)
        if cache_key in self.access_groups:return self.access_groups[cache_key]
        eligible={name for name in self.service_roads if (allow_parking or self.service_subtypes.get(name)!='parking_aisle') and (not oneway_only or name in self.service_oneway)}
        seed=self.way_roads.get(way_id)
        if seed not in eligible:return None
        adjacent=collections.defaultdict(set)
        for source,edges in self.edges.items():
            if meters(self.nodes[source],point)>radius:continue
            for target,_,name,_ in edges:
                if name in eligible and meters(self.nodes[target],point)<=radius:
                    adjacent[source].add(target);adjacent[target].add(source)
        visited=set();pending=list(self.roads[seed])
        while pending:
            node=pending.pop()
            if node in visited or meters(self.nodes[node],point)>radius:continue
            visited.add(node);pending.extend(adjacent[node]-visited)
        group='__SCHOOL_ACCESS_'+str(way_id)+('' if allow_parking else '_ACCESS')+('_ONEWAY' if oneway_only else '')
        self.roads[group].update(visited)
        for source in visited:
            for target,length,name,coords in list(self.edges[source]):
                if target in visited and name in eligible:
                    self.edges[source].append((target,length,group,coords));self.edge_sources[(source,target,group)]=self.edge_sources.get((source,target,name))
        self.access_groups[cache_key]=group
        return group

    def discover_school_access(self,center,approach_roads):
        parents=set().union(*(self.roads[name] for name in approach_roads)) if approach_roads else set()
        if not parents:return None
        for oneway_only in [True,False]:
            groups=[];footprints=[]
            for way_id,name in self.way_roads.items():
                if name not in self.service_roads or self.service_subtypes.get(name)=='parking_aisle':continue
                if oneway_only and name not in self.service_oneway:continue
                if min(meters(self.nodes[n],center) for n in self.roads[name])>200:continue
                group=self.access_group(way_id,center,radius=450,allow_parking=False,oneway_only=oneway_only)
                if not group or not (self.roads[group]&parents):continue
                footprint=frozenset(n for n in self.roads[group] if n>0)
                if footprint not in footprints:groups.append(group);footprints.append(footprint)
            if len(groups)==1:return groups[0]
            if len(groups)>1:return None
        return None

    def locate(self,stop,access_roads=(),approach_roads=()):
        label=stop['name'];clean=re.sub(r'\s+EFF:\s*\S+.*$','',re.sub(r'\([^)]*\)','',label),flags=re.I).strip()  # "347 BAYVIEW (2) Eff: 6/24/2024"
        parts=re.split(r'\s+(?:@|AT|AND|&)\s+|\s*/\s*',clean,flags=re.I)
        if len(parts)==2:
            def part_road(part):
                # The route book names the full road in the step before or after the stop ("HANSEN AT BURGER",
                # then "Right BURGER GATE"): a short name that starts exactly one of those roads is that road.
                key=norm(part)
                near={road for road in approach_roads if road==key or road.startswith(key+' ')}
                return near.pop() if len(near)==1 else self.road(part)
            a,b=map(part_road,parts)
            if not a or not b:return dict(status='unresolved',reason='road_not_in_local_map',roads=[p.strip() for p,r in zip(parts,(a,b)) if not r])
            points=sorted(self.roads[a]&self.roads[b]);clusters=[]
            for node in points:
                if all(meters(self.nodes[node],self.nodes[old])>35 for old in clusters):clusters.append(node)
            if not clusters:return dict(status='unresolved',reason='intersection_not_found',roads=[p.strip() for p in parts])
            qualifier=stop.get('intersection_qualifier')
            candidates=[self.nodes[n] for n in clusters]
            if len(clusters)>1 and not qualifier:return dict(status='ambiguous',reason='multiple_intersections',candidates=candidates)
            if len(clusters)>1:
                cx=sum(self.nodes[n][0] for n in clusters)/len(clusters);cy=sum(self.nodes[n][1] for n in clusters)/len(clusters)
                filtered=[n for n in clusters if ('N' not in qualifier or self.nodes[n][1]>cy) and ('S' not in qualifier or self.nodes[n][1]<cy) and ('E' not in qualifier or self.nodes[n][0]>cx) and ('W' not in qualifier or self.nodes[n][0]<cx)]
                if len(filtered)!=1:return dict(status='ambiguous',reason='qualifier_not_unique',candidates=candidates)
                node=filtered[0]
            else:node=clusters[0]
            return dict(status='intersection_candidate',coordinates=self.nodes[node],node=node,basis='OSM shared road node; not a confirmed stopping side')
        address=re.match(r'^(\d+[A-Z]?)\s+(.+)$',clean,re.I)
        reference=self.known.get(norm(re.sub(r'\bACC\b','ACCESS',label,flags=re.I)))
        if not address and reference:
            # A legacy school coordinate is only a search-area hint. In particular,
            # old parking-aisle snaps must never become current planned stops.
            group=self.discover_school_access(reference['coordinates'],approach_roads) if access_roads else None
            if group:
                for alias in [label,*access_roads]:self.access_aliases[norm(alias)]=group
                return dict(status='school_access_pending',access_road=group,
                            reason='school_stop_distance_needed',legacy_reference_rejected=True,
                            basis='Legacy point used only to scope road search; stop requires current route-book evidence')
            return dict(status='unresolved',reason='school_access_not_verified',legacy_reference_rejected=True)
        if address and reference and reference.get('reference_status')=='distance_inferred':
            road=self.road(address.group(2))
            if road:
                attached=self.attach(reference['coordinates'],road,max_offset=3)
                if attached:
                    node,point,gap=attached
                    for alias in access_roads:self.access_aliases[norm(alias)]=road
                    return dict(reference,coordinates=point,node=node,status='distance_inferred_candidate',offset_m=round(gap,2),basis='Feasibility distance-derived candidate reattached to actual OSM geometry; manual confirmation required')
        if address:
            number,street=address.groups();road=self.road(street)
            matches=[coords for house,name,coords in self.addresses if house==norm(number) and self.road(name)==road and road]
            unique=[]
            for point in matches:
                if all(meters(point,old)>30 for old in unique):unique.append(point)
            if len(unique)==1:
                attached=self.attach(unique[0],road)
                if attached:
                    node,point,gap=attached
                    return dict(status='address_road_candidate',coordinates=point,node=node,building_coordinates=unique[0],offset_m=round(gap,1),basis='OSM address projected onto named road; stopping side requires review')
                return dict(status='address_candidate',coordinates=unique[0],basis='OSM building address; roadside stopping location unverified')
            if len(unique)>1:return dict(status='ambiguous',reason='multiple_address_matches',candidates=unique)
        reference=self.known.get(norm(re.sub(r'\bACC\b','ACCESS',label,flags=re.I)))
        if reference:return dict(reference)
        school=norm(re.sub(r'\s+ACC$', '',clean,flags=re.I))
        def school_key(name):
            name=re.sub(r'^(STREET|ST) ', 'SAINT ',name)
            return ' '.join(w for w in name.split() if w not in {'CATHOLIC','ELEMENTARY','PUBLIC','SECONDARY','HIGH'})
        matches=[]
        for name,point in self.schools:
            if school_key(name)==school_key(school) and all(meters(point,old)>30 for old in matches):matches.append(point)
        if len(matches)==1:
            group=self.discover_school_access(matches[0],approach_roads) if access_roads else None
            if group:
                for alias in [label,*access_roads]:self.access_aliases[norm(alias)]=group
                return dict(status='school_access_pending',school_center_coordinates=matches[0],access_road=group,reason='school_stop_distance_needed',basis='OSM school and connected service-road component; exact stop must follow route-book distances')
            return dict(status='school_access_pending',school_center_coordinates=matches[0],reason='school_access_not_verified',basis='School centre is contextual only; bus entrance and stop need evidence')
        existing=self.known.get(norm(re.sub(r'\bACC\b','ACCESS',label,flags=re.I)))
        if existing:return dict(existing)
        return dict(status='unresolved',reason='address_or_school_needs_location')

    def path(self,start,end,allowed,moves=None,incoming=None,include_edges=False):
        # Opt-in constraints leave legacy feasibility searches unchanged. DIR is
        # an entry heading, not the chord from start to end of a curved road.
        entry_moves=[]
        for move in moves or []:
            road=self.road(move.get('road',''))
            if not entry_moves or road!=self.road(entry_moves[-1].get('road','')):entry_moves.append(move)
        bearings={'N':0,'NE':45,'E':90,'SE':135,'S':180,'SW':225,'W':270,'NW':315}
        def heading(a,b):
            return math.degrees(math.atan2((b[0]-a[0])*math.cos(a[1]*math.pi/180),b[1]-a[1]))%360
        def permitted(previous,node,nxt,stage,previous_stage):
            if previous_stage>=0 and nxt==previous:return False
            a,b=self.nodes[node],self.nodes[nxt]
            if meters(a,b)<.01:return True
            outgoing=heading(a,b)
            if previous_stage==stage:return True
            move=entry_moves[stage] if stage<len(entry_moves) else {}
            direction=move.get('dir')
            if direction in bearings and not self.entry_heading_ok(node,nxt,allowed[stage],bearings[direction]):
                # DIR picks between branches. Where the road order leaves only this one way into the road,
                # DIR cannot change the route: follow the map and report the difference (leg_mismatches).
                ways=[x for x,_,name,_ in self.edges[node] if name==allowed[stage] and x!=previous]
                if previous_stage<0 or len(ways)!=1:return False
            approach=self.nodes[previous] if previous_stage>=0 else incoming
            if approach is not None and meters(approach,a)>.01:
                delta=(outgoing-heading(approach,a)+180)%360-180
                if abs(delta)>=165:return False
                action=(move.get('action') or '').lower()
                if 'right' in action and not 8<delta<165:return False
                if 'left' in action and not -165<delta<-8:return False
            return True
        seq=ordered_path(self.edges,self.roads,start,end,allowed,edge_filter=permitted if moves is not None or incoming is not None else None,links=self.junction_links())
        line=[]
        for _,_,_,_,coords in seq:line.extend(coords if not line else coords[1:])
        return (line,sum(edge[2] for edge in seq),seq) if include_edges else (line,sum(edge[2] for edge in seq))

    def infer_school_from_whole_approach(self,run,positions):
        """Offer a reviewed campus hypothesis when per-road junction measures differ.

        Never approves a distance discrepancy or substitutes a parking/building point.
        Road order, entry headings and explicit turns are still hard constraints.
        """
        for previous,stop in zip(run['stops'],run['stops'][1:]):
            original=stop['map'];campus=original.get('access_road')
            if original.get('status')!='school_access_pending' or not campus:continue
            anchor=previous['map']
            if anchor.get('status') not in {'intersection_candidate','distance_inferred_candidate'} or 'node' not in anchor:continue
            moves=[m for m in run['steps'][positions[previous['seq']]+1:positions[stop['seq']]] if m['kind']=='move']
            if len(moves)<2 or self.road(moves[-1].get('road',''))!=campus:continue
            if any(m.get('dist_m') is None for m in moves):continue
            public=moves[:-1];groups=[]
            for move in public:
                road=self.road(move.get('road',''))
                if not road or road.startswith('__SCHOOL_ACCESS_'):break
                if not groups or groups[-1]['road']!=road:groups.append(dict(road=road,moves=[]))
                groups[-1]['moves'].append(move)
            else:
                allowed=[g['road'] for g in groups]
                if not allowed or len(set(allowed))!=len(allowed):continue
                expected=sum(m['dist_m'] for m in public)
                # Same candidate-screening tolerance as adjacent-leg matching;
                # this is separate from the 30 m position-comparison tolerance.
                rounding=sum(distance_rounding_m(move.get('dist','')) for move in public)
                tolerance=max(20,expected*.02+rounding);candidates=[];attempts=[]
                for entry in sorted(self.roads[allowed[-1]]&self.roads[campus]):
                    attempt=dict(entry_coordinates=self.nodes[entry]);attempts.append(attempt)
                    try:line,length,edges=self.path(anchor['node'],entry,allowed,moves=public,include_edges=True)
                    except ValueError:attempt.update(reason='no_route');continue
                    if not line:attempt.update(reason='no_route');continue
                    attempt.update(expected_m=round(expected,2),matched_m=round(length,2),tolerance_m=round(tolerance,2))
                    outside=abs(length-expected)>tolerance
                    if abs(length-expected)>self.school_review_limit(expected,tolerance):attempt.update(reason='distance_far');continue
                    evidence,warnings=self.per_road_distances(groups,self.fold_links(edges))
                    if not any(name==campus for _,_,name,_ in self.edges.get(entry,[])):
                        # No campus edge leaves this junction into the campus (one-way out): an exit only.
                        attempt.update(reason='exit_only');continue
                    last=moves[-1]
                    try:ends=walk_distance(self.edges,self.nodes,entry,campus,last['dist_m'],last.get('dir'),source_ids=self.edge_sources)
                    except ValueError:ends=[]
                    if not ends:attempt.update(reason='campus_walk');continue
                    found=False
                    for _,point,trace,_ in ends:
                        attached=self.attach(point,campus,max_offset=1)
                        if not attached:continue
                        node,point,_=attached
                        try:_,_,full_edges=self.path(anchor['node'],node,allowed+[campus],moves=moves,include_edges=True)
                        except ValueError:continue
                        campus_length=sum(edge[2] for edge in full_edges if edge[3]==campus)
                        if abs(campus_length-last['dist_m'])>1:continue
                        found=True
                        proof=dict(anchor_stop=previous['seq'],anchor_coordinates=anchor['coordinates'],backwards=False,
                                   coordinates=point,road=campus,evidence=evidence+[dict(road=last['road'],expected_m=last['dist_m'],matched_m=round(campus_length,2),direction=last.get('dir'),distance_raw=last.get('dist'),step_seq=last.get('step_seq'))])
                        approach=dict(expected_m=round(expected,2),matched_m=round(length,2),deviation_m=round(length-expected,2),tolerance_m=round(tolerance,2),entry_coordinates=self.nodes[entry],per_road=evidence,distance_warnings=warnings,outside_tolerance=outside)
                        if all(meters(point,c[1])>5 for c in candidates):candidates.append((node,point,proof,approach))
                    attempt.update(reason='distance' if outside else 'candidate') if found else attempt.update(reason='campus_route')
                self.choose_school_candidate(stop,original,candidates,attempts,'approach')

    def infer_school_from_whole_departure(self,run,positions):
        """The same whole-leg evidence when the school is where the bus leaves from (PM runs).

        A school stop still without a road node, followed by a located stop: route the public roads of the
        leg from each junction with the school access road to that stop, keep the junctions whose length,
        DIR and turns match the route book, then walk the access-road distance back from the junction
        against the direction of travel. Only a single result becomes a candidate for review.
        """
        opposite={'N':'S','NE':'SW','E':'W','SE':'NW','S':'N','SW':'NE','W':'E','NW':'SE'}
        for stop,following in zip(run['stops'],run['stops'][1:]):
            original=stop['map'];campus=original.get('access_road')
            if original.get('status')!='school_access_pending' or not campus or 'node' in original:continue
            anchor=following['map']
            if anchor.get('status') not in {'intersection_candidate','distance_inferred_candidate'} or 'node' not in anchor:continue
            moves=[m for m in run['steps'][positions[stop['seq']]+1:positions[following['seq']]] if m['kind']=='move']
            if any(m.get('dist_m') is None for m in moves):continue
            lead=[]
            for move in moves:
                if self.road(move.get('road',''))!=campus:break
                lead.append(move)
            public=moves[len(lead):];groups=[]
            if not lead or not public:continue
            for move in public:
                road=self.road(move.get('road',''))
                if not road or road.startswith('__SCHOOL_ACCESS_'):break
                if not groups or groups[-1]['road']!=road:groups.append(dict(road=road,moves=[]))
                groups[-1]['moves'].append(move)
            else:
                allowed=[g['road'] for g in groups]
                if len(set(allowed))!=len(allowed):continue
                expected=sum(m['dist_m'] for m in public)
                rounding=sum(distance_rounding_m(move.get('dist','')) for move in public)
                tolerance=max(20,expected*.02+rounding)
                inside=sum(m['dist_m'] for m in lead)
                back=opposite.get(lead[0].get('dir'),lead[0].get('dir'))
                reverse=collections.defaultdict(list)
                for a,links in self.edges.items():
                    for b,length,name,line in links:
                        if name==campus:reverse[b].append((a,length,name,list(reversed(line))))
                candidates=[];attempts=[]
                for entry in sorted(self.roads[allowed[0]]&self.roads[campus]):
                    attempt=dict(exit_coordinates=self.nodes[entry]);attempts.append(attempt)
                    try:line,length,edges=self.path(entry,anchor['node'],allowed,moves=public,include_edges=True)
                    except ValueError:attempt.update(reason='no_route');continue
                    if not line:attempt.update(reason='no_route');continue
                    attempt.update(expected_m=round(expected,2),matched_m=round(length,2),tolerance_m=round(tolerance,2))
                    # Outside the tolerance the junction is kept, but only as a candidate a person must review.
                    outside=abs(length-expected)>tolerance
                    if abs(length-expected)>self.school_review_limit(expected,tolerance):attempt.update(reason='distance_far');continue
                    evidence,warnings=self.per_road_distances(groups,self.fold_links(edges))
                    if not reverse.get(entry):
                        # No campus edge arrives at this junction from inside (one-way in): an entrance only, not a way out.
                        attempt.update(reason='entrance_only');continue
                    try:ends=walk_distance(reverse,self.nodes,entry,campus,inside,back,source_ids=self.edge_sources)
                    except ValueError:ends=[]
                    if not ends:attempt.update(reason='campus_walk');continue
                    found=False
                    for _,point,_,_ in ends:
                        attached=self.attach(point,campus,max_offset=1)
                        if not attached:continue
                        node,point,_=attached
                        try:_,_,full_edges=self.path(node,anchor['node'],[campus]+allowed,moves=moves,include_edges=True)
                        except ValueError:continue
                        campus_length=sum(edge[2] for edge in full_edges if edge[3]==campus)
                        if abs(campus_length-inside)>1:continue
                        found=True
                        proof=dict(anchor_stop=following['seq'],anchor_coordinates=anchor['coordinates'],backwards=True,
                                   coordinates=point,road=campus,evidence=[dict(road=lead[0]['road'],expected_m=inside,matched_m=round(campus_length,2),direction=lead[0].get('dir'),distance_raw=lead[0].get('dist'),step_seq=lead[0].get('step_seq'))]+evidence)
                        departure=dict(expected_m=round(expected,2),matched_m=round(length,2),deviation_m=round(length-expected,2),tolerance_m=round(tolerance,2),exit_coordinates=self.nodes[entry],per_road=evidence,distance_warnings=warnings,outside_tolerance=outside)
                        if all(meters(point,c[1])>5 for c in candidates):candidates.append((node,point,proof,departure))
                    attempt.update(reason='distance' if outside else 'candidate') if found else attempt.update(reason='campus_route')
                self.choose_school_candidate(stop,original,candidates,attempts,'departure')

    @staticmethod
    def school_review_limit(expected,tolerance):
        """Largest whole-leg difference still offered as a school candidate for review (outside the tolerance).

        A junction a little outside the tolerance (an extra link, a longer driveway on the map) is kept for a
        person to judge; one that is far off (over twice the tolerance and over 10% of the leg) is not a
        plausible reading of the route book and is only listed with its reason.
        """
        return max(2*tolerance,expected*.10)

    def choose_school_candidate(self,stop,original,candidates,attempts,kind):
        """One whole-leg school candidate becomes the stop for review; otherwise say why there is none.

        Junctions within the distance tolerance come first. When none is, a single junction outside it is still
        offered, marked for distance review, instead of being dropped. Every junction tried is listed with
        the reason it was not used, so the review page can say why the school has no position.
        """
        within=[c for c in candidates if not c[3]['outside_tolerance']]
        pool=within or candidates
        if len(pool)!=1:
            stop['map']=dict(original,school_inference=dict(kind=kind,attempts=attempts,candidates=[c[1] for c in pool],
                                                          reason='several_candidates' if pool else 'no_candidate'))
            return
        node,point,proof,evidence=pool[0]
        outside=evidence['outside_tolerance']
        stop['map']=dict(status='distance_inferred_candidate',node=node,coordinates=point,
                         original_location=original,inference=proof,**{'school_'+kind:evidence},
                         school_inference=dict(kind=kind,attempts=attempts,reason='outside_tolerance' if outside else 'single_candidate'),
                         review_required=True,not_independent_validation=True,
                         distance_review_required=bool(evidence['distance_warnings']) or outside,
                         algorithm_version=f'school-whole-{kind}-candidate-2',
                         basis=('Route-book road sequence, explicit turns and DIR from the school to the next stop; campus distance walked back from the exit junction.'
                                if kind=='departure' else 'Route-book road sequence, explicit turns and DIR; campus distance walked on non-parking service geometry.')
                               +(' The whole-leg distance is outside the tolerance; offered only for review.' if outside else ' Per-road distance differences remain unresolved review evidence.'))

    BRIDGE_MAX_M=2000

    def free_route(self,start,end,max_states=200000):
        """Shortest drivable route on the whole map (one-way respected, any road name). Never a straight line."""
        queue=[(0.0,start)];best={start:0.0};prev={};visited=0
        while queue:
            cost,node=heapq.heappop(queue)
            if cost!=best[node]:continue
            if node==end:
                seq=[]
                while node!=start:
                    old,edge=prev[node];seq.append(edge);node=old
                seq.reverse();return seq
            visited+=1
            if visited>max_states:raise ValueError('search_limit')
            for nxt,dist,name,coords in self.edges[node]:
                if name.startswith('__SCHOOL_ACCESS_'):continue  # duplicate of the underlying ways
                total=cost+dist
                if total<best.get(nxt,float('inf')):
                    best[nxt]=total;prev[nxt]=(node,(node,nxt,dist,name,coords));heapq.heappush(queue,(total,nxt))
        raise ValueError('ordered_path_not_found')

    def bridge_leg(self,start,end,allowed,moves,incoming=None):
        """Keep a leg connected where the route book cannot be followed on the map.

        The longest start of the leg that follows the route book (roads, DIR, turns) and the longest end
        that does are kept; only the roads in between are routed by navigation on the whole map. The
        bridge is measured against the route-book lengths of the roads it replaces and is never longer
        than 1.5 x those plus 200 m, nor 2 km. Returns None when no bridge fits.
        """
        key=lambda m:self.road(m.get('road',''))or'__MISSING__'+norm(m.get('road',''))
        stage=[];entry=[]
        for move in moves:
            if not entry or key(move)!=key(entry[-1]):entry.append(move)
            stage.append(len(entry)-1)
        if len(entry)!=len(allowed):return None
        # A step without a route-book distance does not stop the bridge: only the distance comparison is
        # skipped. Its roads and turns are kept as they are, and the leg stays for review (never passes).
        incomplete=any(m.get('dist_m') is None for m in moves)
        label=lambda i:entry[i].get('road')
        def junctions(i):return sorted(self.roads.get(allowed[i],set())&self.roads.get(allowed[i+1],set()))
        prefixes=[]  # (last stage kept, end node, edges)
        for i in range(len(allowed)-2,-1,-1):
            part=[m for m,k in zip(moves,stage) if k<=i]
            for x in junctions(i):
                try:_,_,edges=self.path(start,x,allowed[:i+1],moves=part,incoming=incoming,include_edges=True)
                except ValueError:continue
                prefixes.append((i,x,edges))
            if prefixes:break
        prefixes=prefixes or [(-1,start,[])]
        found=[]
        for i,x,head in prefixes:
            for j in range(i+2,len(allowed)+1):
                skipped=[m for m,k in zip(moves,stage) if i<k<j]
                expected=sum(m['dist_m'] for m in skipped if m.get('dist_m') is not None)
                unmeasured=any(m.get('dist_m') is None for m in skipped)
                # With no route-book distance at all there is nothing to hold a bridge to: not bridged.
                if all(m.get('dist_m') is None for m in skipped):continue
                if j==len(allowed):ends=[(end,[])]
                else:
                    ends=[]
                    part=[m for m,k in zip(moves,stage) if k>=j]
                    for y in junctions(j-1):
                        try:_,_,tail=self.path(y,end,allowed[j:],moves=part,include_edges=True)
                        except ValueError:continue
                        ends.append((y,tail))
                for y,tail in ends:
                    if y==x:continue
                    try:middle=self.free_route(x,y)
                    except ValueError:continue
                    length=sum(e[2] for e in middle)
                    if length>(self.BRIDGE_MAX_M if unmeasured else min(self.BRIDGE_MAX_M,expected*1.5+200)):continue
                    found.append((length if unmeasured else abs(length-expected),i,j,head,middle,tail,expected,length))
                if found:break
            if found:break
        if not found:return None
        _,i,j,head,middle,tail,expected,length=min(found,key=lambda f:f[0])
        line=[]
        for e in head+middle+tail:line.extend(e[4] if not line else e[4][1:])
        bridge_line=[]
        for e in middle:bridge_line.extend(e[4] if not bridge_line else e[4][1:])
        skipped=[m for m,k in zip(moves,stage) if i<k<j]
        def evidence(edges,lo,hi):
            groups=[]
            for m,k in zip(moves,stage):
                if lo<=k<hi:
                    road=key(m)
                    if not groups or groups[-1]['road']!=road:groups.append(dict(road=road,moves=[]))
                    groups[-1]['moves'].append(m)
            if not groups:return []
            rows,_=self.per_road_distances(groups,self.fold_links(edges))
            return rows
        head_rows=evidence(head,0,i+1) if not incomplete else None;tail_rows=evidence(tail,j,len(allowed)) if not incomplete else None
        if head_rows is None or tail_rows is None:per_road=None
        else:
            per_road=head_rows+[dict(road=' / '.join(dict.fromkeys(m.get('road') for m in skipped)),bridged=True,
                                     expected_m=round(expected,2),matched_m=round(length,2),matched_exact_m=length,
                                     deviation_m=round(length-expected,2),direction=skipped[0].get('dir'),
                                     step_seqs=[m.get('step_seq') for m in skipped])]+tail_rows
        return dict(coordinates=line,distance_m=round(sum(e[2] for e in head+middle+tail),1),per_road=per_road,
                    bridge=dict(after=label(i) if i>=0 else None,resume=label(j) if j<len(allowed) else None,
                                skipped=list(dict.fromkeys(m.get('road') for m in skipped)),
                                step_seqs=[m.get('step_seq') for m in skipped],expected_m=round(expected,1),
                                bridged_m=round(length,1),deviation_m=None if incomplete else round(length-expected,1),
                                distance_incomplete=incomplete,
                                roads=list(dict.fromkeys(e[3] for e in middle if not e[3].startswith('__'))),
                                coordinates=bridge_line,
                                basis='Navigation route on the map between the last and next points the route book can be followed; vehicle restrictions not verified'))

    ENTRY_LOOKAHEAD_M=(50,)

    def entry_headings(self,a,b,road):
        """Headings from junction a into `road` via b: the first edge, then 50 m along the road.

        A route book's DIR describes the road being entered, not the first few metres of OSM geometry: a
        junction often starts with a short curve or slip whose own heading differs. Following the same
        road forward (never back) gives the direction a driver would call it.
        """
        def heading(p,q):return math.degrees(math.atan2((q[0]-p[0])*math.cos(p[1]*math.pi/180),q[1]-p[1]))%360
        origin=self.nodes[a];out=[heading(origin,self.nodes[b])]
        for limit in self.ENTRY_LOOKAHEAD_M:
            stack=[(b,a,meters(origin,self.nodes[b]))];ends=[];states=0
            while stack and states<400:
                node,previous,dist=stack.pop();states+=1
                nxt=[(n,coords) for n,_,name,coords in self.edges[node] if name==road and n!=previous]
                if dist>=limit or not nxt:ends.append(self.nodes[node]);continue
                for n,_ in nxt:stack.append((n,node,dist+meters(self.nodes[node],self.nodes[n])))
            out.extend(heading(origin,p) for p in ends if meters(origin,p)>1)
        return out

    def entry_heading_ok(self,a,b,road,bearing,tolerance=67.5):
        first,*along=self.entry_headings(a,b,road)
        off=lambda h:abs((h-bearing+180)%360-180)
        if off(first)<=tolerance:return True
        # A short sideways bend at the junction is judged along the road; setting off the opposite way never is.
        return off(first)<135 and any(off(h)<=tolerance for h in along)

    JUNCTION_LINK_MAX_M=30

    # service=* values that are never part of a public junction, and access=* values that close a way to a bus.
    JUNCTION_LINK_SERVICE_SKIP={'parking_aisle','driveway','drive-through','alley','emergency_access'}
    JUNCTION_LINK_ACCESS_SKIP={'private','no','customers','destination','delivery','permit'}

    def is_junction_link(self,name):
        """An unnamed way that may serve as a junction link (where it may be used is decided in junction_links).

        highway=service alone is not a reason to exclude it: OSM tags many links across a median as plain
        service (ISA.101: way 522770356, 10.9 m). Parking aisles, driveways, drive-throughs, alleys and
        emergency access are excluded by their service=* value, and private or restricted ways by access=*.
        """
        if not name.startswith('__OSM_WAY_'):return False
        if name in self.service_roads and self.service_subtypes.get(name) in self.JUNCTION_LINK_SERVICE_SKIP:return False
        return self.way_access.get(name) not in self.JUNCTION_LINK_ACCESS_SKIP

    def junction_links(self):
        """Short unnamed connectors between two named public roads: node -> [(far node, length, edges)].

        OSM often draws a turn as a few metres of unnamed way (a slip or the link across a median) between
        the two named roads. The route book names only the roads, so the link is treated as part of the
        junction when all of these hold:
        - at most JUNCTION_LINK_MAX_M in total, directed edges only (one-way still applies);
        - every way of it passes is_junction_link (not a parking aisle, driveway, private way...);
        - both ends are on named public roads: not unnamed, not service, not a school access road;
        - it is a pure connector: no other road leaves from its inner nodes, so a campus loop or a parking
          lot that happens to join two roads is never one.
        """
        if getattr(self,'_junction_links',None) is not None:return self._junction_links
        public=set()
        for name,nodes in self.roads.items():
            if not name.startswith('__') and name not in self.service_roads:public|=nodes
        joined=set()   # nodes where any other road (named, service, school access...) touches
        for name,nodes in self.roads.items():
            if not self.is_junction_link(name):joined|=nodes
        def pure(node):
            return node not in joined and all(self.is_junction_link(name) for _,_,name,_ in self.edges.get(node,[]))
        out=collections.defaultdict(list)
        for start in list(self.edges):
            if start not in public:continue
            todo=[(start,0.0,[])]
            while todo:
                node,length,chain=todo.pop()
                for nxt,dist,name,coords in self.edges[node]:
                    if not self.is_junction_link(name) or length+dist>self.JUNCTION_LINK_MAX_M:continue
                    if any(e[0]==nxt for e in chain) or nxt==start:continue
                    step=chain+[(node,nxt,dist,name,coords)]
                    if nxt in public:out[start].append((nxt,length+dist,step))
                    elif pure(nxt):todo.append((nxt,length+dist,step))
        self._junction_links=dict(out)
        return self._junction_links

    def fold_links(self,edges):
        """Path edges with each junction link counted as part of the road before it (for per-road distances)."""
        out=[]
        for a,b,dist,name,coords in edges:
            if out and self.is_junction_link(name):name=out[-1][3]
            out.append((a,b,dist,name,coords))
        return out

    def stage_reach(self,start,end,allowed,directed):
        """Index of the last route-book road that can still be followed from start, or None if end is reached."""
        links=collections.defaultdict(list)
        for a,edges in self.edges.items():
            for b,_,name,_ in edges:
                if name in allowed:
                    links[(a,name)].append(b)
                    if not directed:links[(b,name)].append(a)
        frontier={start}
        for index,road in enumerate(allowed):
            seen=set(frontier);todo=list(frontier)
            while todo:
                node=todo.pop()
                for nxt in links[(node,road)]:
                    if nxt not in seen:seen.add(nxt);todo.append(nxt)
            if index+1==len(allowed):return None if end in seen else index
            junctions=self.junction_links()
            seen|={far for node in list(seen) for far,_,_ in junctions.get(node,())}
            frontier=seen&self.roads[allowed[index+1]]
            if not frontier:return index
        return None

    def explain_leg(self,start,end,allowed,moves):
        """Why a leg has no route along the route-book roads, in terms a person can check on the map.

        Never routes anything: it only reports what the map has. Without the route book's DIR and turn
        rules, is there a path along the same roads in the same order? If not, which link is missing.
        If so, which entry headings or turns differ from the route book.
        """
        entry=[]
        for move in moves:
            road=self.road(move.get('road',''))
            if not entry or road!=self.road(entry[-1].get('road','')):entry.append(move)
        label=lambda i:entry[i].get('road') if i<len(entry) else allowed[i]
        try:
            seq=ordered_path(self.edges,self.roads,start,end,allowed,links=self.junction_links())
        except ValueError as error:
            first=(moves[0].get('road') if moves else allowed[0]);last=(moves[-1].get('road') if moves else allowed[-1])
            out=dict(free_path=False,error=str(error),first_road=first,last_road=last,start_on_first_road=start in self.roads[allowed[0]],
                     end_on_last_road=end in self.roads[allowed[-1]],
                     missing_junctions=[[label(i),label(i+1)] for i,(a,b) in enumerate(zip(allowed,allowed[1:])) if not self.roads[a]&self.roads[b]])
            directed=self.stage_reach(start,end,allowed,True);undirected=self.stage_reach(start,end,allowed,False)
            if directed is not None:
                out.update(stuck_after=label(directed),stuck_before=label(directed+1) if directed+1<len(allowed) else None,
                           one_way=undirected is None or undirected>directed)
            return out
        return dict(free_path=True,length_m=round(sum(e[2] for e in seq),1),mismatches=self.leg_mismatches(seq,entry))

    def leg_mismatches(self,seq,entry):
        """Entry headings and turns of a routed leg that differ from the route book's DIR and action."""
        def heading(a,b):return math.degrees(math.atan2((b[0]-a[0])*math.cos(a[1]*math.pi/180),b[1]-a[1]))%360
        bearings={'N':0,'NE':45,'E':90,'SE':135,'S':180,'SW':225,'W':270,'NW':315}
        groups=[]
        for edge in seq:
            line=[p for p in edge[4] if p]
            if len(line)<2 or meters(line[0],line[-1])<.01 or self.is_junction_link(edge[3]):continue
            if not groups or groups[-1]['road']!=edge[3]:groups.append(dict(road=edge[3],first=line,last=line,start=edge[0],second=edge[1]))
            else:groups[-1]['last']=line
        mismatches=[]
        for index,(group,move) in enumerate(zip(groups,entry)):
            out=heading(group['first'][0],group['first'][1])
            item=dict(road=move.get('road'),step_seq=move.get('step_seq'),dir=move.get('dir'),action=move.get('action'),map_heading=round(out))
            start_node=group.get('start')
            if move.get('dir') in bearings and not (self.entry_heading_ok(start_node,group['second'],group['road'],bearings[move['dir']])
                                                     if start_node is not None else abs((out-bearings[move['dir']]+180)%360-180)<=67.5):
                mismatches.append(dict(item,problem='direction'))
            if index:
                before=groups[index-1]['last'];delta=(out-heading(before[-2],before[-1])+180)%360-180
                action=(move.get('action') or '').lower()
                if abs(delta)>=165 or ('right' in action and not 8<delta<165) or ('left' in action and not -165<delta<-8):
                    mismatches.append(dict(item,problem='turn',turn_deg=round(delta)))
        return mismatches

    @staticmethod
    def per_road_distances(groups,edges):
        """Route-book distance per road occurrence against the matched path, with the junction tolerance max(15 m, 8%).

        Path edges come in route order, so consecutive edges of one road are one
        occurrence. When those runs line up with the groups, each occurrence is
        measured on its own (a road driven twice is two measurements). Otherwise
        roads are summed by name, which is only meaningful when no road repeats;
        a repeated road that cannot be split returns (None, None).
        """
        runs=[]
        for a,b,dist,name,coords in edges:
            if runs and runs[-1][0]==name:runs[-1][1]+=dist
            else:runs.append([name,dist])
        if [r[0] for r in runs]==[g['road'] for g in groups]:measured=[r[1] for r in runs]
        elif len({g['road'] for g in groups})==len(groups):
            actual=collections.defaultdict(float)
            for a,b,dist,name,coords in edges:actual[name]+=dist
            measured=[actual[g['road']] for g in groups]
        else:return None,None
        evidence=[];warnings=[]
        for group,matched in zip(groups,measured):
            group_expected=sum(m['dist_m'] for m in group['moves']);delta=matched-group_expected
            evidence.append(dict(road=group['moves'][0]['road'],expected_m=round(group_expected,2),matched_m=round(matched,2),matched_exact_m=matched,deviation_m=round(delta,2),direction=group['moves'][0].get('dir'),step_seqs=[m.get('step_seq') for m in group['moves']]))
            if abs(delta)>max(15,group_expected*.08):warnings.append(evidence[-1])
        return evidence,warnings

    def school_approach_prefix(self,start,moves,incoming=None):
        """Keep supported public roads without inventing a campus stop or turn."""
        if len(moves)<3:return None
        campus=self.road(moves[-1].get('road',''))
        if not campus or not campus.startswith('__SCHOOL_ACCESS_'):return None
        prefix=moves[:-2];next_road=self.road(moves[-2].get('road',''));allowed=[]
        for move in prefix:
            road=self.road(move.get('road',''))
            if not road or move.get('dist_m') is None:return None
            if not allowed or allowed[-1]!=road:allowed.append(road)
        if not next_road or next_road.startswith('__SCHOOL_ACCESS_'):return None
        expected=sum(move['dist_m'] for move in prefix);paths=[]
        for end in self.roads[allowed[-1]]&self.roads[next_road]:
            try:line,length=self.path(start,end,allowed,moves=prefix,incoming=incoming)
            except ValueError:continue
            if len(line)>1 and abs(length-expected)<=max(20,expected*.02):paths.append((line,length))
        if len(paths)!=1:return None
        line,length=paths[0]
        return dict(status='partial_school_approach',partial_coordinates=line,
                    partial_distance_m=round(length,1),partial_ends_at='public_road_junction_before_unverified_school_approach',
                    reason='school_stop_or_access_not_verified',review_required=True)

    def infer_from_anchor(self,anchor,moves,backwards=False):
        if 'node' not in anchor['map'] or not moves:return []
        roads=[self.road(move.get('road','')) for move in moves]
        if any(road is None for road in roads):return []
        if any(move.get('dist_m') is None for move in moves):return []
        edges=self.edges
        if backwards:
            edges=collections.defaultdict(list)
            for a,links in self.edges.items():
                for b,length,name,line in links:edges[b].append((a,length,name,list(reversed(line))))
        opposite={'N':'S','NE':'SW','E':'W','SE':'NW','S':'N','SW':'NE','W':'E','NW':'SE'}
        states=[(anchor['map']['node'],[],[])]
        for index,(move,road) in enumerate(zip(moves,roads)):
            target=self.roads[road]&self.roads[roads[index+1]] if index+1<len(roads) else None
            direction=move.get('dir');direction=opposite.get(direction,direction) if backwards else direction
            expected=move['dist_m']
            # Intermediate junctions have mapping/rounding differences; retain deviations as evidence.
            tolerance=max(15,expected*.08) if target is not None else 0
            following=[]
            for node,trace,evidence in states:
                for end,point,line,actual in walk_distance(edges,self.nodes,node,road,expected,direction,target,tolerance,source_ids=self.edge_sources if road.startswith('__SCHOOL_ACCESS_') else None):
                    proof=evidence+[dict(step_seq=move.get('step_seq'),page=move.get('page'),action_raw=move.get('action'),road=move.get('road'),direction=move.get('dir'),distance_raw=move.get('dist'),expected_m=expected,matched_m=round(actual,2),deviation_m=round(actual-expected,2),junction_tolerance_m=tolerance)]
                    if index==len(roads)-1:following.append((end,point,trace+line,proof))
                    elif end is not None:following.append((end,trace+line,proof))
            states=following
            if not states or len(states)>32:return []
        return [dict(coordinates=point,road=roads[-1],evidence=proof,anchor_stop=anchor['seq'],anchor_coordinates=anchor['map']['coordinates'],backwards=backwards) for _,point,_,proof in states]

    def junction_candidates(self,run,stop,positions):
        match=re.match(r'^(\d+[A-Z]?)\s+(.+?)(?:\s*\(|$)',stop['name'],re.I)
        road=stop['map'].get('access_road') or (self.road(match.group(2)) if match else None)
        if not road:return []
        index=positions[stop['seq']];steps=run['steps'];candidates=[]
        preceding=[m for m in steps[:index] if m['kind']=='move']
        following=[m for m in steps[index+1:] if m['kind']=='move']
        options=[]
        if preceding and self.road(preceding[-1].get('road',''))==road:
            start=len(preceding)-1
            while start>0 and self.road(preceding[start-1].get('road',''))==road:start-=1
            if start>0:
                other=self.road(preceding[start-1].get('road',''))
                if other:
                    previous=start-1
                    while previous>0 and self.road(preceding[previous-1].get('road',''))==other:previous-=1
                    context=self.road(preceding[previous-1].get('road','')) if previous>0 else None
                    options.append((other,preceding[start:],False,preceding[previous:start],context,preceding[start].get('action')))
        if following and self.road(following[0].get('road',''))==road:
            end=1
            while end<len(following) and self.road(following[end].get('road',''))==road:end+=1
            if end<len(following):
                other=self.road(following[end].get('road',''))
                if other:
                    following_end=end+1
                    while following_end<len(following) and self.road(following[following_end].get('road',''))==other:following_end+=1
                    context=self.road(following[following_end].get('road','')) if following_end<len(following) else None
                    options.append((other,list(reversed(following[:end])),True,following[end:following_end],context,following[end].get('action')))
        bearings={'N':0,'NE':45,'E':90,'SE':135,'S':180,'SW':225,'W':270,'NW':315}
        def tangent_matches(a,b,direction,backwards):
            if direction not in bearings:return True
            angle=math.degrees(math.atan2((b[0]-a[0])*math.cos(a[1]*math.pi/180),b[1]-a[1]))%360
            expected=(bearings[direction]+(180 if backwards else 0))%360
            return abs((angle-expected+180)%360-180)<=67.5
        for other,moves,backwards,approach,context_road,turn_action in options:
            if any(m.get('dist_m') is None for m in moves):continue
            distance=sum(m['dist_m'] for m in moves)
            if distance<=0:continue
            edges=self.edges
            if backwards:
                edges=self.comparison_reverse
                if edges is None:
                    edges=collections.defaultdict(list)
                    for a,links in self.edges.items():
                        for b,length,name,line in links:edges[b].append((a,length,name,list(reversed(line))))
            for anchor in self.roads[road]&self.roads[other]:
                if context_road and all(m.get('dist_m') is not None for m in approach):
                    expected_approach=sum(m['dist_m'] for m in approach);connected=[]
                    for remote in self.roads[other]&self.roads[context_road]:
                        try:
                            _,length=self.path(anchor,remote,[other]) if backwards else self.path(remote,anchor,[other])
                            connected.append(length)
                        except ValueError:pass
                    if not any(abs(length-expected_approach)<=max(15,expected_approach*.08) for length in connected):continue
                dirs={m.get('dir') for m in moves if m.get('dist_m',0)>0 and m.get('dir')}
                direction=next(iter(dirs)) if len(dirs)==1 else None
                if backwards and direction:direction={'N':'S','NE':'SW','E':'W','SE':'NW','S':'N','SW':'NE','W':'E','NW':'SE'}.get(direction)
                try:results=walk_distance(edges,self.nodes,anchor,road,distance,direction,source_ids=self.edge_sources if road.startswith('__SCHOOL_ACCESS_') else None)
                except ValueError:continue
                for _,point,line,_ in results:
                    pairs=[(a,b) for a,b in zip(line,line[1:]) if meters(a,b)>.1]
                    if not pairs:continue
                    if len(dirs)>1 and not tangent_matches(*pairs[0],moves[0].get('dir'),backwards):continue
                    # Use the adjacent explicit turn as well as DIR to reject the wrong branch.
                    adjacent_dir=(approach[0] if backwards else approach[-1]).get('dir') if approach else None
                    if adjacent_dir in bearings and turn_action:
                        a,b=pairs[0];heading=math.degrees(math.atan2((b[0]-a[0])*math.cos(a[1]*math.pi/180),b[1]-a[1]))%360
                        delta=((bearings[adjacent_dir]-(heading+180) if backwards else heading-bearings[adjacent_dir])+180)%360-180
                        if 'Right' in turn_action and not 8<delta<175:continue
                        if 'Left' in turn_action and not -175<delta<-8:continue
                    proof=[dict(step_seq=m.get('step_seq'),page=m.get('page'),action_raw=m.get('action'),road=m.get('road'),direction=m.get('dir'),distance_raw=m.get('dist'),expected_m=m['dist_m']) for m in moves]
                    candidates.append(dict(coordinates=point,road=road,evidence=proof,anchor_type='turn_intersection',anchor_node=anchor,anchor_roads=[road,other],anchor_coordinates=self.nodes[anchor],backwards=backwards))
        return candidates

    def compare_book_locations(self,run,positions):
        # All hypotheses use the same immutable graph snapshot. Reverse it once,
        # then attach selected points only after generating the whole batch.
        reverse=collections.defaultdict(list)
        for a,links in self.edges.items():
            for b,length,name,line in links:reverse[b].append((a,length,name,list(reversed(line))))
        self.comparison_reverse=reverse;batch=[]
        try:
            for stop in run['stops']:
                if stop['map'].get('reference_status'):continue
                try:batch.append((stop,self.junction_candidates(run,stop,positions)))
                except (ValueError,KeyError):continue
        finally:self.comparison_reverse=None
        for stop,candidates in batch:
            original=stop['map']
            if not candidates:
                if original['status'] in {'address_candidate','address_road_candidate'}:
                    reference=original.get('reference_coordinates') or original.get('building_coordinates') or original.get('coordinates')
                    stop['map']=dict(status='map_reference_only',reason='route_book_candidate_unavailable',reference_coordinates=reference,original_location=original,location_comparison=dict(state='route_book_unavailable',reference_coordinates=reference,reference_method=original['status'],policy='route_book_is_plan_authority'))
                continue
            unique=[]
            for candidate in candidates:
                if all(meters(candidate['coordinates'],old['coordinates'])>20 for old in unique):unique.append(candidate)
            reference=original.get('reference_coordinates') or original.get('building_coordinates') or original.get('coordinates')
            comparison=dict(reference_coordinates=reference,reference_method=original.get('status'),route_book_candidates=[c['coordinates'] for c in unique],policy='route_book_is_plan_authority')
            if len(unique)!=1:
                stop['map']=dict(status='ambiguous',reason='route_book_candidates_disagree',original_location=original,candidates=[c['coordinates'] for c in unique],location_comparison=dict(comparison,state='route_book_ambiguous'),inference_candidates=candidates)
                continue
            chosen=unique[0];attached=self.attach(chosen['coordinates'],chosen['road'],max_offset=1)
            if not attached:continue
            node,point,_=attached
            delta=meters(reference,point) if reference else None
            comparison.update(state='positions_differ' if delta is not None and delta>.5 else 'reference_unavailable' if delta is None else 'positions_close',route_book_coordinates=point,distance_m=round(delta,1) if delta is not None else None)
            stop['map']=dict(status='distance_inferred_candidate',coordinates=point,node=node,original_location=original,location_comparison=comparison,inference=chosen,supporting_inferences=candidates,algorithm_version='route-book-junction-distance-1',map_snapshots=self.snapshot_sources,run=run.get('run'),not_independent_validation=True,review_required=True,basis='Plan from route-book distance and DIR at a road intersection; address coordinates retained only as reference')

    def refine_ambiguous_by_route(self,run,positions):
        # Only route-book/road-intersection anchors participate; address references
        # never decide between route-book hypotheses.
        stops=run['stops'];steps=run['steps']
        for index,stop in enumerate(stops):
            location=stop['map']
            if location.get('reason')!='route_book_candidates_disagree':continue
            plausible=[]
            for candidate in location.get('inference_candidates',[]):
                attached=self.attach(candidate['coordinates'],candidate['road'],max_offset=1)
                if not attached:continue
                node,point,_=attached;checks=[]
                for offset in [-1,1]:
                    if not 0<=index+offset<len(stops):continue
                    neighbor=stops[index+offset];anchor=neighbor['map']
                    if 'node' not in anchor or anchor['status'] not in {'intersection_candidate','distance_inferred_candidate'}:continue
                    left,right=(neighbor,stop) if offset<0 else (stop,neighbor)
                    moves=[s for s in steps[positions[left['seq']]+1:positions[right['seq']]] if s['kind']=='move']
                    roads=[]
                    if any(m.get('dist_m') is None or self.road(m.get('road','')) is None for m in moves):continue
                    for move in moves:
                        road=self.road(move['road'])
                        if not roads or roads[-1]!=road:roads.append(road)
                    if not roads:continue
                    try:_,length=self.path(anchor['node'],node,roads,moves=moves) if offset<0 else self.path(node,anchor['node'],roads,moves=moves)
                    except ValueError:checks.append(dict(neighbor=neighbor['seq'],ok=False));continue
                    expected=sum(m['dist_m'] for m in moves);rounding=0
                    for move in moves:
                        raw=re.match(r'([\d.]+)\s*(km|m)',move.get('dist',''))
                        if raw:rounding+=.5*10**(-len(raw[1].split('.')[1]) if '.' in raw[1] else 0)*(1000 if raw[2]=='km' else 1)
                    tolerance=max(20,expected*.02+rounding)
                    checks.append(dict(neighbor=neighbor['seq'],expected_m=expected,matched_m=round(length,2),tolerance_m=round(tolerance,2),ok=abs(length-expected)<=tolerance))
                if checks and all(c['ok'] for c in checks):plausible.append((candidate,node,point,checks))
            unique=[]
            for candidate in plausible:
                if all(meters(candidate[2],old[2])>20 for old in unique):unique.append(candidate)
            if len(unique)!=1:continue
            candidate,node,point,checks=unique[0];comparison=dict(location['location_comparison']);reference=comparison.get('reference_coordinates')
            delta=meters(reference,point) if reference else None
            comparison.update(state='positions_differ' if delta is not None else 'reference_unavailable',route_book_coordinates=point,distance_m=round(delta,1) if delta is not None else None)
            stop['map']=dict(status='distance_inferred_candidate',node=node,coordinates=point,inference=candidate,original_location=location.get('original_location'),location_comparison=comparison,review_required=True,not_independent_validation=True,adjacent_leg_evidence=checks,algorithm_version='route-book-adjacent-leg-check-1')

    def ambiguous_segment_paths(self,left,right,allowed,moves=None,incoming=None):
        def candidates(stop):
            location=stop['map']
            if 'node' in location:return [(location['node'],str(stop['seq']))]
            result=[]
            for index,point in enumerate(location.get('location_comparison',{}).get('route_book_candidates',[])):
                source=next((c for c in location.get('inference_candidates',[]) if meters(c['coordinates'],point)<1),None)
                if source:
                    attached=self.attach(point,source['road'],max_offset=1)
                    if attached:result.append((attached[0],str(stop['seq'])+chr(97+index)))
            return result[:8]
        paths=[]
        for start,from_label in candidates(left):
            for end,to_label in candidates(right):
                try:line,length=self.path(start,end,allowed,moves=moves,incoming=incoming)
                except ValueError:continue
                if len(line)>1:paths.append(dict(coordinates=line,distance_m=round(length,1),from_candidate=from_label,to_candidate=to_label,status='unconfirmed_alternative'))
        return paths[:16]

    INFER_REASONS={'address_or_school_needs_location','road_not_in_local_map','intersection_not_found'}

    def arrival_road(self,steps,index):
        """The mapped road of the route-book move just before the stop (else just after it)."""
        before=[s for s in steps[:index] if s['kind']=='move'][-1:]
        after=[s for s in steps[index+1:] if s['kind']=='move'][:1]
        for move in before+after:
            road=self.road(move.get('road',''))
            if road and not road.startswith('__SCHOOL_ACCESS_'):return road
        return None

    def infer_missing_stops(self,run,positions):
        stops=run['stops'];steps=run['steps']
        # Only original locally matched anchors are used, avoiding unbounded error accumulation.
        anchors={stop['seq'] for stop in stops if 'node' in stop['map']}
        for index,stop in enumerate(stops):
            if 'node' in stop['map'] or stop['map']['status']=='ambiguous':continue
            if stop['map'].get('reason') not in self.INFER_REASONS and stop['map']['status'] not in {'address_candidate','school_access_pending','map_reference_only'}:continue
            # The road the stop is on: the school access road, the address street, or else the route-book road
            # the bus arrives on (an intersection whose cross street the map does not have or name the same way).
            # A stop is never placed on a road the map does not have.
            match=re.match(r'^(\d+[A-Z]?)\s+(.+?)(?:\s*\(|$)',stop['name'],re.I)
            expected_road=stop['map'].get('access_road') or (self.road(match.group(2)) if match else None) or self.arrival_road(steps,positions[stop['seq']])
            if not expected_road:
                stop['map']['inference_error']='route_book_road_not_in_map';continue
            candidates=[]
            options=[]
            if index>0 and stops[index-1]['seq'] in anchors:
                options.append((stops[index-1],[s for s in steps[positions[stops[index-1]['seq']]+1:positions[stop['seq']]] if s['kind']=='move'],False))
            if index+1<len(stops) and stops[index+1]['seq'] in anchors:
                options.append((stops[index+1],list(reversed([s for s in steps[positions[stop['seq']]+1:positions[stops[index+1]['seq']]] if s['kind']=='move'])),True))
            try:
                for anchor,moves,backwards in options:candidates.extend(self.infer_from_anchor(anchor,moves,backwards))
            except ValueError:
                stop['map']['inference_error']='inference_search_or_distance_limit';continue
            candidates=[c for c in candidates if c['road']==expected_road]
            unique=[]
            for candidate in candidates:
                if all(meters(candidate['coordinates'],old['coordinates'])>20 for old in unique):unique.append(candidate)
            if len(unique)>1:
                reference=stop['map'].get('reference_coordinates') or stop['map'].get('building_coordinates') or stop['map'].get('coordinates')
                stop['map'].update(status='ambiguous',reason='distance_inference_disagrees',candidates=[c['coordinates'] for c in unique],inference_candidates=candidates,location_comparison=dict(state='route_book_ambiguous',reference_coordinates=reference,route_book_candidates=[c['coordinates'] for c in unique],policy='route_book_is_plan_authority'));continue
            if not options:
                stop['map']['inference_error']='no_located_neighbour';continue
            if not unique:
                stop['map']['inference_error']='route_book_distance_not_on_map';continue
            chosen=unique[0];attached=self.attach(chosen['coordinates'],expected_road,max_offset=1)
            if attached:
                node,point,_=attached
                original=stop['map']
                reference=original.get('reference_coordinates') or original.get('building_coordinates') or original.get('coordinates')
                delta=meters(reference,point) if reference else None
                comparison=dict(state='positions_differ' if delta is not None and delta>.5 else 'reference_unavailable' if delta is None else 'positions_close',reference_coordinates=reference,reference_method=original.get('status'),route_book_coordinates=point,distance_m=round(delta,1) if delta is not None else None,policy='route_book_is_plan_authority')
                stop['map']=dict(original_location=original,location_comparison=comparison,status='distance_inferred_candidate',coordinates=point,node=node,basis='Route-book road, distances and DIR from a mapped anchor; manual confirmation required',inference=chosen,supporting_inferences=candidates,algorithm_version='route-book-distance-1',map_snapshots=self.snapshot_sources,run=run.get('run'),not_independent_validation=True,corroborating_anchors=sorted({c['anchor_stop'] for c in candidates}),review_required=True)

    def build(self,run):
        steps=run['steps'];positions={s['seq']:i for i,s in enumerate(steps) if s['kind']=='stop'}
        for stop in run['stops']:
            index=positions[stop['seq']]
            adjacent=[steps[i] for i in [index-1,index+1] if 0<=i<len(steps) and steps[i]['kind']=='move']
            access_roads=[move['road'] for move in adjacent if move.get('road','').upper().endswith((' ACC',' ACCESS'))]
            before=next((self.road(s.get('road','')) for s in reversed(steps[:index]) if s['kind']=='move' and self.road(s.get('road','')) and self.road(s.get('road','')) not in self.access_aliases.values()),None)
            after=next((self.road(s.get('road','')) for s in steps[index+1:] if s['kind']=='move' and self.road(s.get('road','')) and self.road(s.get('road','')) not in self.access_aliases.values()),None)
            approach_roads=[road for road in [before,after] if road and road not in self.access_aliases.values()]
            stop['map']=self.locate(stop,access_roads,approach_roads)
        self.compare_book_locations(run,positions)
        self.refine_ambiguous_by_route(run,positions)
        self.infer_missing_stops(run,positions)
        self.infer_school_from_whole_approach(run,positions)
        self.infer_school_from_whole_departure(run,positions)
        # Same place (PRD 7.4.5): a stop with no move since the stop before it is where that stop is.
        from .route_pipeline import same_place
        # The group shares the position any one member was located at: a school the bus leaves from is
        # inferred at the member right before the first move (the last one), one it arrives at at the first.
        by_seq={stop['seq']:stop for stop in run['stops']}
        groups=collections.defaultdict(list)
        for follower,leader in same_place(steps).items():
            if follower in by_seq and leader in by_seq:groups[leader].append(follower)
        for leader,followers in groups.items():
            members=[by_seq[leader]]+[by_seq[f] for f in sorted(followers)]
            source=next((m for m in members if m['map'].get('coordinates')),None) or \
                next((m for m in members if m['map'].get('candidates')),members[0])
            shared={k:v for k,v in source['map'].items() if k!='same_place_as'}
            by_seq[leader]['map']=dict(shared)
            for follower in followers:by_seq[follower]['map']=dict(shared,same_place_as=leader)
        segments=[]
        for left,right in zip(run['stops'],run['stops'][1:]):
            segment=dict(from_stop=left['seq'],to_stop=right['seq'],status='unresolved')
            segments.append(segment)
            a=left['map'];b=right['map']
            moves=[s for s in steps[positions[left['seq']]+1:positions[right['seq']]] if s['kind']=='move']
            if not moves and b.get('same_place_as') is not None:
                # The bus does not move: a zero-length leg, nothing to route or check.
                segment.update(status='same_place',distance_m=0,road_sequence=[],per_road=[])
                if a.get('coordinates'):segment['coordinates']=[a['coordinates'],a['coordinates']]
                continue
            allowed=[];missing=False
            for move in moves:
                road=self.road(move.get('road',''))
                if not road:missing=True;segment['missing_road']=move.get('road');break
                if not allowed or allowed[-1]!=road:allowed.append(road)
            if missing or not allowed:
                segment['reason']='missing_road_instructions'
                # A road the map does not have: bridge it by navigation between the parts that can be followed.
                if 'node' in a and 'node' in b and moves:
                    keys=[]
                    for move in moves:
                        key=self.road(move.get('road',''))or'__MISSING__'+norm(move.get('road',''))
                        if not keys or keys[-1]!=key:keys.append(key)
                    try:bridged=self.bridge_leg(a['node'],b['node'],keys,moves)
                    except ValueError:bridged=None
                    if bridged:
                        segment.pop('reason',None)
                        segment.update(bridged,status='road_order_candidate',road_sequence=keys,turns_verified=False,missing_road=segment.get('missing_road'))
                continue
            previous=segments[-2] if len(segments)>1 else {}
            previous_line=previous.get('coordinates',[])
            incoming=next((point for point in reversed(previous_line[:-1]) if meters(point,previous_line[-1])>.1),None) if previous_line else None
            if not a.get('coordinates') or not b.get('coordinates'):
                alternatives=self.ambiguous_segment_paths(left,right,allowed,moves=moves,incoming=incoming)
                if alternatives:segment.update(status='ambiguous_candidate_paths',reason='station_candidates_need_review',candidate_paths=alternatives)
                else:
                    school_pending=b.get('status')=='school_access_pending' or a.get('status')=='school_access_pending'
                    segment['reason']='school_stop_or_access_not_verified' if school_pending else 'stop_not_located'
                    if b.get('status')=='school_access_pending' and 'node' in a:
                        prefix=self.school_approach_prefix(a['node'],moves,incoming=incoming)
                        if prefix:segment.update(prefix)
                continue
            # Inferred curb/school candidates may lie inside an edge. Do not fabricate a connector.
            if 'node' not in a or 'node' not in b:
                segment['reason']='entrance_or_curb_needs_review';continue
            try:
                line,distance,edges=self.path(a['node'],b['node'],allowed,moves=moves,incoming=incoming,include_edges=True)
                if len(line)<2:raise ValueError('empty_path')
                segment.update(status='road_order_candidate',coordinates=line,road_sequence=allowed,distance_m=round(distance,1),turns_verified=False)
                entry=[]
                for move in moves:
                    if not entry or self.road(move.get('road',''))!=self.road(entry[-1].get('road','')):entry.append(move)
                notes=[m for m in self.leg_mismatches(edges,entry) if m['problem']=='direction']
                if notes:segment['dir_notes']=notes  # only way in on the map; the route book says otherwise
                # Same per-road evidence as the whole-approach school check (the recheck judges it), per occurrence in route order.
                if all(m.get('dist_m') is not None for m in moves):
                    groups=[]
                    for move in moves:
                        road=self.road(move.get('road',''))
                        if not groups or groups[-1]['road']!=road:groups.append(dict(road=road,moves=[]))
                        groups[-1]['moves'].append(move)
                    segment['per_road'],_=self.per_road_distances(groups,self.fold_links(edges))
                    if segment['per_road'] is None:segment['per_road_unsplit']=True
            except ValueError as error:
                segment['reason']=str(error)
                try:segment['diagnosis']=self.explain_leg(a['node'],b['node'],allowed,moves)
                except Exception:pass  # an explanation is a help only; the segment stays unrouted either way
                # Only where the route-book roads themselves do not connect on the map. When they connect but a
                # DIR or turn does not fit, that is a route error for a person, never bridged around.
                bridged=None
                if segment.get('diagnosis',{}).get('free_path') is False:
                    try:bridged=self.bridge_leg(a['node'],b['node'],allowed,moves,incoming)
                    except ValueError:bridged=None
                if bridged:
                    segment.pop('reason',None)
                    segment.update(bridged,status='road_order_candidate',road_sequence=allowed,turns_verified=False)
        for stop in run['stops']:
            comparison=stop['map'].get('location_comparison')
            if comparison and comparison.get('distance_m') is not None:
                level=classify_distance(comparison['distance_m']);comparison.update(classification=level,match_m=30,high_m=100)
                if comparison['state'] in {'positions_close','positions_differ'}:comparison['state']='positions_close' if level=='match' else 'positions_differ'
        visible=[s['map']['coordinates'] for s in run['stops'] if s['map'].get('coordinates')]
        if visible:
            xmin=min(p[0] for p in visible);xmax=max(p[0] for p in visible);ymin=min(p[1] for p in visible);ymax=max(p[1] for p in visible)
            pad_x=max(.025,(xmax-xmin)*.5);pad_y=max(.025,(ymax-ymin)*.5)
            xmin-=pad_x;xmax+=pad_x;ymin-=pad_y;ymax+=pad_y
            context=[line for line in self.context if max(p[0] for p in line)>=xmin and min(p[0] for p in line)<=xmax and max(p[1] for p in line)>=ymin and min(p[1] for p in line)<=ymax]
            labels=self.labels_within(xmin,xmax,ymin,ymax)
        else:context=[];labels=[]
        run['map']=dict(status='candidate_not_approved',map_snapshots=self.snapshot_sources,comparison_thresholds=dict(match_m=30,high_m=100),segments=segments,context=context,labels=labels,located_stops=len(visible),total_stops=len(run['stops']),limitations=['Not all turn, bus-access or vehicle restrictions verified.','Unresolved segments are not connected by straight lines.'])


def distance_rounding_m(raw):
    """Half of the last printed digit of a route-book distance (0.1 km -> 50 m, 0.10 km -> 5 m, 120 m -> 0.5 m)."""
    match=re.match(r'([\d.]+)\s*(km|m)',raw or '')
    if not match:return 0
    return .5*10**(-len(match[1].split('.')[1]) if '.' in match[1] else 0)*(1000 if match[2]=='km' else 1)
