package pycompiler;

#if (macro || reflaxe_runtime)
import haxe.macro.Type;
import haxe.macro.Expr;

import reflaxe.data.ClassFuncData;
import reflaxe.data.ClassVarData;
import reflaxe.data.EnumOptionData;

using StringTools;

class PythonCompiler extends reflaxe.DirectToStringCompiler {
	// Instance state (replaces EmitContext)
	var _indent:Int = 0;
	var _emitIndent:Bool = true;
	var _needsMath:Bool = false;
	var _needsFunctools:Bool = false;
	var _crossImports:Map<String, Map<String, Bool>>;
	var _currentClass:String = "";

	// --- Context helpers ---

	function ind():String {
		if (!_emitIndent)
			return "";
		var s = "";
		var i = 0;
		while (i < _indent) {
			s += "    ";
			i++;
		}
		return s;
	}

	function indAt(level:Int):String {
		var s = "";
		var i = 0;
		while (i < level) {
			s += "    ";
			i++;
		}
		return s;
	}

	function compileInline(expr:TypedExpr):String {
		if (expr == null)
			return "pass";
		var saved = _emitIndent;
		_emitIndent = false;
		var result = compileExpression(expr);
		_emitIndent = saved;
		return result != null ? result : "";
	}

	function compileBlock(expr:TypedExpr):String {
		var savedI = _indent;
		var savedE = _emitIndent;
		_indent++;
		_emitIndent = true;
		var result:String;
		if (expr == null) {
			result = ind() + "pass";
		} else {
			result = compileExpression(expr);
			if (result == null)
				result = ind() + "pass";
		}
		_indent = savedI;
		_emitIndent = savedE;
		return result;
	}

	function compileStatement(expr:TypedExpr):String {
		if (expr == null)
			return ind() + "pass";
		var saved = _emitIndent;
		_emitIndent = true;
		var result = compileExpression(expr);
		_emitIndent = saved;
		return result != null ? result : ind() + "pass";
	}

	// --- Main compilation methods ---

	function compileClassImpl(classType:ClassType, varFields:Array<ClassVarData>, funcFields:Array<ClassFuncData>):Null<String> {
		if (classType.pack.join(".") != "triewubi")
			return null;
		if (classType.name == "Main")
			return null;

		setOutputFileName(toSnakeCase(classType.name));

		// Reset state
		_needsMath = false;
		_needsFunctools = false;
		_crossImports = new Map<String, Map<String, Bool>>();
		_currentClass = classType.name;

		// Compile functions (sets import flags as side effect)
		var funcBodies = new Array<String>();
		for (f in funcFields) {
			if (f.field.name == "__init__")
				continue;

			var pyName = toSnakeCase(f.field.name);
			var sig = emitSignature(pyName, f.field.type, f.field.isPublic);

			_indent = 1;
			_emitIndent = true;
			var body = f.expr != null ? compileExpression(f.expr) : null;
			if (body == null)
				body = "    pass";

			funcBodies.push(sig + "\n" + body);
		}

		// Build header
		var lines = new Array<String>();
		lines.push("from __future__ import annotations\n");

		if (_needsFunctools)
			lines.push("import functools");
		if (_needsMath)
			lines.push("import math");

		for (mod in _crossImports.keys()) {
			var funcs = new Array<String>();
			for (fn in _crossImports.get(mod).keys()) {
				funcs.push(fn);
			}
			funcs.sort(function(a:String, b:String):Int {
				return a < b ? -1 : (a > b ? 1 : 0);
			});
			lines.push("from triewubi.generated." + mod + " import " + funcs.join(", ") + "\n");
		}

		if (_needsMath || _needsFunctools || hasKeys(_crossImports)) {
			lines.push("");
		}

		// Static var initializations (e.g. _IDS_ARITY)
		if (classType.name == "Ids") {
			lines.push("_IDS_ARITY: dict[str, int] = {");
			lines.push('    "\u2FF0": 2, "\u2FF1": 2, "\u2FF4": 2, "\u2FF5": 2, "\u2FF6": 2, "\u2FF7": 2,');
			lines.push('    "\u2FF8": 2, "\u2FF9": 2, "\u2FFA": 2, "\u2FFB": 2, "\u2FF2": 3, "\u2FF3": 3,');
			lines.push("}\n\n");
		}

		// Function bodies
		for (i in 0...funcBodies.length) {
			lines.push(funcBodies[i]);
			if (i < funcBodies.length - 1) {
				lines.push("\n");
			}
		}

		return lines.join("\n") + "\n";
	}

