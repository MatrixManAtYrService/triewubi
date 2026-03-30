package triewubi;

class Ids {
    static var IDS_ARITY:Map<String, Int>;

    static function __init__():Void {
        IDS_ARITY = new Map<String, Int>();
        IDS_ARITY.set("⿰", 2);
        IDS_ARITY.set("⿱", 2);
        IDS_ARITY.set("⿴", 2);
        IDS_ARITY.set("⿵", 2);
        IDS_ARITY.set("⿶", 2);
        IDS_ARITY.set("⿷", 2);
        IDS_ARITY.set("⿸", 2);
        IDS_ARITY.set("⿹", 2);
        IDS_ARITY.set("⿺", 2);
        IDS_ARITY.set("⿻", 2);
        IDS_ARITY.set("⿲", 3);
        IDS_ARITY.set("⿳", 3);
    }

    public static function splitChars(s:String):Array<String> {
        var result = new Array<String>();
        var i = 0;
        while (i < s.length) {
            var code = StringTools.fastCodeAt(s, i);
            if (code >= 0xD800 && code <= 0xDBFF && i + 1 < s.length) {
                // Surrogate pair
                result.push(s.substr(i, 2));
                i += 2;
            } else {
                result.push(s.charAt(i));
                i += 1;
            }
        }
        return result;
    }

    public static function parseIdsSubtree(chars:Array<String>, start:Int):{fst:String, snd:Int} {
        if (start >= chars.length) {
            return {fst: "", snd: start};
        }
        var ch = chars[start];
        if (IDS_ARITY.exists(ch)) {
            var arity = IDS_ARITY.get(ch);
            var pos = start + 1;
            var children = new Array<String>();
            var i = 0;
            while (i < arity) {
                var sub = parseIdsSubtree(chars, pos);
                children.push(sub.fst);
                pos = sub.snd;
                i++;
            }
            var joined = "";
            for (c in children) {
                joined += c;
            }
            return {fst: ch + joined, snd: pos};
        }
        return {fst: ch, snd: start + 1};
    }

    public static function parseTopComponents(decomposition:String):Array<String> {
        if (decomposition.length == 0) {
            return [];
        }
        var chars = splitChars(decomposition);
        if (!IDS_ARITY.exists(chars[0])) {
            return [decomposition];
        }
        var arity = IDS_ARITY.get(chars[0]);
        var pos = 1;
        var components = new Array<String>();
        var i = 0;
        while (i < arity) {
            var sub = parseIdsSubtree(chars, pos);
            components.push(sub.fst);
            pos = sub.snd;
            i++;
        }
        return components;
    }
}
