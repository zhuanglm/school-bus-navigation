"""Local OSM candidate matching. No rider data or home address leaves the server."""
import collections
import heapq
import json
import math
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET

ALIASES={'ST':'STREET','RD':'ROAD','DR':'DRIVE','AVE':'AVENUE','CRES':'CRESCENT','CRT':'COURT','CT':'COURT','BLVD':'BOULEVARD','LN':'LANE','PKWY':'PARKWAY','PL':'PLACE','TER':'TERRACE','TERR':'TERRACE','HWY':'HIGHWAY'}

def norm(value):
    words=re.sub(r'[^A-Z0-9 ]',' ',value.upper()).split()
    return ' '.join(ALIASES.get(w,w) for w in words)

def meters(a,b):
    lon1,lat1,lon2,lat2=map(math.radians,[*a,*b])
    return 6371008.8*2*math.asin(min(1,math.sqrt(math.sin((lat2-lat1)/2)**2+math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2)))

class RoadMap:
    def __init__(self,folder):
        self.nodes={};self.roads=collections.defaultdict(set);self.edges=collections.defaultdict(list);self.known={};self.context=[];self.addresses=[];self.schools=[]
        raw=Path(folder)/'osm-area.json'
        if not raw.exists():raw=Path(folder)/'osm-roads.json'
        if raw.exists():
            data=json.loads(raw.read_text())
            self.nodes={x['id']:[x['lon'],x['lat']] for x in data['elements'] if x['type']=='node'}
            for item in data['elements']:
                tags=item.get('tags',{});point=item.get('center',item)
                if 'lon' not in point:continue
                coords=[point['lon'],point['lat']]
                if tags.get('addr:housenumber') and tags.get('addr:street'):
                    self.addresses.append((norm(tags['addr:housenumber']),norm(tags['addr:street']),coords))
                if tags.get('amenity')=='school':
                    for key in ['name','name:en','short_name']:
                        if tags.get(key):self.schools.append((norm(tags[key]),coords))
            for w in data['elements']:
                if w['type']!='way':continue
                tags=w.get('tags',{})
                if tags.get('highway') in {'footway','path','steps','cycleway','construction','proposed'}:continue
                name=norm(tags.get('name',''))
                if not name:continue
                ns=[n for n in w['nodes'] if n in self.nodes]
                self.roads[name].update(ns)
                self.context.append([self.nodes[n] for n in ns])
                for a,b in zip(ns,ns[1:]):
                    distance=meters(self.nodes[a],self.nodes[b])
                    if tags.get('oneway')!='-1':self.edges[a].append((b,distance,name,[self.nodes[a],self.nodes[b]]))
                    if tags.get('oneway') not in {'yes','true','1'}:self.edges[b].append((a,distance,name,[self.nodes[b],self.nodes[a]]))
        # Existing public-road cache broadens the covered Ottawa corridor.
        graph=Path(folder)/'corridor.graphml'
        if graph.exists():self.add_graphml(graph)
        reference=Path(folder)/'reference-route.json'
        if reference.exists():
            for stop in json.loads(reference.read_text()).get('stops',[]):
                self.known[norm(stop['label'])]=dict(coordinates=[stop['longitude'],stop['latitude']],status='previous_candidate',basis='Previous unapproved prototype candidate; manual review required')

    def add_graphml(self,path):
        tree=ET.parse(path);ns={'g':'http://graphml.graphdrawing.org/xmlns'}
        keys={x.attrib['id']:x.attrib.get('attr.name','') for x in tree.findall('g:key',ns)}
        def attrs(e):return {keys.get(x.attrib['key'],''):x.text for x in e.findall('g:data',ns)}
        for node in tree.findall('.//g:node',ns):
            d=attrs(node);self.nodes[int(node.attrib['id'])]=[float(d['x']),float(d['y'])]
        for edge in tree.findall('.//g:edge',ns):
            d=attrs(edge);a=int(edge.attrib['source']);b=int(edge.attrib['target']);names=d.get('name','')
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
        if key in self.roads:return key
        # Route books omit suffixes. Accept only a unique exact base-name match.
        suffixes=set(ALIASES.values())|{'WAY','WALK','TRAIL','PRIVATE','LINE'}
        found=[road for road in self.roads if road.split()[-1] in suffixes and ' '.join(road.split()[:-1])==key]
        return found[0] if len(found)==1 else None

    def attach(self,point,road):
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
        if gap>100:return None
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

    def locate(self,stop):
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
        first=(start,0);queue=[(0,first)];best={first:0};prev={};visited=0
        while queue:
            cost,state=heapq.heappop(queue)
            if best[state]!=cost:continue
            visited+=1
            if visited>150000:raise ValueError('search_limit')
            node,stage=state
            if node==end and stage==len(allowed)-1:
                lines=[]
                while state!=first:
                    old,line=prev[state]
                    if line:lines.append(line)
                    state=old
                merged=[]
                for line in reversed(lines):merged.extend(line if not merged else line[1:])
                return merged,cost
            options=[((n,stage),line,dist) for n,dist,name,line in self.edges[node] if name==allowed[stage]]
            if stage+1<len(allowed) and node in self.roads[allowed[stage+1]]:options.append(((node,stage+1),None,0))
            for nxt,line,extra in options:
                total=cost+extra
                if total<best.get(nxt,float('inf')):
                    best[nxt]=total;prev[nxt]=(state,line);heapq.heappush(queue,(total,nxt))
        raise ValueError('ordered_path_not_found')

    def build(self,run):
        for stop in run['stops']:stop['map']=self.locate(stop)
        segments=[];steps=run['steps'];positions={s['seq']:i for i,s in enumerate(steps) if s['kind']=='stop'}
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
            xmin=min(p[0] for p in visible)-.005;xmax=max(p[0] for p in visible)+.005;ymin=min(p[1] for p in visible)-.005;ymax=max(p[1] for p in visible)+.005
            context=[line for line in self.context if any(xmin<=p[0]<=xmax and ymin<=p[1]<=ymax for p in line)]
        else:context=[]
        run['map']=dict(status='candidate_not_approved',segments=segments,context=context[:12000],located_stops=len(visible),total_stops=len(run['stops']),limitations=['Not all turn, bus-access or vehicle restrictions verified.','Unresolved segments are not connected by straight lines.'])


def add_maps(parsed):
    folder=os.environ.get('MAP_DATA_DIR')
    if not folder:return
    roads=RoadMap(folder)
    for run in parsed['runs']:
        if run.get('error'):continue
        roads.build(run)