	function compileEnumImpl(enumType:EnumType, options:Array<EnumOptionData>):Null<String> {
		return null;
	}

	function compileExpressionImpl(expr:TypedExpr, topLevel:Bool):Null<String> {
		if (expr == null)
			return ind() + "pass";
		return emitExprDef(expr.expr, expr.t);
	}

	// --- Expression compilation ---

	function emitExprDef(def:TypedExprDef, type:Type):String {
		switch (def) {
			case TBlock(exprs):
				if (exprs.length == 0)
					return ind() + "pass";
				var lines = new Array<String>();
				var i = 0;
				while (i < exprs.length) {
					if (i + 1 < exprs.length) {
						var forLoop = detectMapIterator(exprs[i], exprs[i + 1]);
						if (forLoop != null) {
							lines.push(forLoop);
							i += 2;
							continue;
						}
					}
					var line = compileExpression(exprs[i]);
					if (line != null)
						lines.push(line);
					i++;
				}
				return lines.join("\n");

			case TArray(e1, e2):
				var arr = compileInline(e1);
				var idx = compileInline(e2);
				return arr + "[" + idx + "]";

			case TConst(constant):
				return emitConstant(constant);

			case TLocal(v):
				return sanitizeName(toSnakeCase(v.name));

			case TVar(v, maybeExpr):
				var name = sanitizeName(toSnakeCase(v.name));
				if (maybeExpr != null) {
					var val = compileInline(maybeExpr);
					return ind() + name + " = " + val;
				}
				var typeStr = emitType(v.t);
				return ind() + name + ": " + typeStr;

			case TBinop(op, e1, e2):
				var left = compileInline(e1);
				var right = compileInline(e2);
				var opStr = emitBinop(op);
				switch (op) {
					case OpAssign | OpAssignOp(_):
						return ind() + left + " " + opStr + " " + right;
					default:
						return left + " " + opStr + " " + right;
				}

			case TUnop(op, postFix, e):
				var val = compileInline(e);
				switch (op) {
					case OpNeg:
						return "-" + val;
					case OpNot:
						return "not " + val;
					case OpNegBits:
						return "~" + val;
					case OpIncrement:
						return ind() + val + " += 1";
					case OpDecrement:
						return ind() + val + " -= 1";
					case OpSpread:
						return "*" + val;
				}

			case TCall(callExpr, args):
				return emitCall(callExpr, args);

			case TField(obj, access):
				return emitFieldAccess(obj, access);

			case TIf(econd, eif, eelse):
				if (!_emitIndent && eelse != null) {
					var cond = compileInline(econd);
					var trueVal = compileInline(eif);
					var falseVal = compileInline(eelse);
					return trueVal + " if " + cond + " else " + falseVal;
				}
				var cond = compileInline(econd);
				var body = compileBlock(eif);
				var result = ind() + "if " + cond + ":\n" + body;
				if (eelse != null) {
					switch (eelse.expr) {
						case TIf(_, _, _):
							var elseStr = compileStatement(eelse);
							var trimmed = elseStr.ltrim();
							if (trimmed.startsWith("if ")) {
								result += "\n" + ind() + "el" + trimmed;
							} else {
								result += "\n" + ind() + "else:\n" + compileBlock(eelse);
							}
						default:
							result += "\n" + ind() + "else:\n" + compileBlock(eelse);
					}
				}
				return result;

			case TWhile(econd, ebody, normalWhile):
				var cond = compileInline(econd);
				var body = compileBlock(ebody);
				if (normalWhile) {
					return ind() + "while " + cond + ":\n" + body;
				} else {
					var innerInd = indAt(_indent + 1);
					var innerInnerInd = indAt(_indent + 2);
					return ind() + "while True:\n" + body + "\n" + innerInd + "if not (" + cond + "):\n" + innerInnerInd + "break";
				}

			case TFor(v, eiter, ebody):
				var varName = sanitizeName(toSnakeCase(v.name));
				var iterStr = emitForIterator(eiter);
				var body = compileBlock(ebody);
				return ind() + "for " + varName + " in " + iterStr + ":\n" + body;

			case TReturn(maybeExpr):
				if (maybeExpr != null) {
					var val = compileInline(maybeExpr);
					return ind() + "return " + val;
				}
				return ind() + "return";

			case TArrayDecl(values):
				if (values.length == 0)
					return "[]";
				var parts = new Array<String>();
				for (v in values) {
					parts.push(compileInline(v));
				}
				return "[" + parts.join(", ") + "]";

			case TNew(classRef, typeParams, args):
				var cls = classRef.get();
				return emitNew(cls, typeParams, args);

			case TSwitch(subject, cases, defaultExpr):
				return emitSwitch(subject, cases, defaultExpr);

			case TBreak:
				return ind() + "break";

			case TContinue:
				return ind() + "continue";

			case TCast(e, _):
				return compileExpression(e) ?? "";

			case TMeta(_, e):
				return compileExpression(e) ?? "";

			case TParenthesis(e):
				var inner = compileInline(e);
				return "(" + inner + ")";

			case TObjectDecl(fields):
				return emitObjectDecl(fields);

			case TEnumParameter(_, _, _):
				return "pass  # TODO: TEnumParameter";

			case TEnumIndex(_):
				return "pass  # TODO: TEnumIndex";

			case TFunction(tfunc):
				var params = new Array<String>();
				for (p in tfunc.args) {
					params.push(sanitizeName(toSnakeCase(p.v.name)));
				}
				var lambdaBody = tryUnwrapReturn(tfunc.expr);
				if (lambdaBody != null) {
					var bodyStr = compileInline(lambdaBody);
					return "lambda " + params.join(", ") + ": " + bodyStr;
				}
				return "pass  # TODO: complex lambda";

			case TThrow(e):
				var val = compileInline(e);
				return ind() + "raise " + val;

			case TTry(e, catches):
				return "pass  # TODO: TTry";

			case TTypeExpr(_):
				return "pass  # TODO: TTypeExpr";

			case TIdent(s):
				return sanitizeName(toSnakeCase(s));
		}
		return ind() + "pass  # TODO: unhandled";
	}

