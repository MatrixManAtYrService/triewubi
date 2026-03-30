from __future__ import annotations


def keys_per_char(text: str, num_keys: int) -> list[list[int]]:
    n = len(text)
    if (n == 1):
        all = []
        i = 0
        while (i < num_keys):
            all.append(i)
            i += 1
        return [all]
    elif (n == 2):
        first = []
        i = 0
        while (i < num_keys and i < 2):
            first.append(i)
            i += 1
        second = []
        j = 2
        while (j < num_keys):
            second.append(j)
            j += 1
        return [first, second]
    elif (n == 3):
        c0 = [0] if (num_keys > 0) else []
        c1 = [1] if (num_keys > 1) else []
        c2 = []
        i = 2
        while (i < num_keys):
            c2.append(i)
            i += 1
        return [c0, c1, c2]
    else:
        result = []
        ci = 0
        while (ci < n):
            if (ci == 0):
                result.append([0] if (num_keys > 0) else [])
            elif (ci == 1):
                result.append([1] if (num_keys > 1) else [])
            elif (ci == 2):
                result.append([2] if (num_keys > 2) else [])
            elif (ci == n - 1):
                result.append([3] if (num_keys > 3) else [])
            else:
                result.append([])
            ci += 1
        return result
