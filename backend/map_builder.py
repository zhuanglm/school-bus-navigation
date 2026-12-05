"""Local OSM candidate matching. No rider data or home address leaves the server."""
import collections
import json
import math
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from prototype.road_geometry import meters, ordered_path, walk_distance

ALIASES={'ST':'STREET','RD':'ROAD','DR':'DRIVE','AVE':'AVENUE','CRES':'CRESCENT','CRT':'COURT','CT':'COURT','BLVD':'BOULEVARD','LN':'LANE','PKWY':'PARKWAY','PL':'PLACE','TER':'TERRACE','TERR':'TERRACE','HWY':'HIGHWAY'}

def norm(value):
    words=re.sub(r'[^A-Z0-9 ]',' ',value.upper()).split()
    return ' '.join(ALIASES.get(w,w) for w in words)

class RoadMap:
    def __init__(self,folder):
        self.nodes={};self.roads=collections.defaultdict(set);self.edges=collections.defaultdict(list);self.known={};self.context=[];self.addresses=[];self.schools=[];self.service_roads=set();self.way_roads={};self.access_aliases={};self.access_groups={};self.reference_access_way=None;self.snapshot_sources=[]
        elements={}
        # Preserve the full feasibility road snapshot, including unnamed service ways.
        # Later area data replaces matching OSM objects, not the entire old coverage.
        for filename in ['osm-roads.json','osm-area.json']:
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
            # Anonymous ways remain real directed roads, not straight-line connectors.
            name=norm(tags.get('name','')) or '__OSM_WAY_'+str(w['id'])
            self.way_roads[w['id']]=name
            if tags.get('highway')=='service':self.service_roads.add(name)
            self.roads[name].update(ns)
            for a,b in zip(ns,ns[1:]):
                distance=meters(self.nodes[a],self.nodes[b])
                if tags.get('oneway')!='-1':self.edges[a].append((b,distance,name,[self.nodes[a],self.nodes[b]]))
                if tags.get('oneway') not in {'yes','true','1'}:self.edges[b].append((a,distance,name,[self.nodes[b],self.nodes[a]]))
        # Existing public-road cache broadens the covered Ottawa corridor.
        graph=Path(folder)/'corridor.graphml'
        if graph.exists():self.add_graphml(graph)
        reference=Path(folder)/'reference-route.json'
        if reference.exists():
            reference_data=json.loads(reference.read_text())
            self.reference_access_way=reference_data.get('school_entrance_way')
            for stop in reference_data.get('stops',[]):
                self.known[norm(stop['label'])]=dict(coordinates=[stop['longitude'],stop['latitude']],status='previous_candidate',reference_status=stop.get('status'),basis='Previous unapproved prototype candidate; manual review required')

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
            for name in names:
                name=norm(name)
                if name:
                    self.roads[name].update([a,b]);self.edges[a].append((b,float(d.get('length',meters(self.nodes[a],self.nodes[b]))),name,line))

    def road(self,name):
        key=norm(name)
        if key in self.access_aliases:return self.access_aliases[key]
        if key in self.roads:return key
        # Route books omit suffixes. Accept only a unique exact base-name match.
        suffixes=set(ALIASES.values())|{'WAY','WALK','TRAIL','PRIVATE','LINE'}
        found=[road for road in self.roads if road.split()[-1] in suffixes and ' '.join(road.split()[:-1])==key]
        return found[0] if len(found)==1 else None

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
                edges.remove(edge);edges.append((virtual,left_m,name,left));self.edges[virtual].append((target,right_m,name,right))
        return virtual,projected,gap

    def access_group(self,way_id,point):
        if way_id in self.access_groups:return self.access_groups[way_id]
        seed=self.way_roads.get(way_id)
        if seed not in self.service_roads:return None
        adjacent=collections.defaultdict(set)
        for source,edges in self.edges.items():
            if meters(self.nodes[source],point)>250:continue
            for target,_,name,_ in edges:
                if name in self.service_roads and meters(self.nodes[target],point)<=250:
                    adjacent[source].add(target);adjacent[target].add(source)
        visited=set();pending=list(self.roads[seed])
        while pending:
            node=pending.pop()
            if node in visited or meters(self.nodes[node],point)>250:continue
            visited.add(node);pending.extend(adjacent[node]-visited)
        group='__SCHOOL_ACCESS_'+str(way_id)
        self.roads[group].update(visited)
        for source in visited:
            for target,length,name,coords in list(self.edges[source]):
                if target in visited and name in self.service_roads:self.edges[source].append((target,length,group,coords))
        self.access_groups[way_id]=group
        return group

    def locate(self,stop,access_roads=()):
        label=stop['name'];clean=re.sub(r'\([^)]*\)','',label).strip()
        parts=re.split(r'\s+(?:@|AT|AND|&)\s+|\s*/\s*',clean,flags=re.I)
        if len(parts)==2:
            a,b=map(self.road,parts)
            if not a or not b:return dict(status='unresolved',reason='road_not_in_local_map')
            points=sorted(self.roads[a]&self.roads[b]);clusters=[]
            for node in points:
                if all(meters(self.nodes[node],self.nodes[old])>35 for old in clusters):clusters.append(node)
            if not clusters:return dict(status='unresolved',reason='intersection_not_found')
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
        if reference and reference.get('reference_status')=='distance_inferred':
            road=self.road(address.group(2)) if address else None
            if not address and access_roads:
                road=self.access_group(self.reference_access_way,reference['coordinates'])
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
        if len(matches)==1:return dict(status='school_center_candidate',coordinates=matches[0],basis='School centre only; bus entrance needs manual confirmation')
        existing=self.known.get(norm(re.sub(r'\bACC\b','ACCESS',label,flags=re.I)))
        if existing:return dict(existing)
        return dict(status='unresolved',reason='address_or_school_needs_location')

    def path(self,start,end,allowed):
        seq=ordered_path(self.edges,self.roads,start,end,allowed)
        line=[]
        for _,_,_,_,coords in seq:line.extend(coords if not line else coords[1:])
        return line,sum(edge[2] for edge in seq)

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
                for end,point,line,actual in walk_distance(edges,self.nodes,node,road,expected,direction,target,tolerance):
                    proof=evidence+[dict(step_seq=move.get('step_seq'),page=move.get('page'),action_raw=move.get('action'),road=move.get('road'),direction=move.get('dir'),distance_raw=move.get('dist'),expected_m=expected,matched_m=round(actual,2),deviation_m=round(actual-expected,2),junction_tolerance_m=tolerance)]
                    if index==len(roads)-1:following.append((end,point,trace+line,proof))
                    elif end is not None:following.append((end,trace+line,proof))
            states=following
            if not states or len(states)>32:return []
        return [dict(coordinates=point,road=roads[-1],evidence=proof,anchor_stop=anchor['seq'],anchor_coordinates=anchor['map']['coordinates'],backwards=backwards) for _,point,_,proof in states]

    def infer_missing_stops(self,run,positions):
        stops=run['stops'];steps=run['steps']
        # Only original locally matched anchors are used, avoiding unbounded error accumulation.
        anchors={stop['seq'] for stop in stops if 'node' in stop['map']}
        for index,stop in enumerate(stops):
            if stop['map'].get('coordinates') or stop['map']['status']=='ambiguous':continue
            if stop['map'].get('reason')!='address_or_school_needs_location':continue
            # A missing road or unrecognised school access is not invented by distance alone.
            match=re.match(r'^(\d+[A-Z]?)\s+(.+?)(?:\s*\(|$)',stop['name'],re.I)
            expected_road=self.road(match.group(2)) if match else None
            if not expected_road:continue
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
                stop['map'].update(status='ambiguous',reason='distance_inference_disagrees',candidates=[c['coordinates'] for c in unique],inference_candidates=candidates);continue
            if not unique:continue
            chosen=unique[0];attached=self.attach(chosen['coordinates'],expected_road,max_offset=1)
            if attached:
                node,point,_=attached
                stop['map']=dict(status='distance_inferred_candidate',coordinates=point,node=node,basis='Route-book road, distances and DIR from a mapped anchor; manual confirmation required',inference=chosen,supporting_inferences=candidates,algorithm_version='route-book-distance-1',map_snapshots=self.snapshot_sources,run=run.get('run'),not_independent_validation=True,corroborating_anchors=sorted({c['anchor_stop'] for c in candidates}),review_required=True)

    def build(self,run):
        steps=run['steps'];positions={s['seq']:i for i,s in enumerate(steps) if s['kind']=='stop'}
        for stop in run['stops']:
            index=positions[stop['seq']]
            adjacent=[steps[i] for i in [index-1,index+1] if 0<=i<len(steps) and steps[i]['kind']=='move']
            access_roads=[move['road'] for move in adjacent if move.get('road','').upper().endswith((' ACC',' ACCESS'))]
            stop['map']=self.locate(stop,access_roads)
        self.infer_missing_stops(run,positions)
        segments=[]
        for left,right in zip(run['stops'],run['stops'][1:]):
            segment=dict(from_stop=left['seq'],to_stop=right['seq'],status='unresolved')
            segments.append(segment)
            a=left['map'];b=right['map']
            if not a.get('coordinates') or not b.get('coordinates'):
                segment['reason']='stop_not_located';continue
            moves=[s for s in steps[positions[left['seq']]+1:positions[right['seq']]] if s['kind']=='move']
            allowed=[];missing=False
            for move in moves:
                road=self.road(move.get('road',''))
                if not road:missing=True;break
                if not allowed or allowed[-1]!=road:allowed.append(road)
            if missing or not allowed:segment['reason']='missing_road_instructions';continue
            # Inferred curb/school candidates may lie inside an edge. Do not fabricate a connector.
            if 'node' not in a or 'node' not in b:
                segment['reason']='entrance_or_curb_needs_review';continue
            try:
                line,distance=self.path(a['node'],b['node'],allowed)
                if len(line)<2:raise ValueError('empty_path')
                segment.update(status='road_order_candidate',coordinates=line,road_sequence=allowed,distance_m=round(distance,1),turns_verified=False)
            except ValueError as error:segment['reason']=str(error)
        visible=[s['map']['coordinates'] for s in run['stops'] if s['map'].get('coordinates')]
        if visible:
            xmin=min(p[0] for p in visible);xmax=max(p[0] for p in visible);ymin=min(p[1] for p in visible);ymax=max(p[1] for p in visible)
            pad_x=max(.025,(xmax-xmin)*.5);pad_y=max(.025,(ymax-ymin)*.5)
            xmin-=pad_x;xmax+=pad_x;ymin-=pad_y;ymax+=pad_y
            context=[line for line in self.context if max(p[0] for p in line)>=xmin and min(p[0] for p in line)<=xmax and max(p[1] for p in line)>=ymin and min(p[1] for p in line)<=ymax]
        else:context=[]
        run['map']=dict(status='candidate_not_approved',map_snapshots=self.snapshot_sources,segments=segments,context=context,located_stops=len(visible),total_stops=len(run['stops']),limitations=['Not all turn, bus-access or vehicle restrictions verified.','Unresolved segments are not connected by straight lines.'])


def add_maps(parsed):
    folder=os.environ.get('MAP_DATA_DIR')
    if not folder:return
    roads=RoadMap(folder)
    for run in parsed['runs']:
        if run.get('error'):continue
        roads.build(run)
