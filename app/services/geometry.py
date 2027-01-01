"""Convert a road polyline and city centers to miles. All points are [lng, lat]."""

import math

import numpy as np

EARTH_MILES = 3958.76
CORRIDOR = 10
BLOCK_SEGMENTS = 256


def haversine(a, b):
    """Great-circle distance in miles for a pair of points or whole NumPy arrays."""
    a, b = np.radians(a), np.radians(b)
    half_delta = (b - a) / 2
    h = (
        np.sin(half_delta[..., 1]) ** 2
        + np.cos(a[..., 1]) * np.cos(b[..., 1]) * np.sin(half_delta[..., 0]) ** 2
    )
    # Roundoff can put h a fraction outside the valid range.
    return 2 * EARTH_MILES * np.arcsin(np.sqrt(np.clip(h, 0, 1)))


def padding(points):
    """Longitude degrees get narrower farther from the equator. Pad for the worst case."""
    lat_pad = math.degrees(CORRIDOR / EARTH_MILES)
    latitude = min(89.9, np.max(np.abs(points[:, 1])) + lat_pad)
    lng_pad = lat_pad / math.cos(math.radians(latitude))
    return np.array([lng_pad, lat_pad])


def cumulative_miles(points, miles):
    """Keep the relative segment lengths but match the road distance OSRM reported."""
    lengths = haversine(points[:-1], points[1:])
    markers = np.r_[0, np.cumsum(lengths)]
    markers *= float(miles) / markers[-1]
    return markers


def project(points, cities, miles):
    """Find the closest road position for each city, keeping memory bounded."""
    road_miles = cumulative_miles(points, miles)
    best_distance = np.full(len(cities), np.inf)
    best_marker = np.zeros(len(cities))
    pad = padding(points)

    # 256 segments need 257 points. Adjacent blocks share the boundary point.
    for start in range(0, len(points) - 1, BLOCK_SEGMENTS):
        end = start + BLOCK_SEGMENTS + 1
        block = points[start:end]
        lower = block.min(axis=0) - pad
        upper = block.max(axis=0) + pad
        inside = ((cities >= lower) & (cities <= upper)).all(axis=1)
        city_ids = np.flatnonzero(inside)
        if not len(city_ids):
            continue

        distances, markers = project_block(
            block, cities[city_ids], road_miles[start:end]
        )
        improved = distances < best_distance[city_ids]
        winners = city_ids[improved]
        best_distance[winners] = distances[improved]
        best_marker[winners] = markers[improved]
    return best_distance, best_marker


def project_block(block, cities, road_miles):
    """Project C cities onto S segments, then choose one segment per city."""
    starts = block[:-1]
    directions = np.diff(block, axis=0)
    # A city gets its own row, each segment its own column. NumPy broadcasts
    # (C, 1, 2) minus (S, 2) into a (C, S, 2) array of displacement vectors.
    offsets = cities[:, None, :] - starts

    # t = dot(offset, direction) / dot(direction, direction).
    # Each longitude component is scaled by cos(latitude), hence the square.
    lng_weight = np.cos(np.radians(starts[:, 1])) ** 2
    dx, dy = directions[:, 0], directions[:, 1]
    dot = offsets[..., 0] * dx * lng_weight + offsets[..., 1] * dy
    length_squared = dx**2 * lng_weight + dy**2

    # Repeated route points give a zero vector. Use t=0 there. Clamp the
    # projection to the finite segment so it cannot fall past either end.
    fraction = np.clip(dot / np.where(length_squared == 0, 1, length_squared), 0, 1)
    nearest = starts + fraction[..., None] * directions
    distances = haversine(cities[:, None, :], nearest)

    row = np.arange(len(cities))
    segment = distances.argmin(axis=1)
    start_mile = road_miles[segment]
    leg_miles = road_miles[segment + 1] - start_mile
    markers = start_mile + fraction[row, segment] * leg_miles
    return distances[row, segment], markers
