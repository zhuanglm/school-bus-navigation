"""Synthetic loops: road order alone must not choose the wrong branch."""
import json
from pathlib import Path
import tempfile
import unittest

from backend.map_builder import RoadMap


class RouteDirectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        points = {1: (0, 2), 2: (0, 1), 3: (-1, 1), 4: (-1, 0),
                  5: (0, 0), 6: (.2, 1), 7: (.2, 0)}
        elements = [dict(type='node', id=n, lon=-76+x*.001, lat=45+y*.001)
                    for n, (x, y) in points.items()]
        for identifier, nodes, name in [(10, [1, 2], 'Approach Road'),
                                         (11, [2, 3, 4, 5, 7, 6, 2], 'Loop Road')]:
            elements.append(dict(type='way', id=identifier, nodes=nodes,
                                 tags=dict(highway='residential', name=name)))
        Path(self.temp.name, 'osm-roads.json').write_text(json.dumps({'elements': elements}))
        self.road = RoadMap(self.temp.name)

    def test_right_turn_takes_longer_left_side_of_loop(self):
        g = self.road
        moves = [dict(road='Approach Road', dir='S', action='Continue'),
                 dict(road='Loop Road', dir='W', action='Right')]
        old, _ = g.path(1, 5, ['APPROACH ROAD', 'LOOP ROAD'])
        line, _ = g.path(1, 5, ['APPROACH ROAD', 'LOOP ROAD'], moves=moves)
        self.assertIn(g.nodes[6], old)  # unconstrained shortest path is wrong
        self.assertIn(g.nodes[3], line)
        self.assertIn(g.nodes[4], line)
        self.assertNotIn(g.nodes[6], line)

    def test_turn_action_rejects_wrong_branch_even_without_dir(self):
        g = self.road
        line, _ = g.path(1, 5, ['APPROACH ROAD', 'LOOP ROAD'],
                         moves=[dict(road='Approach Road'), dict(road='Loop Road', action='Right')])
        self.assertIn(g.nodes[3], line)

    def test_stop_does_not_reset_incoming_direction(self):
        g = self.road
        line, _ = g.path(5, 2, ['LOOP ROAD'], moves=[dict(road='Loop Road', action='Continue')],
                         incoming=g.nodes[4])
        self.assertEqual(line[1], g.nodes[7])
        self.assertNotIn(g.nodes[4], line)

    def test_dead_end_does_not_implicitly_allow_uturn(self):
        g = self.road
        with self.assertRaises(ValueError):
            g.path(1, 2, ['APPROACH ROAD'], moves=[dict(road='Approach Road')],
                   incoming=g.nodes[2])

    def test_dir_is_entry_heading_not_curve_end_to_end_chord(self):
        g = self.road
        line, _ = g.path(2, 5, ['LOOP ROAD'], moves=[dict(road='Loop Road', dir='W')])
        self.assertIn(g.nodes[3], line)
        self.assertEqual(line[-1], g.nodes[5])
