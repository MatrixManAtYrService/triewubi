package macro;

#if macro
import haxe.macro.Context;
import haxe.macro.Type;
import haxe.macro.Expr;

using StringTools;

class PythonEmitter {
    public static function register():Void {
        Context.onGenerate(function(types:Array<Type>) {
            for (type in types) {
                switch (type) {
                    case TInst(classRef, _):
                        var cls = classRef.get();
                        var pack = cls.pack.join(".");
                        if (pack != "triewubi") continue;
                        if (cls.name == "Main") continue;
                        emitClass(cls);
                    default:
                }
            }
        });
    }

    static function emitClass(cls:ClassType):Void {
        var moduleName = toSnakeCase(cls.name);
        var lines = new Array<String>();
        var imports = new Map<String, Bool>();
        var needsMath = false;
        var needsFunctools = false;
        var crossImports = new Map<String, Map<String, Bool>>();

        // Collect all methods first to check for math/imports
        var methods = new Array<{name:String, field:ClassField}>();
        for (field in cls.statics.get()) {
            switch (field.kind) {
                case FMethod(_):
                    // Skip __init__ and helper methods that start with underscore in output
                    if (field.name == "__init__") continue;
                    methods.push({name: field.name, field: field});
                default:
            }
        }

        // Emit each method
        var funcBodies = new Array<String>();
        for (m in methods) {
            var field = m.field;
            var expr = field.expr();
            if (expr == null) continue;

            var pyName = toSnakeCase(m.name);
            var isPublic = field.isPublic;

            // Get signature from field type
            var sig = emitSignature(pyName, field.type, isPublic);

            // Unwrap TFunction to get the actual body
            var bodyExpr = expr;
            switch (expr.expr) {
                case TFunction(tfunc):
                    bodyExpr = tfunc.expr;
                default:
            }

            // Walk body and collect output
            var ctx = new EmitContext();
            ctx.indent = 1;
            ctx.currentClass = cls.name;
            var body = emitExpr(bodyExpr, ctx);
            if (ctx.flags.exists("needsMath")) needsMath = true;
            if (ctx.flags.exists("needsFunctools")) needsFunctools = true;
            for (k in ctx.crossImports.keys()) {
                if (!crossImports.exists(k)) {
                    crossImports.set(k, new Map<String, Bool>());
                }
                for (f in ctx.crossImports.get(k).keys()) {
                    crossImports.get(k).set(f, true);
                }
            }

            funcBodies.push(sig + "\n" + body);
        }

        // Build header
        lines.push("from __future__ import annotations\n");
        if (needsFunctools) {
            lines.push("import functools");
        }
        if (needsMath) {
            lines.push("import math");
        }
        for (mod in crossImports.keys()) {
            var funcs = new Array<String>();
            for (f in crossImports.get(mod).keys()) {
                funcs.push(f);
            }
            funcs.sort(function(a:String, b:String):Int {
                return a < b ? -1 : (a > b ? 1 : 0);
            });
            lines.push("from triewubi.generated." + mod + " import " + funcs.join(", ") + "\n");
        }
        if (needsMath || needsFunctools || hasKeys(crossImports)) {
            lines.push("");
        }

        // Add IDS_ARITY initialization for Ids module
        if (cls.name == "Ids") {
            lines.push("_IDS_ARITY: dict[str, int] = {");
            lines.push('    "⿰": 2, "⿱": 2, "⿴": 2, "⿵": 2, "⿶": 2, "⿷": 2,');
            lines.push('    "⿸": 2, "⿹": 2, "⿺": 2, "⿻": 2, "⿲": 3, "⿳": 3,');
            lines.push("}\n\n");
        }

        // Add function bodies
        for (i in 0...funcBodies.length) {
            lines.push(funcBodies[i]);
            if (i < funcBodies.length - 1) {
                lines.push("\n");
            }
        }

        var content = lines.join("\n") + "\n";
        var outPath = "triewubi/generated/" + moduleName + ".py";
        sys.io.File.saveContent(outPath, content);
    }

    static function hasKeys(m:Map<String, Map<String, Bool>>):Bool {
        for (_ in m.keys()) return true;
        return false;
    }

    static function emitSignature(name:String, type:Type, isPublic:Bool):String {
        switch (type) {
            case TFun(args, ret):
                var parts = new Array<String>();
                for (a in args) {
                    var argName = sanitizeName(toSnakeCase(a.name));
                    var typeStr = emitType(a.t);
                    if (a.opt) {
                        var defVal = defaultForType(a.t);
                        parts.push(argName + ": " + typeStr + " = " + defVal);
                    } else {
                        parts.push(argName + ": " + typeStr);
                    }
                }
                var retStr = emitType(ret);
                var prefix = if (isPublic) "" else "_";
                return "\ndef " + prefix + name + "(" + parts.join(", ") + ") -> " + retStr + ":";
            default:
                return "\ndef " + name + "():";
        }
    }

