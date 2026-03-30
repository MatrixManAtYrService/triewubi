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
        temp_array: list[int]
        if (num_keys > 0):
            temp_array = [0]
        else:
            temp_array = []
        c0 = temp_array
        temp_array1: list[int]
        if (num_keys > 1):
            temp_array1 = [1]
        else:
            temp_array1 = []
        c1 = temp_array1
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
                temp_array2: list[int]
                if (num_keys > 0):
                    temp_array2 = [0]
                else:
                    temp_array2 = []
                result.append(temp_array2)
            elif (ci == 1):
                temp_array3: list[int]
                if (num_keys > 1):
                    temp_array3 = [1]
                else:
                    temp_array3 = []
                result.append(temp_array3)
            elif (ci == 2):
                temp_array4: list[int]
                if (num_keys > 2):
                    temp_array4 = [2]
                else:
                    temp_array4 = []
                result.append(temp_array4)
            elif (ci == n - 1):
                temp_array5: list[int]
                if (num_keys > 3):
                    temp_array5 = [3]
                else:
                    temp_array5 = []
                result.append(temp_array5)
            else:
                result.append([])
            ci += 1
        return result
