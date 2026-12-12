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
    def way(i,nodes,name=None,highway='residential',oneway=None,**extra):
        tags={'highway':highway,**extra}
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

    def test_intersection_with_unmapped_cross_street_follows_route_book(self):
        # The cross street is not in the map, so the stop is placed by the route-book road and distance
        # from the previous located stop instead of being left empty.
        road=self.curved_map()
        distance=meters(road.nodes[1],road.nodes[2])+meters(road.nodes[2],road.nodes[3])/2
        run={'run':'TEST.10','stops':[dict(seq=1,name='Winding AT Start',intersection_qualifier=None),dict(seq=2,name='Winding AT Missing Lane',intersection_qualifier=None)],'steps':[dict(kind='stop',seq=1),dict(kind='move',road='Winding Road',dist_m=distance,dist=str(distance)+' m',dir='NE',step_seq=2),dict(kind='stop',seq=2)]}
        road.build(run);point=run['stops'][1]['map']
        self.assertEqual(point['status'],'distance_inferred_candidate');self.assertTrue(point['review_required'])
        self.assertEqual(point['original_location']['reason'],'road_not_in_local_map')
        self.assertEqual(point['inference']['road'],'WINDING ROAD')
        self.assertLess(meters(point['coordinates'],[-75.999,45.0005]),.01)

    def test_intersection_with_unmapped_cross_street_infers_back_from_next_stop(self):
        road=self.curved_map()
        run={'run':'TEST.11','stops':[dict(seq=1,name='Winding AT Missing Lane',intersection_qualifier=None),dict(seq=2,name='Winding AT End',intersection_qualifier=None)],'steps':[dict(kind='stop',seq=1),dict(kind='move',road='Winding Road',dist_m=30,dist='30 m',dir='E',step_seq=2),dict(kind='stop',seq=2)]}
        road.build(run);point=run['stops'][0]['map']
        self.assertEqual(point['status'],'distance_inferred_candidate');self.assertTrue(point['inference']['backwards'])

    def test_unmapped_route_book_road_is_reported_not_invented(self):
        road=self.curved_map()
        run={'run':'TEST.12','stops':[dict(seq=1,name='Winding AT Start',intersection_qualifier=None),dict(seq=2,name='Nowhere AT Missing Lane',intersection_qualifier=None)],'steps':[dict(kind='stop',seq=1),dict(kind='move',road='Nowhere Road',dist_m=50,dist='50 m',dir='E',step_seq=2),dict(kind='stop',seq=2)]}
        road.build(run);point=run['stops'][1]['map']
        self.assertNotIn('coordinates',point)
        self.assertEqual(point['inference_error'],'route_book_road_not_in_map')

    def test_fork_remains_ambiguous(self):
        road=self.make_map([self.node(1,-76,45),self.node(2,-75.997,45.002),self.node(3,-75.997,44.998),self.node(4,-76.001,45),self.way(10,[1,2],'Fork Road'),self.way(11,[1,3],'Fork Road'),self.way(12,[4,1],'Cross Road')])
        run={'run':'TEST.3','stops':[dict(seq=1,name='Fork AT Cross',intersection_qualifier=None),dict(seq=2,name='999 Fork')],'steps':[dict(kind='stop',seq=1),dict(kind='move',road='Fork Road',dist_m=100,dir='E'),dict(kind='stop',seq=2)]}
        road.build(run);point=run['stops'][1]['map']
        self.assertEqual(point['status'],'ambiguous');self.assertNotIn('coordinates',point)
        self.assertNotIn('coordinates',run['map']['segments'][0])
        self.assertEqual(len(run['map']['segments'][0]['candidate_paths']),2)

    def test_unnamed_school_service_geometry_is_visible_and_connected(self):
        road=self.make_map([self.node(1,-76,45),self.node(2,-75.999,45),self.node(3,-75.998,45),self.node(4,-75.997,45),self.node(5,-76,44.999),self.way(10,[1,2,3],'Main Road'),self.way(11,[5,1],'Cross Road'),self.way(20,[3,4],highway='service')],reference={'school_entrance_way':20,'stops':[{'label':'Example School Access','longitude':-75.9975,'latitude':45,'status':'distance_inferred'}]})
        run={'run':'TEST.4','stops':[dict(seq=1,name='Main AT Cross',intersection_qualifier=None),dict(seq=2,name='Example School ACC')],'steps':[dict(kind='stop',seq=1),dict(kind='move',road='Main Road',dist_m=150),dict(kind='move',road='New Example School ACC',dist_m=40),dict(kind='stop',seq=2)]}
        road.build(run)
        self.assertTrue(any([-75.997,45] in line for line in run['map']['context']))
        leg=run['map']['segments'][0];self.assertIn('coordinates',leg)
        self.assertAlmostEqual(meters(leg['coordinates'][-2],leg['coordinates'][-1]),40,places=2)
        self.assertTrue(run['stops'][1]['map']['original_location']['legacy_reference_rejected'])

    def test_background_road_crossing_view_is_not_discarded(self):
        road=self.curved_map();crossing=[[-76.1,45],[-75.9,45]];road.context.append(crossing)
        run={'run':'TEST.5','stops':[dict(seq=1,name='Winding AT Start',intersection_qualifier=None),dict(seq=2,name='Winding AT End',intersection_qualifier=None)],'steps':[dict(kind='stop',seq=1),dict(kind='move',road='Winding Road'),dict(kind='stop',seq=2)]}
        road.build(run)
        self.assertIn(crossing,run['map']['context'])

    def test_existing_address_is_reference_not_plan_authority(self):
        road=self.curved_map();reference=[-75.999,45.001]
        road.addresses.append(('999','WINDING ROAD',reference))
        run={'run':'TEST.6','stops':[dict(seq=1,name='999 Winding')],'steps':[dict(kind='move',road='Start Road',dist_m=0,dir='N',action='Start'),dict(kind='move',road='Winding Road',dist_m=40,dist='40 m',dir='E',action='Right',step_seq=2),dict(kind='stop',seq=1)]}
        road.build(run);stop=run['stops'][0]['map'];comparison=stop['location_comparison']
        self.assertEqual(stop['status'],'distance_inferred_candidate')
        self.assertEqual(comparison['reference_coordinates'],reference)
        self.assertEqual(comparison['route_book_coordinates'],stop['coordinates'])
        self.assertNotEqual(stop['coordinates'],reference)
        self.assertGreater(comparison['distance_m'],100)
        self.assertEqual(comparison['policy'],'route_book_is_plan_authority')
        self.assertEqual(stop['inference']['anchor_type'],'turn_intersection')

    def test_school_without_private_reference_uses_actual_service_roads(self):
        elements=[self.node(1,-76,45),self.node(2,-75.999,45),self.node(3,-75.998,45),self.node(4,-75.997,45),self.node(5,-76,44.999),self.way(10,[1,2,3],'Main Road'),self.way(11,[5,1],'Cross Road'),self.way(20,[3,4],highway='service')]
        school=self.node(6,-75.9972,45.0001);school['tags']={'amenity':'school','name':'Example Secondary School'};elements.append(school)
        road=self.make_map(elements);distance=meters(road.nodes[1],road.nodes[3])
        run={'run':'TEST.7','stops':[dict(seq=1,name='Main AT Cross',intersection_qualifier=None),dict(seq=2,name='Example School ACC')],'steps':[dict(kind='stop',seq=1),dict(kind='move',road='Main Road',dist_m=distance,dir='E',action='Continue'),dict(kind='move',road='Example PSS ACC',dist_m=40,dist='40 m',dir='E',action='Continue'),dict(kind='stop',seq=2)]}
        road.build(run)
        self.assertEqual(run['stops'][1]['map']['status'],'distance_inferred_candidate')
        self.assertIn('coordinates',run['map']['segments'][0])

    def test_ambiguous_book_candidates_do_not_fall_back_to_address(self):
        from unittest.mock import patch
        road=self.curved_map();reference=[-75.999,45.001]
        road.addresses.append(('999','WINDING ROAD',reference))
        run={'run':'TEST.8','stops':[dict(seq=1,name='999 Winding')],'steps':[dict(kind='stop',seq=1)]}
        candidates=[dict(coordinates=[-75.9995,45],road='WINDING ROAD'),dict(coordinates=[-75.9985,45.001],road='WINDING ROAD')]
        with patch.object(road,'junction_candidates',return_value=candidates):road.build(run)
        result=run['stops'][0]['map']
        self.assertEqual(result['status'],'ambiguous');self.assertNotIn('node',result);self.assertNotIn('coordinates',result)
        self.assertEqual(result['location_comparison']['reference_coordinates'],reference)
        self.assertEqual(len(result['location_comparison']['route_book_candidates']),2)

    def test_school_distance_keeps_existing_way_at_unmentioned_fork(self):
        from prototype.road_geometry import walk_distance
        nodes={1:[-76,45],2:[-75.999,45],3:[-75.998,45],4:[-75.998,45.001]}
        group='SCHOOL';edges={1:[(2,meters(nodes[1],nodes[2]),group,[nodes[1],nodes[2]])],2:[(3,meters(nodes[2],nodes[3]),group,[nodes[2],nodes[3]]),(4,meters(nodes[2],nodes[4]),group,[nodes[2],nodes[4]])],3:[],4:[]}
        distance=meters(nodes[1],nodes[2])+25
        self.assertEqual(len(walk_distance(edges,nodes,1,group,distance)),2)
        sources={(1,2,group):10,(2,3,group):10,(2,4,group):20}
        candidates=walk_distance(edges,nodes,1,group,distance,source_ids=sources)
        self.assertEqual(len(candidates),1);self.assertAlmostEqual(candidates[0][1][1],45)

    def test_no_book_candidate_keeps_address_as_reference_only(self):
        from unittest.mock import patch
        road=self.curved_map();reference=[-75.999,45.001]
        road.addresses.append(('999','WINDING ROAD',reference))
        run={'run':'TEST.9','stops':[dict(seq=1,name='999 Winding')],'steps':[dict(kind='stop',seq=1)]}
        with patch.object(road,'junction_candidates',return_value=[]):road.build(run)
        result=run['stops'][0]['map']
        self.assertEqual(result['status'],'map_reference_only')
        self.assertNotIn('node',result);self.assertNotIn('coordinates',result)
        self.assertEqual(result['location_comparison']['reference_coordinates'],reference)
        self.assertEqual(result['location_comparison']['state'],'route_book_unavailable')

    def test_adjacent_route_book_distances_reject_wrong_stop_candidate(self):
        from unittest.mock import patch
        road=self.curved_map();correct=road.nodes[2];incorrect=road.nodes[3]
        first=meters(road.nodes[1],correct);rest=meters(correct,incorrect)+meters(incorrect,road.nodes[4])
        run={'run':'TEST.10','stops':[dict(seq=1,name='Winding AT Start',intersection_qualifier=None),dict(seq=2,name='999 Winding'),dict(seq=3,name='Winding AT End',intersection_qualifier=None)],'steps':[dict(kind='stop',seq=1),dict(kind='move',road='Winding Road',dist_m=first,dist=str(first)+' m',dir='E'),dict(kind='stop',seq=2),dict(kind='move',road='Winding Road',dist_m=rest,dist=str(rest)+' m',dir='NE'),dict(kind='stop',seq=3)]}
        candidates=[dict(coordinates=correct,road='WINDING ROAD',evidence=[]),dict(coordinates=incorrect,road='WINDING ROAD',evidence=[])]
        with patch.object(road,'junction_candidates',side_effect=lambda _,stop,__:candidates if stop['seq']==2 else []):road.build(run)
        result=run['stops'][1]['map']
        self.assertEqual(result['status'],'distance_inferred_candidate')
        self.assertLess(meters(result['coordinates'],correct),.01)
        self.assertTrue(all(check['ok'] for check in result['adjacent_leg_evidence']))
        self.assertTrue(all(segment.get('coordinates') for segment in run['map']['segments']))

    def parking_reference_map(self,only_parking=False):
        elements=[self.node(1,-76,45),self.node(2,-75.999,45),self.node(3,-75.998,45),
                  self.node(4,-75.997,45),self.node(5,-75.999,45.0005),self.node(6,-76,44.999),
                  self.way(10,[1,2,3],'Main Road'),self.way(11,[6,1],'Cross Road')]
        parking=self.way(20,[2,5],highway='service');parking['tags']['service']='parking_aisle';elements.append(parking)
        if not only_parking:elements.append(self.way(21,[3,4],highway='service',oneway='yes'))
        return self.make_map(elements,reference={'school_entrance_way':20,'stops':[dict(label='Example School ACC',longitude=-75.999,latitude=45.0005,status='distance_inferred')]})

    def test_legacy_parking_point_does_not_override_current_book_stop(self):
        road=self.parking_reference_map();distance=meters(road.nodes[1],road.nodes[3])
        run={'run':'TEST.SCHOOL','stops':[dict(seq=1,name='Main AT Cross',intersection_qualifier=None),dict(seq=2,name='Example School ACC')],
             'steps':[dict(kind='stop',seq=1),dict(kind='move',road='Main Road',dist_m=distance,dir='E'),
                      dict(kind='move',road='Example School ACC',dist_m=40,dir='E',action='Continue'),dict(kind='stop',seq=2)]}
        road.build(run);stop=run['stops'][1]['map']
        self.assertEqual(stop['status'],'distance_inferred_candidate')
        self.assertTrue(stop['original_location']['legacy_reference_rejected'])
        self.assertGreater(meters(stop['coordinates'],road.nodes[5]),50)
        self.assertAlmostEqual(meters(road.nodes[3],stop['coordinates']),40,places=2)
        self.assertNotIn(road.nodes[5],run['map']['segments'][0]['coordinates'])

    def test_school_direction_conflict_keeps_stop_pending_without_legacy_fallback(self):
        road=self.parking_reference_map();distance=meters(road.nodes[1],road.nodes[3])
        run={'run':'TEST.SCHOOL.CONFLICT','stops':[dict(seq=1,name='Main AT Cross',intersection_qualifier=None),dict(seq=2,name='Example School ACC')],
             'steps':[dict(kind='stop',seq=1),dict(kind='move',road='Main Road',dist_m=distance,dir='E'),
                      dict(kind='move',road='Example School ACC',dist_m=40,dir='W'),dict(kind='stop',seq=2)]}
        road.build(run);stop=run['stops'][1]['map']
        self.assertEqual(stop['status'],'school_access_pending')
        self.assertNotIn('coordinates',stop)
        self.assertNotIn('coordinates',run['map']['segments'][0])
        self.assertEqual(run['map']['segments'][0]['reason'],'school_stop_or_access_not_verified')

    def test_parking_only_is_not_promoted_to_school_bus_access(self):
        road=self.parking_reference_map(only_parking=True)
        self.assertIsNone(road.access_group(20,road.nodes[5]))
        stop=road.locate(dict(name='Example School ACC'),['Example School ACC'],['MAIN ROAD'])
        self.assertNotIn('coordinates',stop)
        self.assertEqual(stop['reason'],'school_access_not_verified')

    def test_school_building_center_is_context_not_stop(self):
        school=self.node(1,-76,45);school['tags']={'amenity':'school','name':'Example School'}
        road=self.make_map([school]);stop=road.locate(dict(name='Example School'))
        self.assertNotIn('coordinates',stop)
        self.assertEqual(stop['school_center_coordinates'],road.nodes[1])

    def test_school_partial_route_stops_before_unverified_approach(self):
        road=self.curved_map();road.access_aliases['CAMPUS ACCESS']='__SCHOOL_ACCESS_TEST'
        distance=sum(meters(road.nodes[a],road.nodes[b]) for a,b in [(1,2),(2,3),(3,4)])
        moves=[dict(road='Winding Road',dist_m=distance),dict(road='End Road',dist_m=20),dict(road='Campus Access',dist_m=30)]
        partial=road.school_approach_prefix(1,moves)
        self.assertEqual(partial['partial_coordinates'][-1],road.nodes[4])
        self.assertNotIn('coordinates',partial)
        self.assertTrue(partial['review_required'])
        moves[0]['dist_m']=1
        self.assertIsNone(road.school_approach_prefix(1,moves))

    def test_possessive_apostrophe_is_optional_in_stop_names(self):
        road=self.make_map([self.node(1,-76.0,45.0),self.node(2,-75.999,45.0),self.node(3,-75.999,45.001),
                            self.way(10,[1,2],"Shirley's Brook Drive"),self.way(11,[2,3],'Aberfoyle Road')])
        for name in ('SHIRLEYS BROOK AT ABERFOYLE',"SHIRLEY'S BROOK AT ABERFOYLE",'SHIRLEY\u2019S BROOK AT ABERFOYLE'):
            self.assertEqual(road.locate(dict(name=name))['status'],'intersection_candidate',name)
        self.assertEqual(road.road("SHIRLEY'S BROOK DR"),road.road('SHIRLEYS BROOK DR'))
        missing=road.locate(dict(name='SHIRLEYS BROOK AT NOWHERE'))
        self.assertEqual((missing['reason'],missing['roads']),('road_not_in_local_map',['NOWHERE']))
        from backend.location_library import match_key
        self.assertEqual(match_key('SHIRLEYS BROOK AT ABERFOYLE'),match_key("SHIRLEY'S BROOK AT ABERFOYLE"))
        self.assertEqual(match_key('347 BAYVIEW (2) Eff: 6/24/2024'),match_key('347 BAYVIEW (2)'))

    def test_street_names_come_with_the_map(self):
        road=self.make_map([self.node(1,-76.0,45.0),self.node(2,-75.999,45.0),self.node(3,-75.999,45.001),
                            self.way(10,[1,2],"Shirley's Brook Drive"),self.way(11,[2,3],'Aberfoyle Road'),self.way(12,[1,3])])
        labels=road.labels_within(-76.01,-75.99,44.99,45.01)
        self.assertEqual(sorted(l['name'] for l in labels),['Aberfoyle Road',"Shirley's Brook Drive"])  # unnamed ways have none
        self.assertEqual(road.labels_within(-75.0,-74.9,44.99,45.01),[])

    def junction_link_map(self,**link):
        # A divided road: TERRY FOX northbound 1-2-5, southbound 5-3. OLD SECOND leaves from 3 to the north-west.
        # The left turn from the northbound side is a ~9 m unnamed link 2-3 across the median, tagged as in
        # OSM at the real junction (way 522770356): highway=service and nothing else.
        link=link or dict(highway='service')
        return self.make_map([self.node(1,-76.0,45.0),self.node(2,-75.999,45.0007),self.node(5,-75.998,45.0014),
                              self.node(3,-75.99908,45.00076),self.node(4,-76.0,45.0015),
                              self.way(10,[1,2,5],'Terry Fox Drive',oneway='yes'),self.way(11,[5,3],'Terry Fox Drive',oneway='yes'),
                              self.way(12,[3,4],'Old Second Line Road'),self.way(13,[2,3],**link)])

    def test_short_unnamed_link_is_part_of_the_junction(self):
        road=self.junction_link_map()
        allowed=[road.road('TERRY FOX DR'),road.road('OLD SECOND LINE RD')]
        moves=[dict(road='TERRY FOX DR',dir='NE',action='Continue',step_seq=1),dict(road='OLD SECOND LINE RD',dir='NW',action='Left',step_seq=2)]
        line,length,edges=road.path(1,4,allowed,moves=moves,include_edges=True)
        self.assertEqual([e[1] for e in edges],[2,3,4])                     # across the link, no loop round the median
        direct=meters(road.nodes[1],road.nodes[2])+meters(road.nodes[2],road.nodes[3])+meters(road.nodes[3],road.nodes[4])
        self.assertAlmostEqual(length,direct,places=3)
        self.assertEqual(road.leg_mismatches(edges,moves),[])               # the left turn is a left turn
        folded=[e[3] for e in road.fold_links(edges)]
        self.assertEqual(folded,[allowed[0],allowed[0],allowed[1]])          # link length counts with TERRY FOX
        # Without the link the only way onto OLD SECOND is back down the other carriageway: a right turn.
        road._junction_links={}
        with self.assertRaises(ValueError):road.path(1,4,allowed,moves=moves)
        diagnosis=road.explain_leg(1,4,allowed,moves)
        self.assertEqual([(m['problem'],m['road']) for m in diagnosis['mismatches']],[('turn','OLD SECOND LINE RD')])
        self.assertGreater(diagnosis['mismatches'][0]['turn_deg'],0)

    def test_links_exclude_parking_driveways_private_ways_and_campus_roads(self):
        for tags in [dict(highway='service',service='parking_aisle'),dict(highway='service',service='driveway'),
                     dict(highway='service',service='drive-through'),dict(highway='service',access='private'),
                     dict(highway='tertiary',access='no')]:
            self.assertEqual(self.junction_link_map(**tags).junction_links(),{},tags)
        self.assertNotEqual(self.junction_link_map(highway='tertiary').junction_links(),{})
        # A short service way whose inner node is joined by a campus road is a campus entrance, not a link.
        road=self.make_map([self.node(1,-76.0,45.0),self.node(2,-75.999,45.0),self.node(3,-75.999,45.0002),self.node(4,-75.999,45.001),
                            self.node(5,-75.99905,45.0001),self.node(6,-75.998,45.0001),
                            self.way(10,[1,2],'First Road'),self.way(11,[3,4],'Second Road'),
                            self.way(12,[2,5,3],highway='service'),self.way(13,[5,6],highway='service',service='parking_aisle')])
        self.assertEqual(road.junction_links(),{})
        # Ends must be named public roads: a link to an unnamed or service way is not a junction link.
        road=self.make_map([self.node(1,-76.0,45.0),self.node(2,-75.999,45.0),self.node(6,-75.9985,45.0),
                            self.way(10,[1,2],'First Road'),self.way(13,[2,6],highway='service')])
        self.assertEqual(road.junction_links(),{})
        # 44 m is a road, not a junction link.
        road=self.make_map([self.node(1,-76.0,45.0),self.node(2,-75.999,45.0),self.node(3,-75.999,45.0004),self.node(4,-75.999,45.001),
                            self.way(10,[1,2],'First Road'),self.way(11,[3,4],'Second Road'),self.way(12,[2,3],highway='service')])
        self.assertEqual(road.junction_links(),{})

    def whole_school_approach_case(self,extra=35,wrong_turn=False):
        school=self.node(9,-75.9996,44.9989);school['tags']={'amenity':'school','name':'Example School'}
        road=self.make_map([self.node(1,-76,45),self.node(2,-75.999,45),self.node(3,-75.999,44.999),
                            self.node(4,-76,44.999),self.node(5,-76,45.001),school,
                            self.way(10,[1,2],'First Road'),self.way(11,[2,3],'Approach Road'),
                            self.way(12,[5,1],'Cross Road'),self.way(20,[3,4],highway='service',oneway='yes')])
        first=meters(road.nodes[1],road.nodes[2]);approach=meters(road.nodes[2],road.nodes[3])
        run={'run':'TEST.SCHOOL.WHOLE','stops':[dict(seq=1,name='First AT Cross',intersection_qualifier=None),dict(seq=2,name='Example School ACC',students=[])],
             'steps':[dict(kind='stop',seq=1),dict(kind='move',road='First Road',dist_m=first+extra,dir='E',action='Continue'),
                      dict(kind='move',road='Approach Road',dist_m=approach-35,dir='S',action='Right'),
                      dict(kind='move',road='Example School ACC',dist_m=40,dir='W',action='Left' if wrong_turn else 'Right'),dict(kind='stop',seq=2)]}
        road.build(run)
        return road,run

    def test_whole_school_approach_retains_per_road_mismatches_for_review(self):
        road,run=self.whole_school_approach_case();stop=run['stops'][-1]['map']
        self.assertEqual(stop['status'],'distance_inferred_candidate')
        self.assertTrue(stop['distance_review_required']);self.assertTrue(stop['review_required'])
        self.assertTrue(stop['not_independent_validation'])
        self.assertEqual(len(stop['school_approach']['distance_warnings']),2)
        self.assertAlmostEqual(stop['school_approach']['deviation_m'],0,places=2)
        self.assertAlmostEqual(meters(road.nodes[3],stop['coordinates']),40,places=2)
        self.assertIn('coordinates',run['map']['segments'][0])

    def test_whole_school_approach_rejects_wrong_turn_even_if_total_matches(self):
        _,run=self.whole_school_approach_case(wrong_turn=True)
        self.assertNotIn('coordinates',run['stops'][-1]['map'])
        self.assertEqual([a['reason'] for a in run['stops'][-1]['map']['school_inference']['attempts']],['campus_route'])

    def test_whole_school_approach_rejects_inconsistent_total(self):
        _,run=self.whole_school_approach_case(extra=150)
        stop=run['stops'][-1]['map']
        self.assertNotIn('coordinates',stop)
        # The junction is not dropped silently: the review page can say why there is no school position.
        self.assertEqual(stop['school_inference']['reason'],'no_candidate')
        self.assertEqual([a['reason'] for a in stop['school_inference']['attempts']],['distance_far'])
        self.assertAlmostEqual(stop['school_inference']['attempts'][0]['matched_m']-stop['school_inference']['attempts'][0]['expected_m'],-115,places=1)

    def test_whole_school_approach_keeps_candidate_a_little_outside_tolerance_for_review(self):
        _,run=self.whole_school_approach_case(extra=65)
        stop=run['stops'][-1]['map']
        self.assertEqual(stop['status'],'distance_inferred_candidate')
        self.assertTrue(stop['school_approach']['outside_tolerance'])
        self.assertTrue(stop['distance_review_required']);self.assertTrue(stop['review_required'])
        self.assertEqual(stop['school_inference']['reason'],'outside_tolerance')
        self.assertAlmostEqual(stop['school_approach']['deviation_m'],-30,places=1)

    def test_school_inferred_at_the_last_of_a_same_place_group_places_the_whole_group(self):
        # PM: two schools at one place, then the bus leaves. Departure evidence locates the stop right
        # before the first move (stop 2); stop 1, at the same place, takes that position too (PRD 7.4.5).
        from unittest.mock import patch
        road=self.make_map([self.node(1,-76,45),self.node(2,-75.999,45),self.way(10,[1,2],'First Road')])
        run={'run':'TEST.SAME','stops':[dict(seq=1,name='Example High School ACC',students=[]),
                                         dict(seq=2,name='Example Intermediate School ACC',students=[]),
                                         dict(seq=3,name='First AT Nowhere',students=[])],
             'steps':[dict(kind='stop',seq=1),dict(kind='stop',seq=2),
                      dict(kind='move',road='First Road',dist_m=80,dir='E',action='Continue'),dict(kind='stop',seq=3)]}
        def depart(run,positions):
            run['stops'][1]['map']=dict(status='distance_inferred_candidate',node=1,coordinates=[-76,45])
        with patch.object(road,'infer_school_from_whole_departure',depart):road.build(run)
        first,second=run['stops'][0]['map'],run['stops'][1]['map']
        self.assertEqual((first['coordinates'],second['coordinates']),([-76,45],[-76,45]))
        self.assertNotIn('same_place_as',first);self.assertEqual(second['same_place_as'],1)
        self.assertEqual(run['map']['segments'][0]['status'],'same_place')