    static function emitType(type:Type):String {
        switch (type) {
            case TAbstract(absRef, params):
                var abs = absRef.get();
                var name = abs.name;
                if (name == "Int") return "int";
                if (name == "Float") return "float";
                if (name == "Bool") return "bool";
                if (name == "Void") return "None";
                if (name == "Dynamic") return "Any";
                if (name == "Null") {
                    if (params.length > 0) {
                        return emitType(params[0]) + " | None";
                    }
                    return "None";
                }
                if (name == "Map" || abs.module == "haxe.ds.Map" || name == "IMap") {
                    if (params.length >= 2) {
                        return emitMapType(params[0], params[1]);
                    }
                    // Try following underlying type to get concrete params
                    if (abs.type != null) {
                        var underlying = emitType(abs.type);
                        if (underlying.indexOf("[") >= 0) return underlying;
                    }
                    return "dict";
                }
                // Follow abstract's underlying type for unknown abstracts
                if (abs.type != null) {
                    return emitType(abs.type);
                }
                // Unresolved type parameter (K, V, T, etc.) — emit as Any
                return "Any";
            case TInst(classRef, params):
                var cls = classRef.get();
                var name = cls.name;
                // Detect type parameters (e.g. Map.K, Map.V)
                if (name.length == 1 && name.charCodeAt(0) >= 65 && name.charCodeAt(0) <= 90) {
                    return "Any";
                }
                if (name == "String") return "str";
                if (name == "Array") {
                    if (params.length > 0) {
                        return "list[" + emitType(params[0]) + "]";
                    }
                    return "list";
                }
                if (name == "StringMap") {
                    if (params.length > 0) {
                        return "dict[str, " + emitType(params[0]) + "]";
                    }
                    return "dict[str, Any]";
                }
                if (name == "IntMap") {
                    if (params.length > 0) {
                        return "dict[int, " + emitType(params[0]) + "]";
                    }
                    return "dict[int, Any]";
                }
                return name;
            case TType(defRef, params):
                // Follow type aliases
                var def = defRef.get();
                if (def.name == "Null") {
                    if (params.length > 0) {
                        return emitType(params[0]) + " | None";
                    }
                    return "None";
                }
                return emitType(def.type);
            case TAnonymous(anonRef):
                // Anonymous struct — emit as tuple hint
                return "tuple";
            case TFun(args, ret):
                return "Any";  // callable type
            case TEnum(_, _):
                return "Any";
            case TDynamic(_):
                return "Any";
            case TLazy(f):
                return emitType(f());
            default:
                return "Any";
        }
    }

    static function emitMapType(keyType:Type, valueType:Type):String {
        var k = emitType(keyType);
        var v = emitType(valueType);
        // If type params are unresolved (K, V → "Any"), emit plain dict
        if (isUnresolvedType(k) || isUnresolvedType(v)) {
            return "dict";
        }
        return "dict[" + k + ", " + v + "]";
    }

    static function isUnresolvedType(s:String):Bool {
        if (s == "Any") return true;
        // Single uppercase letter = type parameter (K, V, T, etc.)
        if (s.length == 1) {
            var ch = s.charCodeAt(0);
            return ch >= 65 && ch <= 90;
        }
        return false;
    }

    static function defaultForType(type:Type):String {
        switch (type) {
            case TAbstract(absRef, params):
                var name = absRef.get().name;
                if (name == "Int") return "0";
                if (name == "Float") return "0.0";
                if (name == "Bool") return "False";
                if (name == "Null") return "None";
                return "None";
            case TInst(classRef, _):
                var name = classRef.get().name;
                if (name == "String") return '""';
                return "None";
            default:
                return "None";
        }
    }

    static function emitExpr(expr:TypedExpr, ctx:EmitContext):String {
        if (expr == null) return ind(ctx) + "pass";
        return emitExprDef(expr.expr, expr.t, ctx);
    }

