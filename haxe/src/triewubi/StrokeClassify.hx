package triewubi;

class StrokeClassify {
    public static function classifyStroke(median:Array<Array<Int>>):Int {
        if (median.length < 2) {
            return 0;
        }

        // Check for sharp turns at individual points (threshold 75°)
        if (median.length >= 3) {
            var i = 1;
            while (i < median.length - 1) {
                var v1x:Float = median[i][0] - median[i - 1][0];
                var v1y:Float = median[i][1] - median[i - 1][1];
                var v2x:Float = median[i + 1][0] - median[i][0];
                var v2y:Float = median[i + 1][1] - median[i][1];
                var mag1 = Math.sqrt(v1x * v1x + v1y * v1y);
                var mag2 = Math.sqrt(v2x * v2x + v2y * v2y);
                if (mag1 > 20 && mag2 > 20) {
                    var cosA = (v1x * v2x + v1y * v2y) / (mag1 * mag2);
                    cosA = Math.max(-1.0, Math.min(1.0, cosA));
                    if (Math.acos(cosA) > Math.PI * 5 / 12) {
                        return 5;
                    }
                }
                i++;
            }
        }

        // Check for gradual turns: first-half vs second-half (threshold 60°)
        if (median.length >= 4) {
            var mid = Std.int(median.length / 2);
            var dx1:Float = median[mid][0] - median[0][0];
            var dy1:Float = median[mid][1] - median[0][1];
            var dx2:Float = median[median.length - 1][0] - median[mid][0];
            var dy2:Float = median[median.length - 1][1] - median[mid][1];
            var mag1 = Math.sqrt(dx1 * dx1 + dy1 * dy1);
            var mag2 = Math.sqrt(dx2 * dx2 + dy2 * dy2);
            if (mag1 > 20 && mag2 > 20) {
                var cosA = (dx1 * dx2 + dy1 * dy2) / (mag1 * mag2);
                cosA = Math.max(-1.0, Math.min(1.0, cosA));
                if (Math.acos(cosA) > Math.PI / 3) {
                    return 5;
                }
            }
        }

        // Overall direction
        var dx:Float = median[median.length - 1][0] - median[0][0];
        var dy:Float = median[median.length - 1][1] - median[0][1];
        var absDx = Math.abs(dx);
        var absDy = Math.abs(dy);
        var length = Math.sqrt(dx * dx + dy * dy);

        if (length < 150) {
            return 4;
        }

        if (dx < 0 && dy < 0 && absDx > absDy * 0.15) {
            return 3;
        }

        if (absDx > absDy * 1.5) {
            return 1;
        }
        if (absDy > absDx * 1.5) {
            return 2;
        }
        if (dx < 0) {
            return 3;
        }
        return 4;
    }
}