	// --- Expression helpers ---

	function tryUnwrapReturn(expr:TypedExpr):Null<TypedExpr> {
		if (expr == null)
			return null;
		switch (expr.expr) {
			case TReturn(e):
				return e;
			case TBlock(exprs):
				if (exprs.length == 1)
					return tryUnwrapReturn(exprs[0]);
				return null;
			case TMeta(_, e):
				return tryUnwrapReturn(e);
			default:
				return null;
		}
	}

	function emitConstant(c:TConstant):String {
		switch (c) {
			case TInt(v):
				return Std.string(v);
			case TFloat(v):
				return v;
			case TString(s):
				var escaped = s.replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t");
				return '"' + escaped + '"';
			case TBool(b):
				return b ? "True" : "False";
			case TNull:
				return "None";
			case TThis:
				return "self";
			case TSuper:
				return "super()";
		}
	}

	function emitBinop(op:Binop):String {
		switch (op) {
			case OpAdd:
				return "+";
			case OpMult:
				return "*";
			case OpDiv:
				return "/";
			case OpSub:
				return "-";
			case OpAssign:
				return "=";
			case OpEq:
				return "==";
			case OpNotEq:
				return "!=";
			case OpGt:
				return ">";
			case OpGte:
				return ">=";
			case OpLt:
				return "<";
			case OpLte:
				return "<=";
			case OpAnd:
				return "&";
			case OpOr:
				return "|";
			case OpXor:
				return "^";
			case OpBoolAnd:
				return "and";
			case OpBoolOr:
				return "or";
			case OpShl:
				return "<<";
			case OpShr:
				return ">>";
			case OpUShr:
				return ">>";
			case OpMod:
				return "%";
			case OpAssignOp(innerOp):
				return emitBinop(innerOp) + "=";
			case OpInterval:
				return "...";
			case OpArrow:
				return "->";
			case OpIn:
				return "in";
			case OpNullCoal:
				return "??";
		}
		return "??";
	}