    static function emitExprDef(def:TypedExprDef, type:Type, ctx:EmitContext):String {
        switch (def) {
            case TBlock(exprs):
                if (exprs.length == 0) return ind(ctx) + "pass";
                var lines = new Array<String>();
                var i = 0;
                while (i < exprs.length) {
                    // Detect iterator pattern: var iter = map.keys(); while(iter.hasNext()) { iter = iter.next(); ...body }
                    if (i + 1 < exprs.length) {
                        var forLoop = detectMapIterator(exprs[i], exprs[i + 1], ctx);
                        if (forLoop != null) {
                            lines.push(forLoop);
                            i += 2;
                            continue;
                        }
                    }
                    lines.push(emitExpr(exprs[i], ctx));
                    i++;
                }
                return lines.join("\n");

            case TArray(e1, e2):
                var arr = emitExpr(e1, inlineCtx(ctx));
                var idx = emitExpr(e2, inlineCtx(ctx));
                return arr + "[" + idx + "]";

            case TConst(constant):
                return emitConstant(constant, ctx);

            case TLocal(v):
                return sanitizeName(toSnakeCase(v.name));

            case TVar(v, maybeExpr):
                var name = sanitizeName(toSnakeCase(v.name));
                if (maybeExpr != null) {
                    var val = emitExpr(maybeExpr, inlineCtx(ctx));
                    return ind(ctx) + name + " = " + val;
                }
                // Uninitialized var — emit with type annotation
                var typeStr = emitTypeForVar(v.t);
                return ind(ctx) + name + ": " + typeStr;

            case TBinop(op, e1, e2):
                var left = emitExpr(e1, inlineCtx(ctx));
                var right = emitExpr(e2, inlineCtx(ctx));
                var opStr = emitBinop(op);
                switch (op) {
                    case OpAssign | OpAssignOp(_):
                        return ind(ctx) + left + " " + opStr + " " + right;
                    default:
                        return left + " " + opStr + " " + right;
                }

            case TUnop(op, postFix, e):
                var val = emitExpr(e, inlineCtx(ctx));
                switch (op) {
                    case OpNeg: return "-" + val;
                    case OpNot: return "not " + val;
                    case OpNegBits: return "~" + val;
                    case OpIncrement:
                        return ind(ctx) + val + " += 1";
                    case OpDecrement:
                        return ind(ctx) + val + " -= 1";
                    case OpSpread:
                        return "*" + val;
                }

            case TCall(callExpr, args):
                return emitCall(callExpr, args, ctx);

            case TField(obj, access):
                return emitFieldAccess(obj, access, ctx);

            case TIf(econd, eif, eelse):
                // If used as expression (inline context), emit as Python ternary
                if (!ctx.emitIndent && eelse != null) {
                    var cond = emitExpr(econd, inlineCtx(ctx));
                    var trueVal = emitExpr(eif, inlineCtx(ctx));
                    var falseVal = emitExpr(eelse, inlineCtx(ctx));
                    return trueVal + " if " + cond + " else " + falseVal;
                }
                var cond = emitExpr(econd, inlineCtx(ctx));
                var body = emitExpr(eif, indented(ctx));
                var result = ind(ctx) + "if " + cond + ":\n" + body;
                if (eelse != null) {
                    // Check if the else is another if (elif chain)
                    switch (eelse.expr) {
                        case TIf(_, _, _):
                            var elseStr = emitExpr(eelse, ctx);
                            // Replace leading "if" with "elif"
                            var trimmed = elseStr.ltrim();
                            if (trimmed.startsWith("if ")) {
                                result += "\n" + ind(ctx) + "el" + trimmed;
                            } else {
                                result += "\n" + ind(ctx) + "else:\n" + emitExpr(eelse, indented(ctx));
                            }
                        default:
                            result += "\n" + ind(ctx) + "else:\n" + emitExpr(eelse, indented(ctx));
                    }
                }
                return result;

            case TWhile(econd, ebody, normalWhile):
                var cond = emitExpr(econd, inlineCtx(ctx));
                var body = emitExpr(ebody, indented(ctx));
                if (normalWhile) {
                    return ind(ctx) + "while " + cond + ":\n" + body;
                } else {
                    // do-while → while True + break
                    return ind(ctx) + "while True:\n" + body + "\n" + ind(indented(ctx)) + "if not (" + cond + "):\n" +
                        ind(indented(indented(ctx))) + "break";
                }

            case TFor(v, eiter, ebody):
                var varName = sanitizeName(toSnakeCase(v.name));
                var iterStr = emitForIterator(eiter, ctx);
                var body = emitExpr(ebody, indented(ctx));
                return ind(ctx) + "for " + varName + " in " + iterStr + ":\n" + body;

            case TReturn(maybeExpr):
                if (maybeExpr != null) {
                    var val = emitExpr(maybeExpr, inlineCtx(ctx));
                    return ind(ctx) + "return " + val;
                }
                return ind(ctx) + "return";

            case TArrayDecl(values):
                if (values.length == 0) return "[]";
                var parts = new Array<String>();
                for (v in values) {
                    parts.push(emitExpr(v, inlineCtx(ctx)));
                }
                return "[" + parts.join(", ") + "]";

            case TNew(classRef, typeParams, args):
                var cls = classRef.get();
                return emitNew(cls, typeParams, args, ctx);

            case TSwitch(subject, cases, defaultExpr):
                return emitSwitch(subject, cases, defaultExpr, ctx);

            case TBreak:
                return ind(ctx) + "break";

            case TContinue:
                return ind(ctx) + "continue";

            case TCast(e, _):
                return emitExpr(e, ctx);

            case TMeta(_, e):
                return emitExpr(e, ctx);

            case TParenthesis(e):
                var inner = emitExpr(e, inlineCtx(ctx));
                return "(" + inner + ")";

            case TObjectDecl(fields):
                return emitObjectDecl(fields, ctx);

            case TEnumParameter(_, _, _):
                return "pass  # TODO: TEnumParameter";

            case TEnumIndex(_):
                return "pass  # TODO: TEnumIndex";

            case TFunction(tfunc):
                // Lambda — emit as Python lambda if body is a single return
                var params = new Array<String>();
                for (p in tfunc.args) {
                    params.push(sanitizeName(toSnakeCase(p.v.name)));
                }
                // Try to extract a simple return expression
                var lambdaBody = tryUnwrapReturn(tfunc.expr);
                if (lambdaBody != null) {
                    var bodyStr = emitExpr(lambdaBody, inlineCtx(ctx));
                    return "lambda " + params.join(", ") + ": " + bodyStr;
                }
                // Complex lambda — not supported as Python lambda
                return "pass  # TODO: complex lambda";

            case TThrow(e):
                var val = emitExpr(e, inlineCtx(ctx));
                return ind(ctx) + "raise " + val;

            case TTry(e, catches):
                return "pass  # TODO: TTry";

            case TTypeExpr(_):
                return "pass  # TODO: TTypeExpr";

            case TIdent(s):
                return sanitizeName(toSnakeCase(s));
        }
        return ind(ctx) + "pass  # TODO: unhandled";
    }

    static function tryUnwrapReturn(expr:TypedExpr):Null<TypedExpr> {
        if (expr == null) return null;
        switch (expr.expr) {
            case TReturn(e): return e;
            case TBlock(exprs):
                if (exprs.length == 1) return tryUnwrapReturn(exprs[0]);
                return null;
            case TMeta(_, e): return tryUnwrapReturn(e);
            default: return null;
        }
    }

