"""PRD 7.4.5: adjacent stops with no driving step between them are one place, on synthetic data."""
import unittest
from unittest.mock import patch

from sqlalchemy import select

from backend.db.schema import version_points, version_segments
from backend.demo_pdf import demo_pdf
from backend.route_pipeline import same_place
from test_point_review import ReviewFixture, along


class SamePlaceRuleTest(unittest.TestCase):
    def test_only_stops_without_moves_between_follow(self):
        m, s = (lambda: dict(kind='move')), (lambda n: dict(kind='stop', seq=n))
        self.assertEqual(same_place([m(), s(1), s(2), s(3), m(), s(4), m(), s(5)]), {2: 1, 3: 1})
        self.assertEqual(same_place([m(), s(1), m(), s(2), m()]), {})


class SamePlaceReviewTest(ReviewFixture, unittest.TestCase):
    def pdf(self):
        return demo_pdf(same_place=True)

    def new_app(self, login='tester'):
        # The synthetic-only server accepts its one demo sample; here that sample is the same-place variant.
        with patch('backend.app.demo_pdf', self.pdf):
            return super().new_app(login)

    def auto(self, point):
        with self.engine.connect() as conn:
            return conn.execute(select(version_points).where(version_points.c.id == point)).one()

    def test_follower_follows_leader_and_needs_no_own_confirmation(self):
        first, school, second = self.points
        self.assertEqual(self.view()['run']['stops'][2]['same_place_as'], 2)
        self.assertEqual(self.place(first, 0, 'a').status_code, 200)
        self.assertEqual(self.place(school, 100, 'b').status_code, 200)
        self.drain()
        row = self.auto(second)
        self.assertEqual(row.auto_state, 'NORMAL')
        self.assertIsNone(row.selected_lon)  # nobody decided the follower
        self.assertEqual([row.auto_lon, row.auto_lat], along(100))
        stop = self.view()['run']['stops'][2]
        self.assertEqual(stop['map']['coordinates'], along(100))
        self.assertEqual(stop['review']['auto']['reason'], 'same_place')
        with self.engine.connect() as conn:
            segments = conn.execute(select(version_segments).where(version_segments.c.version_id == self.version)
                                    .order_by(version_segments.c.step_from)).all()
        self.assertEqual([(s.to_point_id, s.check_state) for s in segments], [(school, 'PASSED'), (second, 'PASSED')])
        self.assertEqual([c.kind for c in self.open_conflicts() if c.blocking], [])
        approval = self.client.get(f'/api/versions/{self.version}/approval').get_json()
        points = next(i for i in approval['items'] if i['code'] == 'points_resolved')
        self.assertTrue(points['ok'], approval)

    def test_moving_the_leader_makes_the_follower_stale_until_rechecked(self):
        first, school, second = self.points
        self.place(first, 0, 'a')
        self.place(school, 100, 'b')
        self.drain()
        self.place(school, 200, 'c', action='CONFIRM')
        approval = self.client.get(f'/api/versions/{self.version}/approval').get_json()
        points = next(i for i in approval['items'] if i['code'] == 'points_resolved')
        self.assertFalse(points['ok'])
        self.drain()
        self.assertEqual([self.auto(second).auto_lon, self.auto(second).auto_lat], along(200))
        self.assertEqual(self.view()['run']['stops'][2]['map']['coordinates'], along(200))

    def test_follower_of_an_open_leader_waits_for_it(self):
        first, school, second = self.points
        self.place(first, 0, 'a')
        self.drain()
        row = self.auto(second)
        self.assertEqual(row.auto_state, 'REVIEW')
        self.assertIn('same_place_leader_open', row.auto_detail_json)


if __name__ == '__main__':
    unittest.main()
