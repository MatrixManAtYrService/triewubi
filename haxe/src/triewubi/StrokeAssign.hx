package triewubi;

class StrokeAssign {
    public static function splitStrokesToKeys(strokeIndices:Array<Int>, keys:Array<Int>):Map<Int, Array<Int>> {
        var result = new Map<Int, Array<Int>>();
        for (si in strokeIndices) {
            result.set(si, []);
        }
        var nStrokes = strokeIndices.length;
        var nKeys = keys.length;
        if (nStrokes == 0) {
            return result;
        }
        if (nKeys >= nStrokes) {
            var kiIdx = 0;
            while (kiIdx < nKeys) {
                var siIdx = Std.int(Math.min(Std.int(kiIdx * nStrokes / nKeys), nStrokes - 1));
                result.get(strokeIndices[siIdx]).push(keys[kiIdx]);
                kiIdx++;
            }
        } else {
            var j = 0;
            while (j < nStrokes) {
                var ki = Std.int(Math.min(Std.int(j * nKeys / nStrokes), nKeys - 1));
                result.get(strokeIndices[j]).push(keys[ki]);
                j++;
            }
        }
        return result;
    }

    static function isKeyFace(stem:String):Bool {
        if (stem.length != 4) return false;
        var ch = stem.charAt(0);
        var i = 1;
        while (i < 4) {
            if (stem.charAt(i) != ch) return false;
            i++;
        }
        return true;
    }

    public static function idCodeKeys(stem:String, nComponents:Int):Map<Int, Bool> {
        var result = new Map<Int, Bool>();
        if (stem.length == 0 || nComponents <= 0 || nComponents >= stem.length) {
            return result;
        }
        var i = nComponents;
        while (i < stem.length) {
            result.set(i, true);
            i++;
        }
        return result;
    }

    public static function leafRadicalCount(compStr:String, decompositions:Null<Map<String, String>>, maxDepth:Int):Int {
        if (maxDepth <= 0 || decompositions == null) {
            return 1;
        }
        if (compStr.length == 1) {
            var decomp = decompositions.exists(compStr) ? decompositions.get(compStr) : "";
            if (decomp.length > 0 && decomp != "？") {
                var sub = Ids.parseTopComponents(decomp);
                if (sub.length > 1) {
                    var total = 0;
                    for (s in sub) {
                        total += leafRadicalCount(s, decompositions, maxDepth - 1);
                    }
                    return total;
                }
            }
            return 1;
        }
        var sub = Ids.parseTopComponents(compStr);
        if (sub.length > 1) {
            var total = 0;
            for (s in sub) {
                total += leafRadicalCount(s, decompositions, maxDepth - 1);
            }
            return total;
        }
        return 1;
    }

    public static function perComponentLeafCounts(components:Array<String>, decompositions:Null<Map<String, String>>,
            stemLen:Int):Array<Int> {
        var counts = new Array<Int>();
        for (c in components) {
            counts.push(leafRadicalCount(c, decompositions, 3));
        }
        var total = 0;
        for (ct in counts) {
            total += ct;
        }
        if (total > stemLen) {
            counts = new Array<Int>();
            var i = 0;
            while (i < components.length) {
                counts.push(1);
                i++;
            }
        }
        return counts;
    }