    static function detectMapIterator(e1:TypedExpr, e2:TypedExpr, ctx:EmitContext):Null<String> {
        // Strategy: emit e1, check if it looks like "varname = something.keys()"
        // Then check if e2 is a while loop with hasNext/next pattern
        // If so, rewrite as "for varname in something:"

        // Step 1: Check e1 is TVar assigned to something.keys()
        var iterVarName:Null<String> = null;
        var iterVarId:Null<Int> = null;
        var keysCallStr:Null<String> = null;

        switch (e1.expr) {
            case TVar(v, initExpr):
                if (initExpr == null) return null;
                iterVarId = v.id;
                iterVarName = sanitizeName(toSnakeCase(v.name));
                // Emit the init expression to check if it ends with .keys()
                keysCallStr = emitExpr(initExpr, inlineCtx(ctx));
                if (!keysCallStr.endsWith(".keys()")) return null;
            default: return null;
        }

        // Check e2: TWhile(hasNext condition, body, true)
        switch (e2.expr) {
            case TWhile(econd, ebody, normalWhile):
                if (!normalWhile) return null;
                // Check condition calls hasNext on the iterator var (by id or by emitted string)
                var condMatch = isHasNextCall(econd, iterVarId);
                if (!condMatch) {
                    // Fallback: check emitted condition string
                    var condStr = emitExpr(econd, inlineCtx(ctx));
                    condMatch = condStr.indexOf("has_next") >= 0 || condStr.indexOf("hasNext") >= 0;
                }
                if (!condMatch) return null;
                // Check body: first statement assigns the loop var from next()
                var bodyExprs:Array<TypedExpr> = null;
                switch (ebody.expr) {
                    case TBlock(exprs): bodyExprs = exprs;
                    default: return null;
                }
                if (bodyExprs.length == 0) return null;

                // First expr should be: v = next(v) or v = v.next()
                var loopVarName:Null<String> = null;
                switch (bodyExprs[0].expr) {
                    case TBinop(op, left, right):
                        switch (op) {
                            case OpAssign:
                                if (isNextCall(right, iterVarId)) {
                                    loopVarName = extractLocalName(left);
                                }
                            default:
                        }
                    case TVar(v, nextExpr):
                        if (nextExpr != null && isNextCall(nextExpr, iterVarId)) {
                            loopVarName = sanitizeName(toSnakeCase(v.name));
                        }
                    default:
                }
                // Fallback: emit first body expr and check if it looks like "name = next(name)"
                if (loopVarName == null) {
                    var firstStr = emitExpr(bodyExprs[0], inlineCtx(ctx));
                    // Pattern: "varname = next(varname)" where varname == iterVarName
                    if (firstStr == iterVarName + " = next(" + iterVarName + ")") {
                        loopVarName = iterVarName;
                    }
                }
                if (loopVarName == null) return null;

                // Emit as for loop — derive map name from keysCallStr by removing .keys()
                var mapStr = keysCallStr.substr(0, keysCallStr.length - ".keys()".length);
                var bodyCtx = indented(ctx);
                var bodyLines = new Array<String>();
                var bi = 1;
                while (bi < bodyExprs.length) {
                    bodyLines.push(emitExpr(bodyExprs[bi], bodyCtx));
                    bi++;
                }
                if (bodyLines.length == 0) bodyLines.push(ind(bodyCtx) + "pass");
                return ind(ctx) + "for " + loopVarName + " in " + mapStr + ":\n" + bodyLines.join("\n");
            default:
        }
        return null;
    }

    static function isHasNextCall(expr:TypedExpr, varId:Int):Bool {
        switch (expr.expr) {
            case TCall(callExpr, args):
                if (args.length != 0) return false;
                switch (callExpr.expr) {
                    case TField(obj, access):
                        var name = getFieldName(access);
                        if (name == "hasNext" || name == "has_next") {
                            return isLocalVar(obj, varId);
                        }
                    default:
                }
            default:
        }
        return false;
    }

    static function isNextCall(expr:TypedExpr, varId:Int):Bool {
        switch (expr.expr) {
            case TCall(callExpr, args):
                switch (callExpr.expr) {
                    case TField(obj, access):
                        if (getFieldName(access) == "next") {
                            return isLocalVar(obj, varId);
                        }
                    default:
                }
            default:
        }
        return false;
    }

    static function isLocalVar(expr:TypedExpr, varId:Int):Bool {
        switch (expr.expr) {
            case TLocal(v): return v.id == varId;
            default: return false;
        }
    }

    static function extractLocalName(expr:TypedExpr):Null<String> {
        switch (expr.expr) {
            case TLocal(v): return sanitizeName(toSnakeCase(v.name));
            default: return null;
        }
    }

    static function emitConstant(c:TConstant, ctx:EmitContext):String {
        switch (c) {
            case TInt(v): return Std.string(v);
            case TFloat(v): return v;
            case TString(s):
                // Escape the string for Python
                var escaped = s.replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t");
                return '"' + escaped + '"';
            case TBool(b): return b ? "True" : "False";
            case TNull: return "None";
            case TThis: return "self";
            case TSuper: return "super()";
        }
    }

