package triewubi;

class PhraseKeys {
    public static function keysPerChar(text:String, numKeys:Int):Array<Array<Int>> {
        var n = text.length;
        if (n == 1) {
            var all = new Array<Int>();
            var i = 0;
            while (i < numKeys) {
                all.push(i);
                i++;
            }
            return [all];
        } else if (n == 2) {
            var first = new Array<Int>();
            var i = 0;
            while (i < numKeys && i < 2) {
                first.push(i);
                i++;
            }
            var second = new Array<Int>();
            var j = 2;
            while (j < numKeys) {
                second.push(j);
                j++;
            }
            return [first, second];
        } else if (n == 3) {
            var c0 = if (numKeys > 0) [0] else [];
            var c1 = if (numKeys > 1) [1] else [];
            var c2 = new Array<Int>();
            var i = 2;
            while (i < numKeys) {
                c2.push(i);
                i++;
            }
            return [c0, c1, c2];
        } else {
            var result = new Array<Array<Int>>();
            var ci = 0;
            while (ci < n) {
                if (ci == 0) {
                    result.push(if (numKeys > 0) [0] else []);
                } else if (ci == 1) {
                    result.push(if (numKeys > 1) [1] else []);
                } else if (ci == 2) {
                    result.push(if (numKeys > 2) [2] else []);
                } else if (ci == n - 1) {
                    result.push(if (numKeys > 3) [3] else []);
                } else {
                    result.push([]);
                }
                ci++;
            }
            return result;
        }
    }
}
