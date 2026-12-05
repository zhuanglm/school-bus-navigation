import unittest
from backend.location_quality import classify_distance

class ComparisonToleranceTests(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(classify_distance(0),'match')
        self.assertEqual(classify_distance(30),'match')
        self.assertEqual(classify_distance(30.1),'review')
        self.assertEqual(classify_distance(100),'review')
        self.assertEqual(classify_distance(100.1),'large')
    def test_invalid_comparison(self):
        for distance in [-1,float('nan'),float('inf')]:
            with self.assertRaises(ValueError):classify_distance(distance)