    public static function assignStrokesToKeys(matches:Array<Null<Array<Int>>>, keyIndices:Array<Int>, numStrokes:Int,
            stem:String, decompositions:Null<Map<String, String>>, decomposition:String):Array<Null<Array<Int>>> {
        if (keyIndices.length == 0) {
            var result = new Array<Null<Array<Int>>>();
            var i = 0;
            while (i < numStrokes) {
                result.push(null);
                i++;
            }
            return result;
        }

        if (isKeyFace(stem)) {
            var result = new Array<Null<Array<Int>>>();
            var i = 0;
            while (i < numStrokes) {
                result.push([keyIndices[0]]);
                i++;
            }
            return result;
        }

        // Collect unique top-level component indices
        var topComponents = new Map<Int, Bool>();
        for (m in matches) {
            if (m != null && m.length > 0) {
                topComponents.set(m[0], true);
            }
        }

        var hasAny = false;
        for (_ in topComponents.keys()) {
            hasAny = true;
            break;
        }

        if (!hasAny) {
            // Atomic character
            var allStrokes = new Array<Int>();
            var i = 0;
            while (i < numStrokes) {
                allStrokes.push(i);
                i++;
            }
            var strokeKeyMap = splitStrokesToKeys(allStrokes, keyIndices);
            var result = new Array<Null<Array<Int>>>();
            var i = 0;
            while (i < numStrokes) {
                result.push(strokeKeyMap.exists(i) ? strokeKeyMap.get(i) : null);
                i++;
            }
            return result;
        }

        var sortedComponents = new Array<Int>();
        for (k in topComponents.keys()) {
            sortedComponents.push(k);
        }
        sortedComponents.sort(compareInts);
        var nComp = sortedComponents.length;

        // Per-component leaf radical counts
        var compNames = new Array<String>();
        if (decompositions != null && decomposition.length > 0) {
            compNames = Ids.parseTopComponents(decomposition);
        }
        var leafCounts:Array<Int>;
        if (compNames.length > 0 && compNames.length == nComp) {
            leafCounts = perComponentLeafCounts(compNames, decompositions, stem.length);
        } else {
            leafCounts = new Array<Int>();
            var i = 0;
            while (i < nComp) {
                leafCounts.push(1);
                i++;
            }
        }
        var totalLeaves = 0;
        for (lc in leafCounts) {
            totalLeaves += lc;
        }

        // ID code keys
        var idPositions = idCodeKeys(stem, totalLeaves);
        var radicalKeys = new Array<Int>();
        var pos = 0;
        while (pos < keyIndices.length) {
            if (!idPositions.exists(pos)) {
                radicalKeys.push(keyIndices[pos]);
            }
            pos++;
        }
        if (radicalKeys.length == 0) {
            radicalKeys = keyIndices.copy();
        }
        var numRadicalKeys = radicalKeys.length;

        // Distribute keys to components weighted by leaf count
        var compKeys = new Map<Int, Array<Int>>();
        var keyCursor = 0;
        var i = 0;
        while (i < nComp) {
            var compIdx = sortedComponents[i];
            if (i < nComp - 1) {
                var nk = Std.int(Math.max(1, Std.int(leafCounts[i] * numRadicalKeys / totalLeaves)));
                nk = Std.int(Math.min(nk, numRadicalKeys - keyCursor - (nComp - 1 - i)));
                nk = Std.int(Math.max(1, nk));
                compKeys.set(compIdx, radicalKeys.slice(keyCursor, keyCursor + nk));
                keyCursor += nk;
            } else {
                compKeys.set(compIdx, radicalKeys.slice(keyCursor));
            }
            i++;
        }

        // Group stroke indices by top-level component
        var compStrokes = new Map<Int, Array<Int>>();
        for (c in sortedComponents) {
            compStrokes.set(c, []);
        }
        var si = 0;
        while (si < numStrokes) {
            var match = if (si < matches.length) matches[si] else null;
            if (match != null && match.length > 0) {
                var compIdx = match[0];
                if (compStrokes.exists(compIdx)) {
                    compStrokes.get(compIdx).push(si);
                }
            }
            si++;
        }

        // Assign keys per component
        var strokeKeyMap = new Map<Int, Array<Int>>();
        var ci = 0;
        while (ci < sortedComponents.length) {
            var compIdx = sortedComponents[ci];
            var ks = compKeys.get(compIdx);
            var strokes = compStrokes.get(compIdx);

            if (ks.length <= 1 || strokes.length == 0) {
                var key = if (ks.length > 0) ks[0] else keyIndices[keyIndices.length - 1];
                var si2 = 0;
                while (si2 < strokes.length) {
                    strokeKeyMap.set(strokes[si2], [key]);
                    si2++;
                }
            } else {
                var subGroups = subdivideComponent(compIdx, strokes, matches, ks.length);
                var subKeys = new Array<String>();
                for (sk in subGroups.keys()) {
                    subKeys.push(sk);
                }
                subKeys.sort(compareTupleKeys);

                if (subKeys.length >= ks.length) {
                    var gi = 0;
                    while (gi < subKeys.length) {
                        var ki = Std.int(Math.min(gi, ks.length - 1));
                        var groupStrokes = subGroups.get(subKeys[gi]);
                        var gs = 0;
                        while (gs < groupStrokes.length) {
                            strokeKeyMap.set(groupStrokes[gs], [ks[ki]]);
                            gs++;
                        }
                        gi++;
                    }
                } else {
                    var splitResult = splitStrokesToKeys(strokes, ks);
                    var si3 = 0;
                    while (si3 < strokes.length) {
                        if (splitResult.exists(strokes[si3])) {
                            strokeKeyMap.set(strokes[si3], splitResult.get(strokes[si3]));
                        }
                        si3++;
                    }
                }
            }
            ci++;
        }

        var result = new Array<Null<Array<Int>>>();
        var i = 0;
        while (i < numStrokes) {
            result.push(strokeKeyMap.exists(i) ? strokeKeyMap.get(i) : null);
            i++;
        }
        return result;
    }

