from __future__ import annotations

import math


def classify_stroke(median: list[list[int]]) -> int:
    if (len(median) < 2):
        return 0
    if (len(median) >= 3):
        i = 1
        while (i < len(median) - 1):
            v1x = median[i][0] - median[i - 1][0]
            v1y = median[i][1] - median[i - 1][1]
            v2x = median[i + 1][0] - median[i][0]
            v2y = median[i + 1][1] - median[i][1]
            mag1 = math.sqrt(v1x * v1x + v1y * v1y)
            mag2 = math.sqrt(v2x * v2x + v2y * v2y)
            if (mag1 > 20 and mag2 > 20):
                cos_a = (v1x * v2x + v1y * v2y) / (mag1 * mag2)
                cos_a = max(-1.0, min(1.0, cos_a))
                if (math.acos(cos_a) > math.pi * 5 / 12):
                    return 5
            i += 1
    if (len(median) >= 4):
        mid = int(len(median) / 2)
        dx1 = median[mid][0] - median[0][0]
        dy1 = median[mid][1] - median[0][1]
        dx2 = median[len(median) - 1][0] - median[mid][0]
        dy2 = median[len(median) - 1][1] - median[mid][1]
        mag1 = math.sqrt(dx1 * dx1 + dy1 * dy1)
        mag2 = math.sqrt(dx2 * dx2 + dy2 * dy2)
        if (mag1 > 20 and mag2 > 20):
            cos_a = (dx1 * dx2 + dy1 * dy2) / (mag1 * mag2)
            cos_a = max(-1.0, min(1.0, cos_a))
            if (math.acos(cos_a) > math.pi / 3):
                return 5
    dx = median[len(median) - 1][0] - median[0][0]
    dy = median[len(median) - 1][1] - median[0][1]
    abs_dx = abs(dx)
    abs_dy = abs(dy)
    length = math.sqrt(dx * dx + dy * dy)
    if (length < 150):
        return 4
    if (dx < 0 and dy < 0 and abs_dx > abs_dy * 0.15):
        return 3
    if (abs_dx > abs_dy * 1.5):
        return 1
    if (abs_dy > abs_dx * 1.5):
        return 2
    if (dx < 0):
        return 3
    return 4
