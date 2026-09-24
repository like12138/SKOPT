"""Structured function contracts and AST-based nested placeholder assembly."""
import ast
import builtins
import copy
import json
import re
import symtable
from .library import version_id
from ..tools.prompts import entry_description

MODULES = {'numpy', 'math', 'random', 'itertools', 'time', 'collections', 'heapq', 'functools', 'bisect'}
GLOBALS = {'np', 'rng', 'math', 'random', 'itertools', 'time', 'collections', 'heapq', 'functools', 'bisect'}
FORBIDDEN = {'exec', 'eval', 'compile', 'open', '__import__', 'input', 'breakpoint', 'globals', 'locals', 'vars', 'getattr', 'setattr', 'delattr', 'exit', 'quit'}
SKILL_DOCSTRING = re.compile(r'Role:\s*(?P<role>.+?)\s*;\s*Inputs:\s*(?P<inputs>.+?)\s*;\s*Output:\s*(?P<output>.+)')
EMPTY_TOOL_FENCE = re.compile(r'\A```(?:json|python)?[ \t]*\r?\n(?P<body>.*?)\r?\n```[ \t]*(?:\r?\n|\Z)', re.DOTALL | re.IGNORECASE)
WORKED_STATUS = re.compile(r'\A>\s*\*Worked for [^*\r\n]+\*[ \t]*(?:\r?\n|\Z)', re.IGNORECASE)
PAYLOAD_FENCE = re.compile(r'\A```(?:json|python)?[ \t]*\r?\n(?P<body>.*?)\r?\n```[ \t]*\Z', re.DOTALL | re.IGNORECASE)


def response_payload(source):
    """Remove only recognized provider UI wrappers while preserving the payload."""
    if not isinstance(source, str) or not source.strip():
        raise ValueError('LLM response must be nonempty text')
    text = source.lstrip('\ufeff').strip()
    while True:
        fence = EMPTY_TOOL_FENCE.match(text)
        if fence and fence.group('body').strip().lower() in ('', '# no tool needed'):
            text = text[fence.end():].lstrip()
            continue
        status = WORKED_STATUS.match(text)
        if status:
            text = text[status.end():].lstrip()
            continue
        break
    fence = PAYLOAD_FENCE.fullmatch(text)
    if fence:
        text = fence.group('body').strip()
    if not text:
        raise ValueError('LLM response contains no payload after removing provider wrappers')
    return text


def declaration(signature):
    tree = ast.parse('def ' + signature.strip().removeprefix('def ').rstrip(':') + ':\n    pass\n')
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise ValueError('Invalid function signature')
    node = tree.body[0]
    if node.decorator_list or getattr(node, 'type_params', None):
        raise ValueError('Decorators and type parameters are unsupported')
    for default in list(node.args.defaults) + [v for v in node.args.kw_defaults if v is not None]:
        ast.literal_eval(default)
    return node


def canonical_signature(signature):
    return ast.unparse(declaration(signature)).split(':\n', 1)[0].removeprefix('def ')


def describe(raw):
    name, signature, output, description = raw['name'], raw['signature'], raw['output'], raw['description']
    if not isinstance(name, str) or not name.isidentifier() or name.startswith('_'):
        raise ValueError('Skill name must be a public Python identifier')
    signature = canonical_signature(signature)
    if (declaration(signature).name != name or not isinstance(output, str) or not output.strip() or
            not isinstance(description, str) or not description.strip()):
        raise ValueError('Invalid name/signature/output/description')
    return dict(name=name, signature=signature, output=output.strip(), description=description.strip())


def parse_skill_docstring(function):
    text = ast.get_docstring(function, clean=False)
    if not isinstance(text, str) or '\n' in text:
        raise ValueError(f'{function.name} needs one one-line Role/Inputs/Output docstring')
    match = SKILL_DOCSTRING.fullmatch(text.strip())
    if not match or not all(value.strip() for value in match.groupdict().values()):
        raise ValueError(f'{function.name} has an invalid Role/Inputs/Output docstring')
    return {key: value.strip() for key, value in match.groupdict().items()}