	function emitCall(callExpr:TypedExpr, args:Array<TypedExpr>):String {
		switch (callExpr.expr) {
			case TField(obj, access):
				var fieldName = getFieldName(access);

				switch (obj.expr) {
					case TTypeExpr(moduleType):
						switch (moduleType) {
							case TClassDecl(classRef):
								var cls = classRef.get();
								if (cls.name == "Math") {
									return emitMathCall(fieldName, args);
								}
								if (cls.name == "Std") {
									return emitStdCall(fieldName, args);
								}
								// Cross-module call
								if (cls.pack.join(".") == "triewubi" && cls.name != _currentClass) {
									var modName = toSnakeCase(cls.name);
									var funcName = toSnakeCase(fieldName);
									if (!_crossImports.exists(modName)) {
										_crossImports.set(modName, new Map<String, Bool>());
									}
									_crossImports.get(modName).set(funcName, true);
									var argStrs = new Array<String>();
									for (a in args) {
										argStrs.push(compileInline(a));
									}
									return funcName + "(" + argStrs.join(", ") + ")";
								}
								// Same-class call
								if (cls.pack.join(".") == "triewubi" && cls.name == _currentClass) {
									var funcName = toSnakeCase(fieldName);
									var isPublic = true;
									switch (access) {
										case FStatic(_, fieldRef):
											isPublic = fieldRef.get().isPublic;
										default:
									}
									var prefix = if (isPublic) "" else "_";
									var argStrs = new Array<String>();
									for (a in args) {
										argStrs.push(compileInline(a));
									}
									return prefix + funcName + "(" + argStrs.join(", ") + ")";
								}
							default:
						}
					default:
				}

				// Map/Array/String method calls on instances
				var objType = obj.t;
				switch (objType) {
					case TAbstract(absRef, params):
						var abs = absRef.get();
						if (abs.module == "haxe.ds.Map" || abs.name == "IMap") {
							return emitMapMethodCall(obj, fieldName, args, params);
						}
					case TInst(classRef, params):
						var cls = classRef.get();
						if (cls.name == "Array") {
							return emitArrayMethodCall(obj, fieldName, args);
						}
						if (cls.name == "String") {
							return emitStringMethodCall(obj, fieldName, args);
						}
						if (cls.name == "StringMap" || cls.name == "IntMap") {
							return emitMapMethodCall(obj, fieldName, args, params);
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
									return emitStringToolsCall(fieldName, args);
								}
							default:
						}
					default:
				}
			default:
		}

		// Fallback: catch specific methods regardless of inferred type
		switch (callExpr.expr) {
			case TField(obj, access):
				var fname = getFieldName(access);
				if (fname == "push") {
					var objStr = compileInline(obj);
					var val = compileInline(args[0]);
					return ind() + objStr + ".append(" + val + ")";
				}
				if (fname == "cca" || fname == "charCodeAt") {
					var objStr = compileInline(obj);
					if (args.length > 0) {
						var idx = compileInline(args[0]);
						return "ord(" + objStr + "[" + idx + "])";
					}
					return "ord(" + objStr + ")";
				}
				if (fname == "hasNext" || fname == "has_next") {
					var objStr = compileInline(obj);
					return objStr + ".__iter_has_next__()";
				}
				if (fname == "next") {
					var objStr = compileInline(obj);
					return "next(" + objStr + ")";
				}
			default:
		}