    static function emitBinop(op:Binop):String {
        switch (op) {
            case OpAdd: return "+";
            case OpMult: return "*";
            case OpDiv: return "/";
            case OpSub: return "-";
            case OpAssign: return "=";
            case OpEq: return "==";
            case OpNotEq: return "!=";
            case OpGt: return ">";
            case OpGte: return ">=";
            case OpLt: return "<";
            case OpLte: return "<=";
            case OpAnd: return "&";
            case OpOr: return "|";
            case OpXor: return "^";
            case OpBoolAnd: return "and";
            case OpBoolOr: return "or";
            case OpShl: return "<<";
            case OpShr: return ">>";
            case OpUShr: return ">>";
            case OpMod: return "%";
            case OpAssignOp(innerOp): return emitBinop(innerOp) + "=";
            case OpInterval: return "...";  // shouldn't appear directly
            case OpArrow: return "->";
            case OpIn: return "in";
            case OpNullCoal: return "??";  // shouldn't appear in our code
        }
        return "??";  // unreachable
    }

    static function emitCall(callExpr:TypedExpr, args:Array<TypedExpr>, ctx:EmitContext):String {
        // Check for special calls
        switch (callExpr.expr) {
            case TField(obj, access):
                var fieldName = getFieldName(access);

                // Check for Math.* calls
                switch (obj.expr) {
                    case TTypeExpr(moduleType):
                        switch (moduleType) {
                            case TClassDecl(classRef):
                                var cls = classRef.get();
                                if (cls.name == "Math") {
                                    return emitMathCall(fieldName, args, ctx);
                                }
                                if (cls.name == "Std") {
                                    return emitStdCall(fieldName, args, ctx);
                                }
                                // Cross-module call (e.g. Ids.parseTopComponents)
                                if (cls.pack.join(".") == "triewubi" && cls.name != ctx.currentClass) {
                                    var modName = toSnakeCase(cls.name);
                                    var funcName = toSnakeCase(fieldName);
                                    if (!ctx.crossImports.exists(modName)) {
                                        ctx.crossImports.set(modName, new Map<String, Bool>());
                                    }
                                    ctx.crossImports.get(modName).set(funcName, true);
                                    var argStrs = new Array<String>();
                                    for (a in args) {
                                        argStrs.push(emitExpr(a, inlineCtx(ctx)));
                                    }
                                    return funcName + "(" + argStrs.join(", ") + ")";
                                }
                                // Same-class call — check if private (needs underscore prefix)
                                if (cls.pack.join(".") == "triewubi" && cls.name == ctx.currentClass) {
                                    var funcName = toSnakeCase(fieldName);
                                    // Check if the field is public
                                    var isPublic = true;
                                    switch (access) {
                                        case FStatic(_, fieldRef):
                                            isPublic = fieldRef.get().isPublic;
                                        default:
                                    }
                                    var prefix = if (isPublic) "" else "_";
                                    var argStrs = new Array<String>();
                                    for (a in args) {
                                        argStrs.push(emitExpr(a, inlineCtx(ctx)));
                                    }
                                    return prefix + funcName + "(" + argStrs.join(", ") + ")";
                                }
                            default:
                        }
                    default:
                }

                // Check for Map/Array method calls on instances
                var objType = obj.t;
                switch (objType) {
                    case TAbstract(absRef, params):
                        var abs = absRef.get();
                        if (abs.module == "haxe.ds.Map" || abs.name == "IMap") {
                            return emitMapMethodCall(obj, fieldName, args, params, ctx);
                        }
                    case TInst(classRef, params):
                        var cls = classRef.get();
                        if (cls.name == "Array") {
                            return emitArrayMethodCall(obj, fieldName, args, ctx);
                        }
                        if (cls.name == "String") {
                            return emitStringMethodCall(obj, fieldName, args, ctx);
                        }
                        if (cls.name == "StringMap" || cls.name == "IntMap") {
                            return emitMapMethodCall(obj, fieldName, args, params, ctx);
                        }
                    default:
                }

                // StringTools static calls
                switch (obj.expr) {
                    case TTypeExpr(moduleType):
                        switch (moduleType) {
                            case TClassDecl(classRef):
                                var cls = classRef.get();
                                if (cls.name == "StringTools") {
                                    return emitStringToolsCall(fieldName, args, ctx);
                                }
                            default:
                        }
                    default:
                }
            default:
        }

        // Fallback: catch .push() as .append() regardless of inferred type
        switch (callExpr.expr) {
            case TField(obj, access):
                var fname = getFieldName(access);
                if (fname == "push") {
                    var objStr = emitExpr(obj, inlineCtx(ctx));
                    var val = emitExpr(args[0], inlineCtx(ctx));
                    return ind(ctx) + objStr + ".append(" + val + ")";
                }
                if (fname == "hasNext" || fname == "has_next") {
                    // Iterator .hasNext() — not directly translatable, handled by TFor/TWhile
                    var objStr = emitExpr(obj, inlineCtx(ctx));
                    return objStr + ".__iter_has_next__()";
                }
                if (fname == "next") {
                    var objStr = emitExpr(obj, inlineCtx(ctx));
                    return "next(" + objStr + ")";
                }
            default:
        }

        // Generic call
        var funcStr = emitExpr(callExpr, inlineCtx(ctx));
        var argStrs = new Array<String>();
        for (a in args) {
            argStrs.push(emitExpr(a, inlineCtx(ctx)));
        }
        return funcStr + "(" + argStrs.join(", ") + ")";
    }