class Harness:
    def __init__(self, library, task):
        self.lib, self.task = library, task

    def parse_json_response(self, source):
        try:
            raw = json.loads(response_payload(source))
        except json.JSONDecodeError as exc:
            raise ValueError(f'LLM response is not one complete JSON value: {exc}') from exc
        if not isinstance(raw, dict):
            raise ValueError('LLM response must be a JSON object')
        return raw

    def parse_initializer(self, source):
        source = response_payload(source)
        module = ast.parse(source)
        if len(module.body) != 1 or not isinstance(module.body[0], ast.FunctionDef):
            raise ValueError('Initialization must return exactly one complete entry function')
        function = module.body[0]
        expected = canonical_signature(self.task.signature(self.lib.config['runtime']))
        actual = canonical_signature(ast.unparse(function).split(':\n', 1)[0].removeprefix('def '))
        if function.name != self.task.entry or actual != expected:
            raise ValueError(f'Wrong initialization entry signature: expected {expected!r}, actual {actual!r}')
        description = ast.get_docstring(function, clean=False)
        if not isinstance(description, str) or not description.strip() or '\n' in description:
            raise ValueError('Initialization entry needs a one-line algorithm docstring')
        check_source(source)
        return {'description': description.strip(), 'code': ast.unparse(module) + '\n'}

    def parse_implementer(self, source, target, available):
        """Parse one target plus optional complete proposed components."""
        source = response_payload(source)
        module = ast.parse(source)
        if not module.body or any(not isinstance(node, ast.FunctionDef) for node in module.body):
            raise ValueError('Implementer output must contain only top-level function definitions')
        functions = {node.name: node for node in module.body}
        if len(functions) != len(module.body):
            raise ValueError('Implementer output contains duplicate top-level functions')
        target_name = target['name']
        if target_name not in functions:
            raise ValueError(f'Implementer must provide requested target {target_name!r}')
        collisions = (set(functions) - {target_name}) & set(self.lib.state['names'])
        if collisions:
            raise ValueError(f'Cannot redefine existing library skills: {sorted(collisions)!r}')

        available = {row['name']: row for row in available}
        metadata = {}
        for name, function in functions.items():
            if function.decorator_list or getattr(function, 'type_params', None):
                raise ValueError('Decorators and type parameters are unsupported')
            documented = parse_skill_docstring(function)
            signature = canonical_signature(ast.unparse(function).split(':\n', 1)[0].removeprefix('def '))
            metadata[name] = dict(name=name, signature=signature,
                                  output=target['output'] if name == target_name else documented['output'],
                                  description=documented['role'])
        expected_signature = canonical_signature(target['signature'])
        if metadata[target_name]['signature'] != expected_signature:
            raise ValueError(f'Cannot change target {target_name} signature: expected {expected_signature!r}, actual {metadata[target_name]["signature"]!r}')

        def dependencies(table):
            known = set(table) | set(available)
            result = {}
            for name, function in table.items():
                order = []
                parents = {id(child): parent for parent in ast.walk(function) for child in ast.iter_child_nodes(parent)}
                for node in ast.walk(function):
                    if not isinstance(node, ast.Name) or not isinstance(node.ctx, ast.Load) or node.id not in known:
                        continue
                    parent = parents.get(id(node))
                    if not isinstance(parent, ast.Call) or parent.func is not node:
                        raise ValueError(f'Library and proposed skills must be used as direct calls: {node.id}')
                    if node.id not in order:
                        order.append(node.id)
                result[name] = order
            return result

        deps = dependencies(functions)
        reached, visiting = set(), set()
        def visit(name):
            if name in visiting:
                raise ValueError('Cyclic proposed skill dependency')
            if name in reached:
                return
            visiting.add(name)
            for child in deps[name]:
                if child in functions:
                    visit(child)
            visiting.remove(name)
            reached.add(name)
        visit(target_name)
        if reached != set(functions):
            raise ValueError('Implementer emitted unreachable proposed components')

        def proposed_height(name):
            return max((1 + proposed_height(child) for child in deps[name]
                        if child in functions and child != target_name), default=0)
        proposals = set(functions) - {target_name}
        current_names = set(self.lib.state['names']) - {self.task.entry}
        exceeds_names = len(current_names | proposals) > self.lib.config['max_names']
        exceeds_depth = target['depth'] + proposed_height(target_name) > self.lib.config['max_depth']
        if proposals and (exceeds_names or exceeds_depth):
            root = copy.deepcopy(functions[target_name])
            insertion = 1 if ast.get_docstring(root, clean=False) is not None else 0
            root.body[insertion:insertion] = [copy.deepcopy(node) for node in module.body if node.name != target_name]
            functions = {target_name: root}
            metadata = {target_name: metadata[target_name]}
            deps = dependencies(functions)

        specs = []
        for name, function in functions.items():
            children = []
            for child in deps[name]:
                if child in metadata:
                    children.append(metadata[child])
                elif child in available:
                    children.append({k: available[child][k] for k in ('name', 'signature', 'output', 'description')})
            insertion = 1 if ast.get_docstring(function, clean=False) is not None else 0
            placeholders = []
            for child in children:
                placeholder = declaration(child['signature'])
                placeholder.body = [ast.Expr(ast.Constant(child['description'])), ast.Pass()]
                placeholders.append(placeholder)
            function = copy.deepcopy(function)
            function.body[insertion:insertion] = placeholders
            raw = {**metadata[name], 'code': ast.unparse(ast.fix_missing_locations(function)) + '\n',
                   'children': children}
            specs.append(self.normalize(raw))
        if target['depth'] >= self.lib.config['max_depth'] and next(s for s in specs if s['name'] == target_name)['children']:
            raise ValueError('No library dependency can be inserted beyond maximum function depth')
        self.lib.validate_additions(specs)
        return specs

    def normalize(self, raw, *, enforce_child_limit=True):
        spec = describe(raw)
        children = [describe(c) for c in raw.get('children', [])]
        if ((enforce_child_limit and len(children) > self.lib.config['max_children']) or
                len({c['name'] for c in children}) != len(children)):
            raise ValueError('Too many or duplicate child slots')
        tree = ast.parse(raw['code'])
        if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
            raise ValueError('A skill code must contain exactly one function definition')
        function = tree.body[0]
        expected = declaration(spec['signature'])
        if function.name != spec['name'] or ast.dump(function.args) != ast.dump(expected.args):
            raise ValueError('Implementation does not match its required interface')
        if function.decorator_list:
            raise ValueError('Decorated functions are unsupported')
        function.returns = expected.returns
        direct = [n for n in function.body if isinstance(n, ast.FunctionDef)]
        if len({n.name for n in direct}) != len(direct):
            raise ValueError('Duplicate local function bindings')
        names = {c['name'] for c in children}
        slots = {n.name: n for n in direct if n.name in names}
        # Repair legacy misnamed placeholders only when every unmatched declaration
        # is clearly a placeholder. Complete helpers are never candidate slots.
        missing = [c for c in children if c['name'] not in slots]
        unmatched = [n for n in direct if n.name not in names and is_placeholder(n)]
        if len(missing) != len(unmatched):
            raise ValueError('Missing child declaration or undeclared helper placeholder')
        for child, old in zip(missing, unmatched):
            slots[child['name']] = old
        selected = set(slots.values())
        for nested in ast.walk(function):
            if isinstance(nested, ast.FunctionDef) and nested is not function and nested not in selected and is_placeholder(nested):
                raise ValueError('Local utilities must be fully implemented')
        renames = {}
        for child in children:
            old = slots[child['name']]
            if old.name != child['name']:
                renames[old.name] = child['name']
            new = declaration(child['signature'])
            new.body = [ast.Expr(ast.Constant(child['description'])), ast.Pass()]
            function.body[function.body.index(old)] = new
        class Rename(ast.NodeTransformer):
            def visit_FunctionDef(self, node):
                if node is not function:
                    # Never rewrite a name shadowed by a helper's local binding.
                    local = symtable.symtable(ast.unparse(node), '<helper>', 'exec').get_children()[0]
                    if any(s.is_local() and s.get_name() in renames for s in local.get_symbols()):
                        raise ValueError('Ambiguous placeholder rename; use matching child names')
                return self.generic_visit(node)
            def visit_Name(self, node):
                if node.id in renames:
                    node.id = renames[node.id]
                return node
        function = Rename().visit(function)
        # Make the declared description authoritative, including in rendered code.
        if function.body and isinstance(function.body[0], ast.Expr) and isinstance(function.body[0].value, ast.Constant) and isinstance(function.body[0].value.value, str):
            function.body.pop(0)
        function.body.insert(0, ast.Expr(ast.Constant(spec['description'])))
        source = ast.unparse(ast.fix_missing_locations(function)) + '\n'
        check_source(source)
        spec.update(code=source, children=children)
        if spec['name'] == self.task.entry:
            expected_signature = canonical_signature(self.task.signature(self.lib.config['runtime']))
            expected_output = self.task.output(self.lib.config['runtime'])
            if spec['signature'] != expected_signature:
                raise ValueError(f'Wrong task entry signature: expected {expected_signature!r}, actual {spec["signature"]!r}')
            if spec['output'] != expected_output:
                raise ValueError(f'Wrong task entry output: expected {expected_output!r}, actual {spec["output"]!r}')
        return spec

    def parse(self, response, targets=None, allow_new=True):
        rows = response.get('implementations')
        if not isinstance(rows, list) or not rows:
            raise ValueError('Expected a nonempty implementations array')
        specs = [self.normalize(row) for row in rows]
        if len({s['name'] for s in specs}) != len(specs):
            raise ValueError('Only one proposed version per name in one response')
        if targets is not None:
            expected = {t['name']: t for t in targets}
            if set(expected) != {s['name'] for s in specs}:
                raise ValueError('Implement exactly the requested target names')
            for spec in specs:
                target = expected[spec['name']]
                target_signature = canonical_signature(target['signature'])
                if spec['signature'] != target_signature:
                    raise ValueError(f'Cannot change target {spec["name"]} signature: expected {target_signature!r}, actual {spec["signature"]!r}')
                if spec['output'] != target['output']:
                    raise ValueError(f'Cannot change target {spec["name"]} output: expected {target["output"]!r}, actual {spec["output"]!r}')
                if target['depth'] >= self.lib.config['max_depth'] and spec['children']:
                    raise ValueError('Maximum function depth exceeded')
                if not allow_new and any(c['name'] not in self.lib.state['names'] for c in spec['children']):
                    raise ValueError('This request cannot introduce unresolved child functions')
        self.lib.validate_additions(specs)
        return specs

    def parse_splitter(self, source):
        source = response_payload(source)
        module = ast.parse(source)
        if not module.body or any(not isinstance(node, ast.FunctionDef) for node in module.body):
            raise ValueError('Splitter output must contain only top-level function definitions')
        functions = {node.name: node for node in module.body}
        if len(functions) != len(module.body):
            raise ValueError('Splitter output contains duplicate top-level functions')
        if self.task.entry not in functions:
            raise ValueError('Splitter must provide the entry implementation')

        metadata = {}
        for name, function in functions.items():
            if function.decorator_list or getattr(function, 'type_params', None):
                raise ValueError('Decorators and type parameters are unsupported')
            documented = parse_skill_docstring(function)
            signature = ast.unparse(function).split(':\n', 1)[0].removeprefix('def ')
            output = (self.task.output(self.lib.config['runtime'])
                      if name == self.task.entry else documented['output'])
            metadata[name] = dict(name=name, signature=canonical_signature(signature),
                                  output=output, description=documented['role'])

        table = symtable.symtable(source, '<splitter>', 'exec')
        scopes = {child.get_name(): child for child in table.get_children() if child.get_type() == 'function'}
        dependencies = {}
        for name, function in functions.items():
            referenced = set()
            def inspect(scope):
                for symbol in scope.get_symbols():
                    if symbol.get_name() in functions and symbol.is_referenced() and symbol.is_global():
                        referenced.add(symbol.get_name())
                for child_scope in scope.get_children():
                    inspect(child_scope)
            inspect(scopes[name])
            order = []
            for node in ast.walk(function):
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in referenced and node.id not in order:
                    order.append(node.id)
            dependencies[name] = order

        reached, visiting = set(), set()
        def visit(name):
            if name in visiting:
                raise ValueError('Cyclic skill dependency')
            if name in reached:
                return
            visiting.add(name)
            for child in dependencies[name]:
                visit(child)
            visiting.remove(name)
            reached.add(name)
        visit(self.task.entry)
        if reached != set(functions):
            raise ValueError('Splitter emitted unreachable implementations')

        specs = []
        for name, function in functions.items():
            children = [metadata[child] for child in dependencies[name]]
            insertion = 1 if ast.get_docstring(function, clean=False) is not None else 0
            placeholders = []
            for child in children:
                placeholder = declaration(child['signature'])
                placeholder.body = [ast.Expr(ast.Constant(child['description'])), ast.Pass()]
                placeholders.append(placeholder)
            function.body[insertion:insertion] = placeholders
            raw = {**metadata[name], 'code': ast.unparse(ast.fix_missing_locations(function)) + '\n',
                   'children': children}
            specs.append(self.normalize(raw, enforce_child_limit=False))
        self.lib.validate_additions(specs)
        count = len(specs) - 1
        violations = []
        if count > self.lib.config['max_children']:
            violations.append({'type': 'split_children_exceeded',
                               'limit': self.lib.config['max_children'], 'actual': count})
        return specs, violations

    def pending(self, tree, staged):
        versions = {**self.lib.state['versions'], **{version_id(s): s for s in staged}}
        targets = {}
        def walk(node, depth, path, contract):
            if node['version'] is None:
                record = {**contract, 'depth': depth, 'ancestors': path}
                existing = targets.get(node['name'])
                if existing and existing['signature'] != record['signature']:
                    raise ValueError('Conflicting target interfaces')
                if not existing or existing['depth'] < depth:
                    targets[node['name']] = record
                return
            spec = versions[node['version']]
            for child, metadata in zip(node['children'], spec['children']):
                walk(child, depth + 1, path + [{k: spec[k] for k in ('name', 'signature', 'output', 'description')}], metadata)
        walk(tree, 1, [], dict(name=self.task.entry, signature=self.task.signature(self.lib.config['runtime']),
                               output=self.task.output(self.lib.config['runtime']),
                               description=entry_description(self.lib.config['task'])))
        return list(targets.values())

    def bind(self, tree, specs, staged, trace, existing_first=False):
        proposed = {s['name']: s for s in specs}
        versions = {**self.lib.state['versions'], **{version_id(s): s for s in staged + specs}}
        def walk(node, depth, ancestors):
            if depth > self.lib.config['max_depth'] or node['name'] in ancestors:
                raise ValueError('Depth limit or cycle in composition')
            if node['version'] is None:
                if node['name'] not in proposed:
                    return
                spec = proposed[node['name']]
                node['version'] = version_id(spec)
                node['children'] = []
                for child in spec['children']:
                    if existing_first and child['name'] in self.lib.state['names']:
                        new = self.lib.best_tree(child['name'], depth + 1, (*ancestors, node['name']), trace)
                    elif child['name'] in proposed:
                        new = {'name': child['name'], 'version': None, 'children': []}
                        walk(new, depth + 1, (*ancestors, node['name']))
                    elif child['name'] in self.lib.state['names']:
                        new = self.lib.best_tree(child['name'], depth + 1, (*ancestors, node['name']), trace)
                    else:
                        new = {'name': child['name'], 'version': None, 'children': []}
                    node['children'].append(new)
            else:
                spec = versions[node['version']]
                if len(node['children']) != len(spec['children']):
                    raise ValueError('Composition/slot count mismatch')
                for child in node['children']:
                    walk(child, depth + 1, (*ancestors, node['name']))
        walk(tree, 1, ())

    def assemble(self, tree, staged):
        versions = {**self.lib.state['versions'], **{version_id(s): s for s in staged}}
        def expand(node, depth, ancestors):
            if node['version'] is None:
                raise ValueError('Unresolved placeholder')
            if depth > self.lib.config['max_depth'] or node['name'] in ancestors:
                raise ValueError('Invalid composition depth/cycle')
            spec = versions[node['version']]
            function = ast.parse(spec['code']).body[0]
            check_source(spec['code'])
            names = {c['name'] for c in spec['children']}
            slots = {n.name: n for n in function.body if isinstance(n, ast.FunctionDef) and n.name in names}
            if len(slots) != len(node['children']) or len(slots) != len(spec['children']):
                raise ValueError('Wrong number of children')
            for child, metadata in zip(node['children'], spec['children']):
                old = slots[metadata['name']]
                bound = versions[child['version']]
                expected = (metadata['name'], metadata['signature'], metadata['output'])
                actual = (child['name'], bound['signature'], bound['output'])
                if actual != expected:
                    raise ValueError(f'Child interface mismatch during assembly: expected {expected!r}, actual {actual!r}')
                function.body[function.body.index(old)] = expand(child, depth + 1, (*ancestors, node['name']))
            return function
        code = ast.unparse(ast.fix_missing_locations(expand(tree, 1, ()))) + '\n'
        check_source(code)
        def check_boundaries(scope, node):
            for child in node['children']:
                matches = [s for s in scope.get_children() if s.get_name() == child['name'] and s.get_type() == 'function']
                if len(matches) != 1:
                    raise ValueError('Ambiguous child scope')
                boundary = matches[0]
                if boundary.get_frees():
                    raise ValueError(f'Implicit closure dependency: {boundary.get_frees()}')
                check_boundaries(boundary, child)
        check_boundaries(symtable.symtable(code, '<assembled>', 'exec').get_children()[0], tree)
        compile(code, '<assembled>', 'exec')
        return code


