package triewubi;

class RadicalMatch {
    public static function matchRadicals(char:String, stem:String, decomposition:String, decompositions:Map<String, String>,
            keyRadicals:Map<String, Map<String, Bool>>, overrideRadicals:Map<Int, String>):Map<String, Map<String, Bool>> {
        if (stem.length == 0) {
            return new Map<String, Map<String, Bool>>();
        }

        var result = new Map<String, Map<String, Bool>>();

        // Apply manual overrides first
        for (pos in overrideRadicals.keys()) {
            var radical = overrideRadicals.get(pos);
            if (pos < stem.length) {
                var key = stem.charAt(pos);
                if (!result.exists(key)) {
                    result.set(key, new Map<String, Bool>());
                }
                result.get(key).set(radical, true);
            }
        }

        // Key-face: stem is xxxx (all same letter)
        if (stem.length >= 4) {
            var allSame = true;
            var first = stem.charAt(0);
            var i = 1;
            while (i < stem.length) {
                if (stem.charAt(i) != first) {
                    allSame = false;
                    break;
                }
                i++;
            }
            if (allSame) {
                var key = stem.charAt(0);
                var kr = keyRadicals.exists(key) ? keyRadicals.get(key) : new Map<String, Bool>();
                if (kr.exists(char)) {
                    var s = new Map<String, Bool>();
                    s.set(char, true);
                    result.set(key, s);
                }
                return result;
            }
        }

        if (decomposition.length == 0) {
            // No decomposition — try matching char against stem keys
            var i = 0;
            while (i < stem.length) {
                var key = stem.charAt(i);
                var kr = keyRadicals.exists(key) ? keyRadicals.get(key) : new Map<String, Bool>();
                if (kr.exists(char)) {
                    if (!result.exists(key)) {
                        result.set(key, new Map<String, Bool>());
                    }
                    result.get(key).set(char, true);
                }
                i++;
            }
            return result;
        }

        var components = Ids.parseTopComponents(decomposition);

        if (components.length == 0) {
            return result;
        }

        // Map components to stem positions
        var i = 0;
        while (i < components.length) {
            if (i >= stem.length) {
                break;
            }
            var comp = components[i];
            var key = stem.charAt(i);
            var kr = keyRadicals.exists(key) ? keyRadicals.get(key) : new Map<String, Bool>();

            // Direct match
            if (kr.exists(comp)) {
                if (!result.exists(key)) {
                    result.set(key, new Map<String, Bool>());
                }
                result.get(key).set(comp, true);
                i++;
                continue;
            }

            // Recursive match
            var subComponents:Array<String>;
            if (comp.length > 1) {
                subComponents = Ids.parseTopComponents(comp);
            } else {
                subComponents = [];
            }
            if (subComponents.length == 0) {
                var compDecomp = decompositions.exists(comp) ? decompositions.get(comp) : "";
                if (compDecomp.length > 0) {
                    subComponents = Ids.parseTopComponents(compDecomp);
                }
            }
            for (sub in subComponents) {
                if (kr.exists(sub)) {
                    if (!result.exists(key)) {
                        result.set(key, new Map<String, Bool>());
                    }
                    result.get(key).set(sub, true);
                    break;
                }
            }
            i++;
        }

        return result;
    }
}