    static function emitMathCall(name:String, args:Array<TypedExpr>, ctx:EmitContext):String {
        ctx.flags.set("needsMath", true);
        var argStrs = new Array<String>();
        for (a in args) {
            argStrs.push(emitExpr(a, inlineCtx(ctx)));
        }
        if (name == "abs") return "abs(" + argStrs.join(", ") + ")";
        if (name == "max") return "max(" + argStrs.join(", ") + ")";
        if (name == "min") return "min(" + argStrs.join(", ") + ")";
        if (name == "sqrt") return "math.sqrt(" + argStrs.join(", ") + ")";
        if (name == "acos") return "math.acos(" + argStrs.join(", ") + ")";
        if (name == "floor") return "math.floor(" + argStrs.join(", ") + ")";
        if (name == "ceil") return "math.ceil(" + argStrs.join(", ") + ")";
        if (name == "round") return "round(" + argStrs.join(", ") + ")";
        return "math." + name + "(" + argStrs.join(", ") + ")";
    }

    static function emitStdCall(name:String, args:Array<TypedExpr>, ctx:EmitContext):String {
        var argStrs = new Array<String>();
        for (a in args) {
            argStrs.push(emitExpr(a, inlineCtx(ctx)));
        }
        if (name == "int") return "int(" + argStrs.join(", ") + ")";
        if (name == "parseInt") return "int(" + argStrs.join(", ") + ")";
        if (name == "parseFloat") return "float(" + argStrs.join(", ") + ")";
        if (name == "string") return "str(" + argStrs.join(", ") + ")";
        return name + "(" + argStrs.join(", ") + ")";
    }

    static function emitMapMethodCall(obj:TypedExpr, method:String, args:Array<TypedExpr>, params:Array<Type>,
            ctx:EmitContext):String {
        var objStr = emitExpr(obj, inlineCtx(ctx));

        if (method == "set") {
            var key = emitExpr(args[0], inlineCtx(ctx));
            var val = emitExpr(args[1], inlineCtx(ctx));
            return ind(ctx) + objStr + "[" + key + "] = " + val;
        }
        if (method == "get") {
            var key = emitExpr(args[0], inlineCtx(ctx));
            return objStr + "[" + key + "]";
        }
        if (method == "exists") {
            var key = emitExpr(args[0], inlineCtx(ctx));
            return key + " in " + objStr;
        }
        if (method == "remove") {
            var key = emitExpr(args[0], inlineCtx(ctx));
            return ind(ctx) + "del " + objStr + "[" + key + "]";
        }
        if (method == "keys") {
            return objStr + ".keys()";
        }
        if (method == "iterator") {
            return objStr + ".values()";
        }
        return objStr + "." + method + "()";
    }

    static function emitArrayMethodCall(obj:TypedExpr, method:String, args:Array<TypedExpr>, ctx:EmitContext):String {
        var objStr = emitExpr(obj, inlineCtx(ctx));
        if (method == "push") {
            var val = emitExpr(args[0], inlineCtx(ctx));
            return ind(ctx) + objStr + ".append(" + val + ")";
        }
        if (method == "pop") {
            return objStr + ".pop()";
        }
        if (method == "sort") {
            // Haxe sort takes a comparator; Python sort uses key=functools.cmp_to_key
            ctx.flags.set("needsFunctools", true);
            var cmp = emitExpr(args[0], inlineCtx(ctx));
            return ind(ctx) + objStr + ".sort(key=functools.cmp_to_key(" + cmp + "))";
        }
        if (method == "copy") {
            return "list(" + objStr + ")";
        }
        if (method == "slice") {
            var argStrs = new Array<String>();
            for (a in args) {
                argStrs.push(emitExpr(a, inlineCtx(ctx)));
            }
            if (argStrs.length == 1) {
                return objStr + "[" + argStrs[0] + ":]";
            }
            if (argStrs.length == 2) {
                var end = argStrs[1];
                if (end == "None" || end == "null") {
                    return objStr + "[" + argStrs[0] + ":]";
                }
                return objStr + "[" + argStrs[0] + ":" + end + "]";
            }
            return objStr + "[:]";
        }
        if (method == "join") {
            var sep = emitExpr(args[0], inlineCtx(ctx));
            return sep + ".join(" + objStr + ")";
        }
        if (method == "length") {
            return "len(" + objStr + ")";
        }
        return objStr + "." + method + "()";
    }

    static function emitStringMethodCall(obj:TypedExpr, method:String, args:Array<TypedExpr>, ctx:EmitContext):String {
        var objStr = emitExpr(obj, inlineCtx(ctx));
        if (method == "charAt") {
            var idx = emitExpr(args[0], inlineCtx(ctx));
            return objStr + "[" + idx + "]";
        }
        if (method == "length") {
            return "len(" + objStr + ")";
        }
        if (method == "substr") {
            var argStrs = new Array<String>();
            for (a in args) {
                argStrs.push(emitExpr(a, inlineCtx(ctx)));
            }
            if (argStrs.length == 1) {
                return objStr + "[" + argStrs[0] + ":]";
            }
            return objStr + "[" + argStrs[0] + ":" + argStrs[0] + " + " + argStrs[1] + "]";
        }
        if (method == "indexOf") {
            var val = emitExpr(args[0], inlineCtx(ctx));
            return objStr + ".find(" + val + ")";
        }
        if (method == "split") {
            var sep = emitExpr(args[0], inlineCtx(ctx));
            return objStr + ".split(" + sep + ")";
        }
        if (method == "replace") {
            var from = emitExpr(args[0], inlineCtx(ctx));
            var to = emitExpr(args[1], inlineCtx(ctx));
            return objStr + ".replace(" + from + ", " + to + ")";
        }
        return objStr + "." + method + "()";
    }

