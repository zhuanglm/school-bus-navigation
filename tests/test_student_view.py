import unittest

from backend.student_view import grade_group, parsed_summary


class GradeGroupTest(unittest.TestCase):
    def test_kg_counts_as_sk(self):
        self.assertEqual(grade_group('KG'), 'SK')
        self.assertEqual(grade_group(' kg '), 'SK')
        self.assertEqual(grade_group('JK'), 'JK')
        self.assertEqual(grade_group('3'), 'OTHER')

    def test_summary_puts_met_kg_under_sk(self):
        s = parsed_summary([{'grade': 'KG', 'flags': ['met_at_bus']},
                            {'grade': '2', 'flags': ['met_at_bus']},
                            {'grade': 'KG', 'flags': []}])
        self.assertEqual(s, dict(total=3, met_at_bus=dict(JK=0, SK=1, OTHER=1)))


if __name__ == '__main__':
    unittest.main()