    public static function subdivideComponent(compIdx:Int, strokes:Array<Int>, matches:Array<Null<Array<Int>>>,
            nKeys:Int):Map<String, Array<Int>> {
        var best = new Map<String, Array<Int>>();
        var depth = 2;
        var maxDepth = 5;
        while (depth <= maxDepth) {
            var groups = new Map<String, Array<Int>>();
            for (si in strokes) {
                var m = if (si < matches.length) matches[si] else null;
                var key:String;
                if (m != null && m.length >= depth) {
                    key = serializeTuple(m, depth);
                } else if (m != null) {
                    key = serializeTuple(m, m.length);
                } else {
                    key = Std.string(compIdx);
                }
                if (!groups.exists(key)) {
                    groups.set(key, []);
                }
                groups.get(key).push(si);
            }
            best = groups;
            var count = 0;
            for (_ in groups.keys()) {
                count++;
            }
            if (count >= nKeys) {
                break;
            }
            depth++;
        }
        return best;
    }

    static function compareInts(a:Int, b:Int):Int {
        return a - b;
    }

    static function compareTupleKeys(a:String, b:String):Int {
        var partsA = a.split(",");
        var partsB = b.split(",");
        var minLen = Std.int(Math.min(partsA.length, partsB.length));
        var idx = 0;
        while (idx < minLen) {
            var va = Std.parseInt(partsA[idx]);
            var vb = Std.parseInt(partsB[idx]);
            if (va != vb) return va - vb;
            idx++;
        }
        return partsA.length - partsB.length;
    }

    static function serializeTuple(arr:Array<Int>, count:Int):String {
        var parts = new Array<String>();
        var i = 0;
        while (i < count) {
            parts.push(Std.string(arr[i]));
            i++;
        }
        return parts.join(",");
    }

    public static function inheritNeighbors(assignments:Array<Null<Array<Int>>>):Array<Null<Array<Int>>> {
        var result = assignments.copy();
        var i = 0;
        while (i < result.length) {
            if (result[i] == null) {
                var val:Null<Array<Int>> = null;
                var j = i + 1;
                while (j < result.length) {
                    if (result[j] != null) {
                        val = result[j];
                        break;
                    }
                    j++;
                }
                if (val == null) {
                    j = i - 1;
                    while (j >= 0) {
                        if (result[j] != null) {
                            val = result[j];
                            break;
                        }
                        j--;
                    }
                }
                result[i] = val;
            }
            i++;
        }
        return result;
    }

    public static function expandActiveByComponent(assignments:Array<Null<Array<Int>>>, matches:Array<Null<Array<Int>>>,
            activeStemPositions:Array<Int>, activeColorIndices:Array<Int>):Map<Int, Int> {
        // Build pos→color from the two parallel arrays
        var posToColor = new Map<Int, Int>();
        var idx = 0;
        while (idx < activeStemPositions.length) {
            posToColor.set(activeStemPositions[idx], activeColorIndices[idx]);
            idx++;
        }

        // Find which top-level component each stem position primarily maps to
        var posToComp = new Map<Int, Null<Int>>();
        var i = 0;
        while (i < assignments.length) {
            var a = assignments[i];
            if (a != null) {
                for (ki in a) {
                    if (!posToComp.exists(ki)) {
                        var m = if (i < matches.length) matches[i] else null;
                        if (m != null && m.length > 0) {
                            posToComp.set(ki, m[0]);
                        } else {
                            posToComp.set(ki, null);
                        }
                    }
                }
            }
            i++;
        }

        // For each active position, find its component and propagate
        var compToColor = new Map<Int, Int>();
        for (pos in posToColor.keys()) {
            if (posToComp.exists(pos)) {
                var comp = posToComp.get(pos);
                if (comp != null && !compToColor.exists(comp)) {
                    compToColor.set(comp, posToColor.get(pos));
                }
            }
        }

        // Expand: any stem position belonging to an active component gets that color
        var expanded = new Map<Int, Int>();
        for (pos in posToColor.keys()) {
            expanded.set(pos, posToColor.get(pos));
        }
        for (pos in posToComp.keys()) {
            if (!expanded.exists(pos)) {
                var comp = posToComp.get(pos);
                if (comp != null && compToColor.exists(comp)) {
                    expanded.set(pos, compToColor.get(comp));
                }
            }
        }

        return expanded;
    }
}