    static function emitStringToolsCall(name:String, args:Array<TypedExpr>, ctx:EmitContext):String {
        if (name == "fastCodeAt") {
            var s = emitExpr(args[0], inlineCtx(ctx));
            var i = emitExpr(args[1], inlineCtx(ctx));
            return "ord(" + s + "[" + i + "])";
        }
        if (name == "startsWith") {
            var s = emitExpr(args[0], inlineCtx(ctx));
            var prefix = emitExpr(args[1], inlineCtx(ctx));
            return s + ".startswith(" + prefix + ")";
        }
        if (name == "endsWith") {
            var s = emitExpr(args[0], inlineCtx(ctx));
            var suffix = emitExpr(args[1], inlineCtx(ctx));
            return s + ".endswith(" + suffix + ")";
        }
        if (name == "ltrim") {
            var s = emitExpr(args[0], inlineCtx(ctx));
            return s + ".lstrip()";
        }
        if (name == "rtrim") {
            var s = emitExpr(args[0], inlineCtx(ctx));
            return s + ".rstrip()";
        }
        if (name == "trim") {
            var s = emitExpr(args[0], inlineCtx(ctx));
            return s + ".strip()";
        }
        var argStrs = new Array<String>();
        for (a in args) {
            argStrs.push(emitExpr(a, inlineCtx(ctx)));
        }
        return "StringTools." + name + "(" + argStrs.join(", ") + ")";
    }

    static function emitFieldAccess(obj:TypedExpr, access:FieldAccess, ctx:EmitContext):String {
        var fieldName = getFieldName(access);

        // Check for static access on types
        switch (obj.expr) {
            case TTypeExpr(moduleType):
                switch (moduleType) {
                    case TClassDecl(classRef):
                        var cls = classRef.get();
                        if (cls.name == "Math") {
                            if (fieldName == "PI") {
                                ctx.flags.set("needsMath", true);
                                return "math.pi";
                            }
                            if (fieldName == "POSITIVE_INFINITY") return "float('inf')";
                            if (fieldName == "NEGATIVE_INFINITY") return "float('-inf')";
                            if (fieldName == "NaN") return "float('nan')";
                        }
                        // Static field access on triewubi classes (e.g. Ids.IDS_ARITY)
                        if (cls.pack.join(".") == "triewubi") {
                            // Check if it's a constant (all uppercase with underscores)
                            var isConst = true;
                            for (ci in 0...fieldName.length) {
                                var ch = fieldName.charCodeAt(ci);
                                if (!((ch >= 65 && ch <= 90) || ch == 95 || (ch >= 48 && ch <= 57))) {
                                    isConst = false;
                                    break;
                                }
                            }
                            if (isConst) {
                                return "_" + fieldName;
                            }
                            // Check if field is public or private (for _ prefix)
                            var isPublic = true;
                            switch (access) {
                                case FStatic(_, fieldRef):
                                    isPublic = fieldRef.get().isPublic;
                                default:
                            }
                            var prefix = if (isPublic) "" else "_";
                            return prefix + toSnakeCase(fieldName);
                        }
                    default:
                }
            default:
        }

        // .length on arrays/strings → len()
        if (fieldName == "length") {
            var objStr = emitExpr(obj, inlineCtx(ctx));
            return "len(" + objStr + ")";
        }

        var objStr = emitExpr(obj, inlineCtx(ctx));

        // Anonymous struct field access (e.g. result.fst)
        switch (access) {
            case FAnon(fieldRef):
                var f = fieldRef.get();
                if (f.name == "fst") return objStr + "[0]";
                if (f.name == "snd") return objStr + "[1]";
                return objStr + "." + toSnakeCase(f.name);
            default:
        }

        return objStr + "." + toSnakeCase(fieldName);
    }

    static function emitNew(cls:ClassType, typeParams:Array<Type>, args:Array<TypedExpr>, ctx:EmitContext):String {
        var name = cls.name;

        // Map → dict (always emit as dict, matching original Python patterns)
        if (name == "StringMap" || name == "IntMap" || name == "ObjectMap" || name == "Map" || cls.module == "haxe.ds.Map") {
            return "{}";
        }

        if (name == "Array") {
            return "[]";
        }

        var argStrs = new Array<String>();
        for (a in args) {
            argStrs.push(emitExpr(a, inlineCtx(ctx)));
        }
        return name + "(" + argStrs.join(", ") + ")";
    }

    static function emitSwitch(subject:TypedExpr, cases:Array<{values:Array<TypedExpr>, expr:TypedExpr}>,
            defaultExpr:Null<TypedExpr>, ctx:EmitContext):String {
        var subStr = emitExpr(subject, inlineCtx(ctx));
        var lines = new Array<String>();
        var first = true;
        for (c in cases) {
            var vals = new Array<String>();
            for (v in c.values) {
                vals.push(emitExpr(v, inlineCtx(ctx)));
            }
            var keyword = if (first) "if" else "elif";
            first = false;
            lines.push(ind(ctx) + keyword + " " + subStr + " == " + vals.join(" or " + subStr + " == ") + ":");
            lines.push(emitExpr(c.expr, indented(ctx)));
        }
        if (defaultExpr != null) {
            lines.push(ind(ctx) + "else:");
            lines.push(emitExpr(defaultExpr, indented(ctx)));
        }
        return lines.join("\n");
    }

