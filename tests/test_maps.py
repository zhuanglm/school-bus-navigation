import json
from pathlib import Path
import tempfile
import unittest
from backend.map_builder import RoadMap

class MapTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        nodes=[{'type':'node','id':i,'lat':lat,'lon':lon} for i,lon,lat in [(1,-76,45),(2,-76.001,45.001),(3,-76.002,45),(4,-76.001,44.999)]]
        ways=[{'type':'way','id':10,'nodes':[1,2,3],'tags':{'name':'Ring Road','highway':'residential'}},{'type':'way','id':11,'nodes':[1,4,3],'tags':{'name':'Loop Drive','highway':'residential'}}]
        Path(self.temp.name,'osm-roads.json').write_text(json.dumps({'elements':nodes+ways}))
        self.roads=RoadMap(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def test_qualifier_selects_distinct_intersections(self):
        self.assertEqual(self.roads.locate({'name':'RING AT LOOP','intersection_qualifier':None})['status'],'ambiguous')
        west=self.roads.locate({'name':'RING AT LOOP (W)','intersection_qualifier':'W'})
        east=self.roads.locate({'name':'RING AT LOOP (E)','intersection_qualifier':'E'})
        self.assertEqual(west['node'],3);self.assertEqual(east['node'],1)
    def test_missing_road_is_not_silently_replaced(self):
        run={'stops':[{'seq':1,'name':'RING AT LOOP (W)','intersection_qualifier':'W'},{'seq':2,'name':'RING AT LOOP (E)','intersection_qualifier':'E'}], 'steps':[{'kind':'stop','seq':1},{'kind':'move','road':'Missing Road'},{'kind':'stop','seq':2}]}
        self.roads.build(run)
        self.assertNotIn('coordinates',run['map']['segments'][0])
    def test_route_uses_only_requested_road_and_direction(self):
        line,distance=self.roads.path(1,3,['RING ROAD'])
        self.assertEqual(line,[self.roads.nodes[n] for n in [1,2,3]])
        self.assertGreater(distance,0)
    def test_address_projection_splits_directed_edge(self):
        result=self.roads.attach([-76.0005,45.0005],'RING ROAD')
        self.assertIsNotNone(result)
        node,point,gap=result
        line,_=self.roads.path(node,3,['RING ROAD'])
        self.assertEqual(line[0],point)
        self.assertEqual(line[-1],self.roads.nodes[3])
