"""Every map and route the app shows comes from route_pipeline.build_route (owner's request, 2026-12-10).

The behaviour (preview equals recheck) is tested in test_review_regressions.LocationLibraryTest; this file
fails as soon as another module places stops or routes legs on its own.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class OnePipelineTest(unittest.TestCase):
    def sources(self):
        for path in sorted((ROOT/'backend').rglob('*.py')):
            yield path.relative_to(ROOT).as_posix(), path.read_text(encoding='utf-8')

    def test_only_the_pipeline_runs_the_route_builder(self):
        callers = sorted(name for name, text in self.sources()
                         if re.search(r'\.build\(\s*run\b', text) and name != 'backend/map_builder.py')
        self.assertEqual(callers, ['backend/route_pipeline.py'])

    def test_no_module_pins_positions_into_the_builder_itself(self):
        # Replacing RoadMap.locate is how a position is fixed; only the pipeline may do it.
        offenders = sorted(name for name, text in self.sources()
                           if re.search(r'\broads\.locate\s*=', text) and name != 'backend/route_pipeline.py')
        self.assertEqual(offenders, [])

    def test_road_maps_are_only_opened_for_the_pipeline_or_read_only_context(self):
        openers = sorted(name for name, text in self.sources()
                         if re.search(r'\bRoadMap\(', text) and name != 'backend/map_builder.py')
        # manage: the recheck worker's road factory; app: the background road lines only (never routed).
        self.assertEqual(openers, ['backend/app.py', 'backend/manage.py', 'backend/route_pipeline.py'])

    def test_every_entry_point_goes_through_the_pipeline(self):
        text = {name: body for name, body in self.sources()}
        self.assertIn('build_route(roads, run, positions)', text['backend/recheck.py'])          # saved drafts
        self.assertIn("'--map'", text['backend/app.py'])                                          # upload preview
        self.assertIn('build_maps', text['backend/parser_worker.py'])
        self.assertIn('build_maps(result, positions)', text['backend/manage.py'])                # server import


if __name__ == '__main__':
    unittest.main()
