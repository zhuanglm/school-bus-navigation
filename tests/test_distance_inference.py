import json
from pathlib import Path
import tempfile
import unittest
from backend.map_builder import RoadMap
from prototype.road_geometry import meters

class InferenceTests(unittest.TestCase):
    def make_map(self,elements,reference=None):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        Path(temp.name,'osm-roads.json').write_text(json.dumps({'elements':elements}))
        if reference:Path(temp.name,'reference-route.json').write_text(json.dumps(reference))
        return RoadMap(temp.name)

    @staticmethod
    def node(i,x,y):return dict(type='node',id=i,lon=x,lat=y)
    @staticmethod
    def way(i,nodes,name=None,highway='residential',oneway=None):
        tags={'highway':highway}
        if name:tags['name']=name
        if oneway:tags['oneway']=oneway
        return dict(type='way',id=i,nodes=nodes,tags=tags)

    def curved_map(self,oneway=None):
        nodes=[self.node(1,-76,45),self.node(2,-75.999,45),self.node(3,-75.999,45.001),self.node(4,-75.998,45.001),self.node(5,-76,44.999),self.node(6,-75.998,45.002)]
        return self.make_map(nodes+[self.way(10,[1,2,3,4],'Winding Road',oneway=oneway),self.way(11,[5,1],'Start Road'),self.way(12,[4,6],'End Road')])

    def test_missing_address_follows_arc_length_and_direction(self):
        road=self.curved_map()
        distance=meters(road.nodes[1],road.nodes[2])+meters(road.nodes[2],road.nodes[3])/2
        run={'run':'TEST.1','stops':[dict(seq=1,name='Winding AT Start',intersection_qualifier=None),dict(seq=2,name='999 Winding')], 'steps':[dict(kind='stop',seq=1),dict(kind='move',road='Winding Road',dist_m=distance,dist=str(distance)+' m',dir='NE',step_seq=2),dict(kind='stop',seq=2)]}
        road.build(run);point=run['stops'][1]['map']
        self.assertEqual(point['status'],'distance_inferred_candidate');self.assertTrue(point['review_required'])
        self.assertLess(meters(point['coordinates'],[-75.999,45.0005]),.01)
        self.assertEqual(point['inference']['anchor_stop'],1)
        self.assertGreaterEqual(len(run['map']['segments'][0]['coordinates']),3)

    def test_reverse_inference_preserves_original_oneway(self):
        road=self.curved_map(oneway='yes')
        run={'run':'TEST.2','stops':[dict(seq=1,name='999 Winding'),dict(seq=2,name='Winding AT End',intersection_qualifier=None)],'steps':[dict(kind='stop',seq=1),dict(kind='move',road='Winding Road',dist_m=30,dist='30 m',dir='E',step_seq=2),dict(kind='stop',seq=2)]}
        road.build(run);point=run['stops'][0]['map']
        self.assertEqual(point['status'],'distance_inferred_candidate');self.assertTrue(point['inference']['backwards'])
        self.assertIn('coordinates',run['map']['segments'][0])
        with self.assertRaises(ValueError):road.path(4,point['node'],['WINDING ROAD'])

    def test_fork_remains_ambiguous(self):
        road=self.make_map([self.node(1,-76,45),self.node(2,-75.997,45.002),self.node(3,-75.997,44.998),self.node(4,-76.001,45),self.way(10,[1,2],'Fork Road'),self.way(11,[1,3],'Fork Road'),self.way(12,[4,1],'Cross Road')])
        run={'run':'TEST.3','stops':[dict(seq=1,name='Fork AT Cross',intersection_qualifier=None),dict(seq=2,name='999 Fork')],'steps':[dict(kind='stop',seq=1),dict(kind='move',road='Fork Road',dist_m=100,dir='E'),dict(kind='stop',seq=2)]}
        road.build(run);point=run['stops'][1]['map']
        self.assertEqual(point['status'],'ambiguous');self.assertNotIn('coordinates',point)
        self.assertNotIn('coordinates',run['map']['segments'][0])

    def test_unnamed_school_service_geometry_is_visible_and_connected(self):
        road=self.make_map([self.node(1,-76,45),self.node(2,-75.999,45),self.node(3,-75.998,45),self.node(4,-75.997,45),self.node(5,-76,44.999),self.way(10,[1,2,3],'Main Road'),self.way(11,[5,1],'Cross Road'),self.way(20,[3,4],highway='service')],reference={'school_entrance_way':20,'stops':[{'label':'Example School Access','longitude':-75.9975,'latitude':45,'status':'distance_inferred'}]})
        run={'run':'TEST.4','stops':[dict(seq=1,name='Main AT Cross',intersection_qualifier=None),dict(seq=2,name='Example School ACC')],'steps':[dict(kind='stop',seq=1),dict(kind='move',road='Main Road',dist_m=150),dict(kind='move',road='New Example School ACC',dist_m=40),dict(kind='stop',seq=2)]}
        road.build(run)
        self.assertTrue(any([-75.997,45] in line for line in run['map']['context']))
        leg=run['map']['segments'][0];self.assertIn('coordinates',leg)
        self.assertLess(meters(leg['coordinates'][-1],[-75.9975,45]),.01)

    def test_background_road_crossing_view_is_not_discarded(self):
        road=self.curved_map();crossing=[[-76.1,45],[-75.9,45]];road.context.append(crossing)
        run={'run':'TEST.5','stops':[dict(seq=1,name='Winding AT Start',intersection_qualifier=None),dict(seq=2,name='Winding AT End',intersection_qualifier=None)],'steps':[dict(kind='stop',seq=1),dict(kind='move',road='Winding Road'),dict(kind='stop',seq=2)]}
        road.build(run)
        self.assertIn(crossing,run['map']['context'])