		// Generic call
		var funcStr = compileInline(callExpr);
		var argStrs = new Array<String>();
		for (a in args) {
			argStrs.push(compileInline(a));
		}
		return funcStr + "(" + argStrs.join(", ") + ")";
	}

	function emitFieldAccess(obj:TypedExpr, access:FieldAccess):String {
		var fieldName = getFieldName(access);

		// Static access on types
		switch (obj.expr) {
			case TTypeExpr(moduleType):
				switch (moduleType) {
					case TClassDecl(classRef):
						var cls = classRef.get();
						if (cls.name == "Math") {
							if (fieldName == "PI") {
								_needsMath = true;
								return "math.pi";
							}
							if (fieldName == "POSITIVE_INFINITY")
								return "float('inf')";
							if (fieldName == "NEGATIVE_INFINITY")
								return "float('-inf')";
							if (fieldName == "NaN")
								return "float('nan')";
						}
						// Static field access on triewubi classes
						if (cls.pack.join(".") == "triewubi") {
							// Check if constant (all uppercase with underscores)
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

		// .length on arrays/strings -> len()
		if (fieldName == "length") {
			var objStr = compileInline(obj);
			return "len(" + objStr + ")";
		}

		var objStr = compileInline(obj);

		// Anonymous struct field access
		switch (access) {
			case FAnon(fieldRef):
				var f = fieldRef.get();
				if (f.name == "fst")
					return objStr + "[0]";
				if (f.name == "snd")
					return objStr + "[1]";
				return objStr + "." + toSnakeCase(f.name);
			default:
		}

		return objStr + "." + toSnakeCase(fieldName);
	}

	function emitNew(cls:ClassType, typeParams:Array<Type>, args:Array<TypedExpr>):String {
		var name = cls.name;

		if (name == "StringMap" || name == "IntMap" || name == "ObjectMap" || name == "Map" || cls.module == "haxe.ds.Map") {
			return "{}";
		}
		if (name == "Array") {
			return "[]";
		}

		var argStrs = new Array<String>();
		for (a in args) {
			argStrs.push(compileInline(a));
		}
		return name + "(" + argStrs.join(", ") + ")";
	}

	function emitSwitch(subject:TypedExpr, cases:Array<{values:Array<TypedExpr>, expr:TypedExpr}>, defaultExpr:Null<TypedExpr>):String {
		var subStr = compileInline(subject);
		var lines = new Array<String>();
		var first = true;
		for (c in cases) {
			var vals = new Array<String>();
			for (v in c.values) {
				vals.push(compileInline(v));
			}
			var keyword = if (first) "if" else "elif";
			first = false;
			lines.push(ind() + keyword + " " + subStr + " == " + vals.join(" or " + subStr + " == ") + ":");
			lines.push(compileBlock(c.expr));
		}
		if (defaultExpr != null) {
			lines.push(ind() + "else:");
			lines.push(compileBlock(defaultExpr));
		}
		return lines.join("\n");
	}

	function emitObjectDecl(fields:Array<{name:String, expr:TypedExpr}>):String {
		var parts = new Array<String>();
		for (f in fields) {
			parts.push(compileInline(f.expr));
		}
		if (parts.length == 2) {
			return "(" + parts[0] + ", " + parts[1] + ")";
		}
		return "(" + parts.join(", ") + ")";
	}

	// --- Stdlib translations ---

	function emitMathCall(name:String, args:Array<TypedExpr>):String {
		_needsMath = true;
		var argStrs = new Array<String>();
		for (a in args) {
			argStrs.push(compileInline(a));
		}
		if (name == "abs")
			return "abs(" + argStrs.join(", ") + ")";
		if (name == "max")
			return "max(" + argStrs.join(", ") + ")";
		if (name == "min")
			return "min(" + argStrs.join(", ") + ")";
		if (name == "sqrt")
			return "math.sqrt(" + argStrs.join(", ") + ")";
		if (name == "acos")
			return "math.acos(" + argStrs.join(", ") + ")";
		if (name == "floor")
			return "math.floor(" + argStrs.join(", ") + ")";
		if (name == "ceil")
			return "math.ceil(" + argStrs.join(", ") + ")";
		if (name == "round")
			return "round(" + argStrs.join(", ") + ")";
		return "math." + name + "(" + argStrs.join(", ") + ")";
	}

	function emitStdCall(name:String, args:Array<TypedExpr>):String {
		var argStrs = new Array<String>();
		for (a in args) {
			argStrs.push(compileInline(a));
		}
		if (name == "int")
			return "int(" + argStrs.join(", ") + ")";
		if (name == "parseInt")
			return "int(" + argStrs.join(", ") + ")";
		if (name == "parseFloat")
			return "float(" + argStrs.join(", ") + ")";
		if (name == "string")
			return "str(" + argStrs.join(", ") + ")";
		return name + "(" + argStrs.join(", ") + ")";
	}

	function emitMapMethodCall(obj:TypedExpr, method:String, args:Array<TypedExpr>, params:Array<Type>):String {
		var objStr = compileInline(obj);

		if (method == "set") {
			var key = compileInline(args[0]);
			var val = compileInline(args[1]);
			return ind() + objStr + "[" + key + "] = " + val;
		}
		if (method == "get") {
			var key = compileInline(args[0]);
			return objStr + "[" + key + "]";
		}
		if (method == "exists") {
			var key = compileInline(args[0]);
			return key + " in " + objStr;
		}
		if (method == "remove") {
			var key = compileInline(args[0]);
			return ind() + "del " + objStr + "[" + key + "]";
		}
		if (method == "keys") {
			return objStr + ".keys()";
		}
		if (method == "iterator") {
			return objStr + ".values()";
		}
		return objStr + "." + method + "()";
	}

	function emitArrayMethodCall(obj:TypedExpr, method:String, args:Array<TypedExpr>):String {
		var objStr = compileInline(obj);
		if (method == "push") {
			var val = compileInline(args[0]);
			return ind() + objStr + ".append(" + val + ")";
		}
		if (method == "pop") {
			return objStr + ".pop()";
		}
		if (method == "sort") {
			_needsFunctools = true;
			var cmp = compileInline(args[0]);
			return ind() + objStr + ".sort(key=functools.cmp_to_key(" + cmp + "))";
		}
		if (method == "copy") {
			return "list(" + objStr + ")";
		}
		if (method == "slice") {
			var argStrs = new Array<String>();
			for (a in args) {
				argStrs.push(compileInline(a));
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
			var sep = compileInline(args[0]);
			return sep + ".join(" + objStr + ")";
		}
		if (method == "length") {
			return "len(" + objStr + ")";
		}
		return objStr + "." + method + "()";
	}

	function emitStringMethodCall(obj:TypedExpr, method:String, args:Array<TypedExpr>):String {
		var objStr = compileInline(obj);
		if (method == "charAt") {
			var idx = compileInline(args[0]);
			return objStr + "[" + idx + "]";
		}
		if (method == "length") {
			return "len(" + objStr + ")";
		}
		if (method == "substr") {
			var argStrs = new Array<String>();
			for (a in args) {
				argStrs.push(compileInline(a));
			}
			if (argStrs.length == 1) {
				return objStr + "[" + argStrs[0] + ":]";
			}
			return objStr + "[" + argStrs[0] + ":" + argStrs[0] + " + " + argStrs[1] + "]";
		}
		if (method == "indexOf") {
			var val = compileInline(args[0]);
			return objStr + ".find(" + val + ")";
		}
		if (method == "split") {
			var sep = compileInline(args[0]);
			return objStr + ".split(" + sep + ")";
		}
		if (method == "replace") {
			var from = compileInline(args[0]);
			var to = compileInline(args[1]);
			return objStr + ".replace(" + from + ", " + to + ")";
		}
		// Haxe-internal .cca() / .charCodeAt() → ord(s[i])
		if (method == "cca" || method == "charCodeAt") {
			if (args.length > 0) {
				var idx = compileInline(args[0]);
				return "ord(" + objStr + "[" + idx + "])";
			}
			return "ord(" + objStr + ")";
		}
		var argStrs = new Array<String>();
		for (a in args) {
			argStrs.push(compileInline(a));
		}
		return objStr + "." + method + "(" + argStrs.join(", ") + ")";
	}

	function emitStringToolsCall(name:String, args:Array<TypedExpr>):String {
		if (name == "fastCodeAt") {
			var s = compileInline(args[0]);
			var i = compileInline(args[1]);
			return "ord(" + s + "[" + i + "])";
		}
		if (name == "startsWith") {
			var s = compileInline(args[0]);
			var prefix = compileInline(args[1]);
			return s + ".startswith(" + prefix + ")";
		}
		if (name == "endsWith") {
			var s = compileInline(args[0]);
			var suffix = compileInline(args[1]);
			return s + ".endswith(" + suffix + ")";
		}
		if (name == "ltrim") {
			var s = compileInline(args[0]);
			return s + ".lstrip()";
		}
		if (name == "rtrim") {
			var s = compileInline(args[0]);
			return s + ".rstrip()";
		}
		if (name == "trim") {
			var s = compileInline(args[0]);
			return s + ".strip()";
		}
		var argStrs = new Array<String>();
		for (a in args) {
			argStrs.push(compileInline(a));
		}
		return "StringTools." + name + "(" + argStrs.join(", ") + ")";
	}

	// --- Iterator detection ---

	function detectMapIterator(e1:TypedExpr, e2:TypedExpr):Null<String> {
		var iterVarName:Null<String> = null;
		var iterVarId:Null<Int> = null;
		var keysCallStr:Null<String> = null;

		switch (e1.expr) {
			case TVar(v, initExpr):
				if (initExpr == null)
					return null;
				iterVarId = v.id;
				iterVarName = sanitizeName(toSnakeCase(v.name));
				keysCallStr = compileInline(initExpr);
				if (!keysCallStr.endsWith(".keys()"))
					return null;
			default:
				return null;
		}

		switch (e2.expr) {
			case TWhile(econd, ebody, normalWhile):
				if (!normalWhile)
					return null;
				var condMatch = isHasNextCall(econd, iterVarId);
				if (!condMatch) {
					var condStr = compileInline(econd);
					condMatch = condStr.indexOf("has_next") >= 0 || condStr.indexOf("hasNext") >= 0;
				}
				if (!condMatch)
					return null;

				var bodyExprs:Array<TypedExpr> = null;
				switch (ebody.expr) {
					case TBlock(exprs):
						bodyExprs = exprs;
					default:
						return null;
				}
				if (bodyExprs.length == 0)
					return null;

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
				if (loopVarName == null) {
					var firstStr = compileInline(bodyExprs[0]);
					if (firstStr == iterVarName + " = next(" + iterVarName + ")") {
						loopVarName = iterVarName;
					}
				}
				if (loopVarName == null)
					return null;

				var mapStr = keysCallStr.substr(0, keysCallStr.length - ".keys()".length);
				var savedI = _indent;
				var savedE = _emitIndent;
				_indent++;
				_emitIndent = true;
				var bodyLines = new Array<String>();
				var bi = 1;
				while (bi < bodyExprs.length) {
					var line = compileExpression(bodyExprs[bi]);
					if (line != null)
						bodyLines.push(line);
					bi++;
				}
				_indent = savedI;
				_emitIndent = savedE;
				if (bodyLines.length == 0)
					bodyLines.push(indAt(_indent + 1) + "pass");
				return ind() + "for " + loopVarName + " in " + mapStr + ":\n" + bodyLines.join("\n");
			default:
		}
		return null;
	}

	function isHasNextCall(expr:TypedExpr, varId:Int):Bool {
		switch (expr.expr) {
			case TCall(callExpr, args):
				if (args.length != 0)
					return false;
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

	function isNextCall(expr:TypedExpr, varId:Int):Bool {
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

	function isLocalVar(expr:TypedExpr, varId:Int):Bool {
		switch (expr.expr) {
			case TLocal(v):
				return v.id == varId;
			default:
				return false;
		}
	}

	function extractLocalName(expr:TypedExpr):Null<String> {
		switch (expr.expr) {
			case TLocal(v):
				return sanitizeName(toSnakeCase(v.name));
			default:
				return null;
		}
	}

	function emitForIterator(iterExpr:TypedExpr):String {
		switch (iterExpr.expr) {
			case TNew(classRef, _, args):
				var cls = classRef.get();
				if (cls.name == "IntIterator") {
					var start = compileInline(args[0]);
					var end = compileInline(args[1]);
					if (start == "0") {
						return "range(" + end + ")";
					}
					return "range(" + start + ", " + end + ")";
				}
			default:
		}
		return compileInline(iterExpr);
	}

	// --- Type emission ---

	function emitSignature(name:String, type:Type, isPublic:Bool):String {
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

	function emitType(type:Type, depth:Int = 0):String {
		if (depth > 10)
			return "Any";
		switch (type) {
			case TAbstract(absRef, params):
				var abs = absRef.get();
				var name = abs.name;
				if (name == "Int")
					return "int";
				if (name == "Float")
					return "float";
				if (name == "Bool")
					return "bool";
				if (name == "Void")
					return "None";
				if (name == "Dynamic")
					return "Any";
				if (name == "Null") {
					if (params.length > 0) {
						return emitType(params[0], depth + 1) + " | None";
					}
					return "None";
				}
				if (name == "Map" || abs.module == "haxe.ds.Map" || name == "IMap") {
					if (params.length >= 2) {
						return emitMapType(params[0], params[1], depth);
					}
					if (abs.type != null) {
						var underlying = emitType(abs.type, depth + 1);
						if (underlying.indexOf("[") >= 0)
							return underlying;
					}
					return "dict";
				}
				if (abs.type != null) {
					return emitType(abs.type, depth + 1);
				}
				return "Any";
			case TInst(classRef, params):
				var cls = classRef.get();
				var name = cls.name;
				if (name.length == 1 && name.charCodeAt(0) >= 65 && name.charCodeAt(0) <= 90) {
					return "Any";
				}
				if (name == "String")
					return "str";
				if (name == "Array") {
					if (params.length > 0) {
						return "list[" + emitType(params[0], depth + 1) + "]";
					}
					return "list";
				}
				if (name == "StringMap") {
					if (params.length > 0) {
						return "dict[str, " + emitType(params[0], depth + 1) + "]";
					}
					return "dict[str, Any]";
				}
				if (name == "IntMap") {
					if (params.length > 0) {
						return "dict[int, " + emitType(params[0], depth + 1) + "]";
					}
					return "dict[int, Any]";
				}
				return name;
			case TType(defRef, params):
				var def = defRef.get();
				if (def.name == "Null") {
					if (params.length > 0) {
						return emitType(params[0], depth + 1) + " | None";
					}
					return "None";
				}
				return emitType(def.type, depth + 1);
			case TAnonymous(anonRef):
				return "tuple";
			case TFun(args, ret):
				return "Any";
			case TEnum(_, _):
				return "Any";
			case TDynamic(_):
				return "Any";
			case TLazy(f):
				return emitType(f(), depth + 1);
			default:
				return "Any";
		}
	}

	function emitMapType(keyType:Type, valueType:Type, depth:Int = 0):String {
		var k = emitType(keyType, depth + 1);
		var v = emitType(valueType, depth + 1);
		if (isUnresolvedType(k) || isUnresolvedType(v)) {
			return "dict";
		}
		return "dict[" + k + ", " + v + "]";
	}

	function isUnresolvedType(s:String):Bool {
		if (s == "Any")
			return true;
		if (s.length == 1) {
			var ch = s.charCodeAt(0);
			return ch >= 65 && ch <= 90;
		}
		return false;
	}

	function defaultForType(type:Type):String {
		switch (type) {
			case TAbstract(absRef, params):
				var name = absRef.get().name;
				if (name == "Int")
					return "0";
				if (name == "Float")
					return "0.0";
				if (name == "Bool")
					return "False";
				if (name == "Null")
					return "None";
				return "None";
			case TInst(classRef, _):
				var name = classRef.get().name;
				if (name == "String")
					return '""';
				return "None";
			default:
				return "None";
		}
	}

	// --- Utilities ---

	static function toSnakeCase(name:String):String {
		var result = new StringBuf();
		var i = 0;
		while (i < name.length) {
			var c = name.charCodeAt(i);
			if (c >= 65 && c <= 90) {
				if (i > 0) {
					var prev = name.charCodeAt(i - 1);
					if (prev != 95 && !(prev >= 65 && prev <= 90)) {
						result.addChar(95);
					}
				}
				result.addChar(c + 32);
			} else {
				result.addChar(c);
			}
			i++;
		}
		return result.toString();
	}

	function sanitizeName(name:String):String {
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
		// Reserved names handled by Reflaxe's reservedVarNames, but also check here for safety
		if (isPythonReserved(result)) {
			return result + "_";
		}
		return result;
	}

	static function isPythonReserved(name:String):Bool {
		return switch (name) {
			case "class" | "def" | "import" | "from" | "lambda" | "pass" | "yield" | "with" | "except" | "global" | "nonlocal" | "raise" | "and" | "or" | "not" | "in" | "is" | "type" | "match" | "del" | "try" | "finally" | "elif" | "else" | "if" | "while" | "for" | "break" | "continue" | "return" | "as" | "assert" | "async" | "await":
				true;
			default:
				false;
		};
	}

	function getFieldName(access:FieldAccess):String {
		switch (access) {
			case FInstance(_, _, fieldRef):
				return fieldRef.get().name;
			case FStatic(_, fieldRef):
				return fieldRef.get().name;
			case FAnon(fieldRef):
				return fieldRef.get().name;
			case FClosure(_, fieldRef):
				return fieldRef.get().name;
			case FDynamic(name):
				return name;
			case FEnum(_, enumField):
				return enumField.name;
		}
	}

	function hasKeys(m:Map<String, Map<String, Bool>>):Bool {
		for (_ in m.keys())
			return true;
		return false;
	}
}

#end
