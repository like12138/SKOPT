"""Checks on generated source. These are not an operating-system sandbox."""
import ast

DENIED_CALLS = {"breakpoint", "compile", "eval", "exec", "globals", "help", "input", "locals", "open", "__import__"}


def normalize_source(source):
    tree = ast.parse(source)
    class StripImports(ast.NodeTransformer):
        def visit_Import(self, node):
            return None
        def visit_ImportFrom(self, node):
            return None
        def generic_visit(self, node):
            node = super().generic_visit(node)
            if hasattr(node, "body") and isinstance(node.body, list) and not node.body and not isinstance(node, ast.Module):
                node.body = [ast.Pass()]
            return node
    tree = StripImports().visit(tree)
    ast.fix_missing_locations(tree)
    return ast.unparse(tree) + "\n"


def validate_source(source, entry_point, argument_names=None):
    tree = ast.parse(source)
    if any(not isinstance(node, ast.FunctionDef) for node in tree.body):
        raise ValueError("Generated modules may contain only function definitions")
    functions = [node for node in tree.body if node.name == entry_point]
    if len(functions) != 1:
        raise ValueError(f"source must define exactly one {entry_point} function")
    solver = functions[0]
    if argument_names is not None:
        args = solver.args
        if (tuple(x.arg for x in args.args) != tuple(argument_names) or args.posonlyargs
                or args.kwonlyargs or args.vararg or args.kwarg or args.defaults or args.kw_defaults):
            raise ValueError(f"Required signature: {entry_point}({', '.join(argument_names)})")
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.Global, ast.AsyncFunctionDef, ast.ClassDef)):
            raise ValueError(f"disallowed syntax: {type(node).__name__}")
        if isinstance(node, ast.FunctionDef) and node.decorator_list:
            raise ValueError("Function decorators are not allowed")
        if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            raise ValueError("dunder attribute access is disallowed")
        if isinstance(node, ast.Name) and node.id.startswith("__"):
            raise ValueError("dunder names are disallowed")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in DENIED_CALLS:
            raise ValueError(f"disallowed call: {node.func.id}")
    compile(tree, "<skopt-solver>", "exec")
    return tree