def is_placeholder(function):
    body = list(function.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
        body.pop(0)
    return not body or all(isinstance(n, ast.Pass) or
        (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and n.value.value is Ellipsis) or
        (isinstance(n, ast.Raise) and isinstance(n.exc, (ast.Name, ast.Call)) and
         isinstance(n.exc.func if isinstance(n.exc, ast.Call) else n.exc, ast.Name) and
         (n.exc.func if isinstance(n.exc, ast.Call) else n.exc).id == 'NotImplementedError') for n in body)


def check_source(source):
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and (node.decorator_list or getattr(node, 'type_params', None)):
            raise ValueError('Decorators and type parameters are unsupported')
        if isinstance(node, (ast.Global, ast.Nonlocal, ast.AsyncFunctionDef, ast.ClassDef)):
            raise ValueError('Global/nonlocal state, async functions and classes are unsupported')
        if isinstance(node, ast.Name) and (node.id in FORBIDDEN or node.id.startswith('__')):
            raise ValueError(f'Unsupported identifier: {node.id}')
        if isinstance(node, ast.Attribute) and node.attr.startswith('_'):
            raise ValueError('Private attributes are unsupported')
        if isinstance(node, ast.Import) and any(n.name not in MODULES for n in node.names):
            raise ValueError('Unsupported import')
        if isinstance(node, ast.ImportFrom) and (node.level or node.module not in MODULES or any(n.name == '*' for n in node.names)):
            raise ValueError('Unsupported import')
    allowed = set(dir(builtins)) - FORBIDDEN | GLOBALS
    table = symtable.symtable(source, '<skill>', 'exec')
    def inspect(scope):
        for symbol in scope.get_symbols():
            if symbol.is_referenced() and symbol.is_global() and symbol.get_name() not in allowed:
                raise ValueError(f'Undeclared function/global: {symbol.get_name()}')
        for child in scope.get_children():
            # Helpers may capture their owner's locals. Declared skill boundaries
            # are checked separately after assembly with composition metadata.
            inspect(child)
    for child in table.get_children():
        inspect(child)
