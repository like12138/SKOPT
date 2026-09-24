"""JSON-serializable immutable versions; successful candidates commit atomically."""
import copy
import hashlib
import json
from . import credit


def version_id(spec):
    payload = json.dumps({k: spec[k] for k in ('name', 'signature', 'output', 'description', 'code', 'children')}, sort_keys=True)
    return spec['name'] + '@' + hashlib.sha256(payload.encode()).hexdigest()[:20]


def edge_key(parent, position, left, right):
    return json.dumps([parent, position, left, right], separators=(',', ':'))


class Library:
    def __init__(self, config, state=None):
        self.config = config
        from ..tasks import get_task
        self.entry = get_task(config['task']).entry
        self.state = state if state is not None else {'root': credit.empty(), 'names': {}, 'versions': {}, 'edges': {}}

    def validate_additions(self, specs):
        names = copy.deepcopy(self.state['names'])
        adjacency = {name: set() for name in names}
        for spec in list(self.state['versions'].values()) + list(specs):
            name = spec['name']
            contract = (spec['signature'], spec['output'])
            if name in names and (names[name]['signature'], names[name]['output']) != contract:
                raise ValueError(f'Interface mismatch for {name}')
            names.setdefault(name, {'signature': spec['signature'], 'output': spec['output']})
            adjacency.setdefault(name, set()).update(c['name'] for c in spec['children'])
            for child in spec['children']:
                child_contract = (child['signature'], child['output'])
                if child['name'] in names and (names[child['name']]['signature'], names[child['name']]['output']) != child_contract:
                    raise ValueError(f'Child interface mismatch for {child["name"]}')
                names.setdefault(child['name'], {'signature': child['signature'], 'output': child['output']})
        if len(set(names) - {self.entry}) > self.config['max_names']:
            raise ValueError('Skill name capacity exceeded')
        visiting, done = set(), set()
        def visit(name):
            if name in visiting:
                raise ValueError('Cyclic skill dependency')
            if name in done:
                return
            visiting.add(name)
            for child in adjacency.get(name, ()):
                visit(child)
            visiting.remove(name)
            done.add(name)
        for name in names:
            visit(name)

    def commit(self, specs, tree, fitness):
        self.validate_additions(specs)
        staged = copy.deepcopy(self.state)
        used_names, used_versions, used_edges = set(), set(), set()
        def walk(node):
            used_names.add(node['name'])
            used_versions.add(node['version'])
            for index, (left, right) in enumerate(zip(node['children'], node['children'][1:])):
                used_edges.add(edge_key(node['version'], index, left['version'], right['version']))
            for child in node['children']:
                walk(child)
        walk(tree)
        for spec in specs:
            vid = version_id(spec)
            if vid not in used_versions:
                continue
            if vid not in staged['versions']:
                name = spec['name']
                staged['names'].setdefault(name, {'signature': spec['signature'], 'output': spec['output'],
                                                   'description': spec['description'], 'versions': [],
                                                   'evaluation_info': credit.empty()})
                staged['versions'][vid] = {**copy.deepcopy(spec), 'id': vid, 'version': len(staged['names'][name]['versions']) + 1, 'evaluation_info': credit.empty()}
                staged['names'][name]['versions'].append(vid)
        if not used_versions <= staged['versions'].keys():
            raise ValueError('Composition has missing versions')
        credit.update(staged['root'], fitness)
        for name in used_names:
            credit.update(staged['names'][name]['evaluation_info'], fitness)
        for vid in used_versions:
            credit.update(staged['versions'][vid]['evaluation_info'], fitness)
        for key in used_edges:
            credit.update(staged['edges'].setdefault(key, credit.empty()), fitness)
        staged['root']['exploitation'] = credit.exploitation(staged['root'])
        def annotate(node, inherited):
            name_info = staged['names'][node['name']]['evaluation_info']
            name_info['exploitation'] = credit.exploitation(name_info, inherited)
            version = staged['versions'][node['version']]
            info = version['evaluation_info']
            info['exploitation'] = credit.exploitation(info, name_info['exploitation'])
            height = 1 + max((annotate(c, info['exploitation']) for c in node['children']), default=0)
            version['max_depth'] = max(version.get('max_depth', 1), height)
            return height
        annotate(tree, staged['root']['exploitation'])
        for key in used_edges:
            _, _, left, right = json.loads(key)
            inherited = (staged['versions'][left]['evaluation_info']['exploitation'] + staged['versions'][right]['evaluation_info']['exploitation']) / 2
            staged['edges'][key]['exploitation'] = credit.exploitation(staged['edges'][key], inherited)
        added = len(staged['versions']) - len(self.state['versions'])
        self.state.clear()
        self.state.update(staged)
        return added

    def maximum_std(self):
        infos = [self.state['root']] + [n['evaluation_info'] for n in self.state['names'].values()] + [v['evaluation_info'] for v in self.state['versions'].values()]
        return max((credit.std(i) or 0.0 for i in infos), default=0.0)

    def catalog(self):
        return [{'name': name, 'signature': row['signature'], 'output': row['output'],
                 'description': row['description'],
                 'best_fitness': row['evaluation_info']['best']}
                for name, row in self.state['names'].items()]

    def eligible(self, name, depth, ancestors=()):
        if name in ancestors or depth > self.config['max_depth']:
            return []
        result = []
        for vid in self.state['names'].get(name, {}).get('versions', []):
            spec = self.state['versions'][vid]
            if spec['children'] and depth >= self.config['max_depth']:
                continue
            if all(self.eligible(c['name'], depth + 1, (*ancestors, name)) for c in spec['children']):
                result.append(vid)
        return result

    def best_tree(self, name, depth, ancestors=(), trace=None):
        options = self.eligible(name, depth, ancestors)
        if not options:
            raise ValueError(f'No compatible existing version for {name} at depth {depth}')
        vid = max(options, key=lambda v: self.state['versions'][v]['evaluation_info']['best'])
        if trace is not None:
            trace.append({'event': 'best_binding', 'name': name, 'version': vid, 'depth': depth})
        return {'name': name, 'version': vid, 'children': [self.best_tree(c['name'], depth + 1, (*ancestors, name), trace) for c in self.state['versions'][vid]['children']]}