    static function emitObjectDecl(fields:Array<{name:String, expr:TypedExpr}>, ctx:EmitContext):String {
        // Anonymous struct → Python tuple
        var parts = new Array<String>();
        for (f in fields) {
            parts.push(emitExpr(f.expr, inlineCtx(ctx)));
        }
        if (parts.length == 2) {
            return "(" + parts[0] + ", " + parts[1] + ")";
        }
        return "(" + parts.join(", ") + ")";
    }

    static function emitForIterator(iterExpr:TypedExpr, ctx:EmitContext):String {
        // Detect IntIterator pattern (range)
        switch (iterExpr.expr) {
            case TNew(classRef, _, args):
                var cls = classRef.get();
                if (cls.name == "IntIterator") {
                    var start = emitExpr(args[0], inlineCtx(ctx));
                    var end = emitExpr(args[1], inlineCtx(ctx));
                    if (start == "0") {
                        return "range(" + end + ")";
                    }
                    return "range(" + start + ", " + end + ")";
                }
            default:
        }
        return emitExpr(iterExpr, inlineCtx(ctx));
    }

    static function emitTypeForVar(type:Type):String {
        return emitType(type);
    }

    // --- Helpers ---

    static function getFieldName(access:FieldAccess):String {
        switch (access) {
            case FInstance(_, _, fieldRef): return fieldRef.get().name;
            case FStatic(_, fieldRef): return fieldRef.get().name;
            case FAnon(fieldRef): return fieldRef.get().name;
            case FClosure(_, fieldRef): return fieldRef.get().name;
            case FDynamic(name): return name;
            case FEnum(_, enumField): return enumField.name;
        }
    }

    static function toSnakeCase(name:String):String {
        var result = new StringBuf();
        var i = 0;
        while (i < name.length) {
            var c = name.charCodeAt(i);
            if (c >= 65 && c <= 90) {
                // Uppercase letter
                if (i > 0) {
                    var prev = name.charCodeAt(i - 1);
                    // Don't add underscore if previous was also uppercase (acronym)
                    // or if previous was underscore
                    if (prev != 95 && !(prev >= 65 && prev <= 90)) {
                        result.addChar(95); // '_'
                    }
                }
                result.addChar(c + 32); // toLower
            } else {
                result.addChar(c);
            }
            i++;
        }
        return result.toString();
    }

    static var PYTHON_RESERVED:Map<String, Bool>;

    static function initReserved():Void {
        if (PYTHON_RESERVED != null) return;
        PYTHON_RESERVED = new Map<String, Bool>();
        var words = [
            "class", "def", "import", "from", "lambda", "pass", "yield", "with", "except", "global", "nonlocal", "raise",
            "and", "or", "not", "in", "is", "type", "match", "del", "try", "finally", "elif", "else", "if", "while", "for",
            "break", "continue", "return", "as", "assert", "async", "await"
        ];
        for (w in words) {
            PYTHON_RESERVED.set(w, true);
        }
    }

    static function sanitizeName(name:String):String {
        initReserved();
        // Sanitize compiler-generated names with special chars
        var clean = new StringBuf();
        for (i in 0...name.length) {
            var ch = name.charCodeAt(i);
            if ((ch >= 65 && ch <= 90) || (ch >= 97 && ch <= 122) || (ch >= 48 && ch <= 57) || ch == 95) {
                clean.addChar(ch);
            } else {
                clean.add("_");
            }
        }
        var result = clean.toString();
        if (result.length == 0 || (result.charCodeAt(0) >= 48 && result.charCodeAt(0) <= 57)) {
            result = "_" + result;
        }
        if (PYTHON_RESERVED.exists(result)) {
            return result + "_";
        }
        return result;
    }

    static function ind(ctx:EmitContext):String {
        if (!ctx.emitIndent) return "";
        var s = "";
        var i = 0;
        while (i < ctx.indent) {
            s += "    ";
            i++;
        }
        return s;
    }

    static function inlineCtx(ctx:EmitContext):EmitContext {
        var c = new EmitContext();
        c.indent = ctx.indent;
        c.emitIndent = false;
        c.flags = ctx.flags;
        c.crossImports = ctx.crossImports;
        c.currentClass = ctx.currentClass;
        return c;
    }

    static function indented(ctx:EmitContext):EmitContext {
        var c = new EmitContext();
        c.indent = ctx.indent + 1;
        c.emitIndent = true;
        c.flags = ctx.flags;
        c.crossImports = ctx.crossImports;
        c.currentClass = ctx.currentClass;
        return c;
    }
}

class EmitContext {
    public var indent:Int = 0;
    public var emitIndent:Bool = true;
    public var flags:Map<String, Bool>;  // shared mutable flags (needsMath, etc.)
    public var crossImports:Map<String, Map<String, Bool>>;
    public var currentClass:String = "";

    public function new() {
        flags = new Map<String, Bool>();
        crossImports = new Map<String, Map<String, Bool>>();
    }
}
#end
