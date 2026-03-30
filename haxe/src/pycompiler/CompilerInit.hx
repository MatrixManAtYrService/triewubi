package pycompiler;

#if (macro || reflaxe_runtime)
import reflaxe.ReflectCompiler;
import reflaxe.preprocessors.ExpressionPreprocessor;

class CompilerInit {
	public static function Start() {
		ReflectCompiler.AddCompiler(new PythonCompiler(), {
			expressionPreprocessors: [
				SanitizeEverythingIsExpression({
					convertIncrementAndDecrementOperators: true,
				}),
				PreventRepeatVariables({}),
				RemoveSingleExpressionBlocks,
				RemoveConstantBoolIfs,
				RemoveUnnecessaryBlocks,
				MarkUnusedVariables,
			],
			fileOutputExtension: ".py",
			outputDirDefineName: "python-output",
			fileOutputType: FilePerClass,
			reservedVarNames: [
				"class", "def", "import", "from", "lambda", "pass", "yield", "with", "except", "global", "nonlocal",
				"raise", "and", "or", "not", "in", "is", "type", "match", "del", "try", "finally", "elif", "else", "if",
				"while", "for", "break", "continue", "return", "as", "assert", "async", "await"
			],
			trackUsedTypes: true,
			ignoreExterns: true,
		});
	}
}
#end
