"""Comparison tolerances describe agreement, not independent positional accuracy."""
import math


def classify_distance(distance_m,match_m=30,high_m=100):
    if not (math.isfinite(distance_m) and distance_m>=0 and 0<=match_m<high_m):
        raise ValueError('invalid_location_comparison')
    return 'match' if distance_m<=match_m else 'review' if distance_m<=high_m else 'large'
