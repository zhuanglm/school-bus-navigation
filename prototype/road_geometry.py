"""Shared geometry and ordered-road search extracted from the feasibility prototype."""
import heapq
import math


def meters(a,b):
    lon1,lat1,lon2,lat2=map(math.radians,[*a,*b])
    return 6371008.8*2*math.asin(min(1,math.sqrt(math.sin((lat2-lat1)/2)**2+math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2)))


def ordered_path(edges,roads,start,end,allowed,max_states=150000,edge_filter=None,links=None):
    """Prototype Dijkstra: keep named-road stages, directed edges and original metadata.

    links (optional): node -> [(end_node, length, [edges])], short unnamed junction connectors. One may be
    used only to change from a road to the next one in the route book, as part of the junction; the
    connector edges stay in the returned path. For the edge filter the turn is still measured from the
    road before the connector (the previous node carried over is the last one on that road).
    """
    if not allowed:raise ValueError('missing_road_instructions')
    first=(start,0,start,-1) if edge_filter else (start,0);queue=[(0,first)];best={first:0};prev={};visited=0
    while queue:
        cost,state=heapq.heappop(queue)
        if cost!=best[state]:continue
        visited+=1
        if visited>max_states:raise ValueError('search_limit')
        node,stage=state[:2]
        if node==end and stage==len(allowed)-1:
            seq=[]
            while state!=first:
                old,edge=prev[state]
                if isinstance(edge,list):seq.extend(reversed(edge))
                elif edge:seq.append(edge)
                state=old
            seq.reverse();return seq
        options=[]
        for n,dist,name,metadata in edges[node]:
            if name!=allowed[stage]:continue
            if edge_filter and not edge_filter(state[2],node,n,stage,state[3]):continue
            nxt=(n,stage,node,stage) if edge_filter else (n,stage)
            options.append((nxt,(node,n,dist,name,metadata),dist))
        if stage+1<len(allowed) and node in roads[allowed[stage+1]]:
            nxt=(node,stage+1,state[2],state[3]) if edge_filter else (node,stage+1)
            options.append((nxt,None,0))
        if links and stage+1<len(allowed):
            for far,length,chain in links.get(node,()):
                if far not in roads[allowed[stage+1]] or far==node:continue
                nxt=(far,stage+1,state[2],state[3]) if edge_filter else (far,stage+1)
                options.append((nxt,chain,length))
        for nxt,edge,extra in options:
            total=cost+extra
            if total<best.get(nxt,float('inf')):
                best[nxt]=total;prev[nxt]=(state,edge);heapq.heappush(queue,(total,nxt))
    raise ValueError('ordered_path_not_found')


def split_line(line,from_start):
    """Prototype distance-based stop placement: split actual road geometry, never a chord."""
    left=[line[0]]
    for k,(a,b) in enumerate(zip(line,line[1:])):
        length=meters(a,b)
        if from_start<=length:
            ratio=from_start/length if length else 0
            point=[a[j]+(b[j]-a[j])*ratio for j in (0,1)]
            return left+[point],[point]+line[k+1:]
        left.append(b);from_start-=length
    raise ValueError('split_past_end')


def walk_distance(edges,nodes,start,road,distance,direction=None,target_nodes=None,tolerance=0,max_states=20000,source_ids=None):
    """Walk actual directed road geometry; use prototype split_line at the final distance."""
    if distance<0 or distance>20000:raise ValueError('inference_distance_out_of_range')
    bearings={'N':0,'NE':45,'E':90,'SE':135,'S':180,'SW':225,'W':270,'NW':315}
    origin=nodes[start];results=[];pending=[(start,0,{start},[origin],None)];visited=0
    def heading_matches(point):
        if direction not in bearings:return True
        dx=(point[0]-origin[0])*math.cos(origin[1]*math.pi/180);dy=point[1]-origin[1]
        if math.hypot(dx,dy)<1e-10:return distance==0
        angle=math.degrees(math.atan2(dx,dy))%360
        delta=abs((angle-bearings[direction]+180)%360-180)
        return delta<=67.5
    while pending:
        node,cost,seen,line,previous_source=pending.pop();visited+=1
        if visited>max_states:raise ValueError('inference_search_limit')
        if target_nodes is not None and node in target_nodes and abs(cost-distance)<=tolerance and heading_matches(nodes[node]):results.append((node,nodes[node],line,cost))
        outgoing=[edge for edge in edges[node] if edge[2]==road and edge[0] not in seen]
        if source_ids and previous_source is not None:
            same=[edge for edge in outgoing if source_ids.get((node,edge[0],road),source_ids.get((edge[0],node,road)))==previous_source]
            if same:outgoing=same
        for nxt,_,name,coords in outgoing:
            source=source_ids.get((node,nxt,road),source_ids.get((nxt,node,road))) if source_ids else None
            length=sum(meters(a,b) for a,b in zip(coords,coords[1:]))
            if length<=1e-6:continue
            if target_nodes is None and cost<=distance<=cost+length:
                left,_=split_line(coords,distance-cost);point=left[-1]
                if heading_matches(point):results.append((nxt if meters(point,nodes[nxt])<.01 else None,point,line+left[1:],distance))
            elif cost+length<=distance+tolerance:
                pending.append((nxt,cost+length,seen|{nxt},line+coords[1:],source))
        if len(results)>64:raise ValueError('inference_too_many_candidates')
    unique=[]
    for candidate in results:
        if all(meters(candidate[1],old[1])>5 for old in unique):unique.append(candidate)
    return unique
