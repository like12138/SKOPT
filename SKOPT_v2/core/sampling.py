import math
import json
from . import credit
from .library import edge_key


def softmax(scores, temperature):
    maximum = max(scores)
    weights = [math.exp(max(-745, (s - maximum) / temperature)) for s in scores]
    total = sum(weights)
    return [w / total for w in weights]


def tree_signature(tree):
    """Stable identity for one complete version-tree composition."""
    def compact(node):
        return [node['name'], node['version'], [compact(child) for child in node['children']]]
    return json.dumps(compact(tree), separators=(',', ':'))


def references(library, name, operation, rng):
    ids = library.state['names'].get(name, {}).get('versions', [])
    ordered = sorted(ids, key=lambda v: library.state['versions'][v]['evaluation_info']['best'], reverse=True)
    required = 2 if operation in ('e1', 'e2') else 1
    record = {'requested_operation': operation, 'operation': operation, 'name': name, 'ranking': ordered, 'parents': []}
    if len(ordered) < required:
        record.update(operation='fresh', reason='insufficient_versions_for_crossover' if required == 2 else 'no_reference_versions')
        return [], record
    ranks = {v: i + 1 for i, v in enumerate(ordered)}
    available = ordered[:]
    for _ in range(required):
        weights = [1 / ranks[v] for v in available]
        chosen = rng.choices(available, weights=weights, k=1)[0]
        record['parents'].append({'version': chosen, 'rank': ranks[chosen], 'probability': (1 / ranks[chosen]) / sum(weights)})
        available.remove(chosen)
    return [library.state['versions'][p['version']] for p in record['parents']], record


class Sampler:
    def __init__(self, library, rng):
        self.lib, self.rng = library, rng
        self.trace = []

    def choose(self, options, values, context):
        probabilities = softmax(values, self.lib.config['temperature'])
        index = self.rng.choices(range(len(options)), weights=probabilities, k=1)[0]
        self.trace.append({'event': 'sample', **context, 'options': options, 'scores': values, 'probabilities': probabilities, 'selected': options[index]})
        return options[index]

    def values(self, name, vid, depth, inherited):
        root = self.lib.state['root']
        if vid is None:
            return credit.virtual_values(root, self.lib.maximum_std(), depth)
        name_info = self.lib.state['names'][name]['evaluation_info']
        parent = credit.exploitation(name_info, inherited)
        return credit.node_values(self.lib.state['versions'][vid]['evaluation_info'], parent, root)

    def options(self, name, depth, ancestors):
        return self.lib.eligible(name, depth, ancestors) + [None]

    def sample(self, name=None, depth=1, ancestors=(), inherited=None, chosen='AUTO'):
        name = name or self.lib.entry
        if inherited is None:
            inherited = credit.exploitation(self.lib.state['root'])
        if chosen == 'AUTO':
            options = self.options(name, depth, ancestors)
            values = [self.values(name, v, depth, inherited) for v in options]
            scores = [b + a + self.lib.config['exploration'] * e for b, a, e in values]
            chosen = self.choose(options, scores, {'name': name, 'depth': depth, 'kind': 'node'})
        node = {'name': name, 'version': chosen, 'children': []}
        if chosen is None:
            return node
        spec = self.lib.state['versions'][chosen]
        inherited = self.values(name, chosen, depth, inherited)[2]
        children = spec['children']
        assignments = {}
        if self.lib.config['sampling'] == 'edge' and len(children) >= 2:
            pending = set(range(len(children) - 1))
            options = [self.options(c['name'], depth + 1, (*ancestors, name)) for c in children]
            while pending:
                pairs, scores = [], []
                for position in sorted(pending):
                    for left in options[position]:
                        for right in options[position + 1]:
                            if position in assignments and assignments[position] != left:
                                continue
                            if position + 1 in assignments and assignments[position + 1] != right:
                                continue
                            lv = self.values(children[position]['name'], left, depth + 1, inherited)
                            rv = self.values(children[position + 1]['name'], right, depth + 1, inherited)
                            info = self.lib.state['edges'].get(edge_key(chosen, position, left, right))
                            pairs.append([position, left, right])
                            scores.append(credit.edge_score(info, lv, rv))
                position, left, right = self.choose(pairs, scores, {'parent': chosen, 'kind': 'edge'})
                assignments[position], assignments[position + 1] = left, right
                pending.remove(position)
        for i, child in enumerate(children):
            node['children'].append(self.sample(child['name'], depth + 1, (*ancestors, name), inherited, assignments.get(i, 'AUTO')))
        return node

    def weighted_order(self, options, scores):
        """Draw every option once in Plackett-Luce order."""
        remaining = list(zip(options, scores))
        while remaining:
            probabilities = softmax([score for _, score in remaining], self.lib.config['temperature'])
            index = self.rng.choices(range(len(remaining)), weights=probabilities, k=1)[0]
            option, score = remaining.pop(index)
            yield option, score, probabilities[index]

    def _edge_assignments(self, chosen, parent_name, children, depth, ancestors, inherited, assignments=None, trace=None):
        assignments, trace = dict(assignments or {}), list(trace or [])
        pending = [position for position in range(len(children) - 1)
                   if position not in assignments or position + 1 not in assignments]
        if not pending:
            yield assignments, trace
            return
        options = [self.options(child['name'], depth + 1, (*ancestors, parent_name)) for child in children]
        pairs, scores = [], []
        for position in pending:
            for left in options[position]:
                for right in options[position + 1]:
                    if position in assignments and assignments[position] != left:
                        continue
                    if position + 1 in assignments and assignments[position + 1] != right:
                        continue
                    lv = self.values(children[position]['name'], left, depth + 1, inherited)
                    rv = self.values(children[position + 1]['name'], right, depth + 1, inherited)
                    info = self.lib.state['edges'].get(edge_key(chosen, position, left, right))
                    pairs.append([position, left, right])
                    scores.append(credit.edge_score(info, lv, rv))
        for pair, _, probability in self.weighted_order(pairs, scores):
            position, left, right = pair
            updated = dict(assignments)
            updated[position], updated[position + 1] = left, right
            event = {'event': 'sample', 'parent': chosen, 'kind': 'edge', 'options': pairs,
                     'scores': scores, 'probability': probability, 'selected': pair}
            yield from self._edge_assignments(chosen, parent_name, children, depth, ancestors, inherited,
                                              updated, trace + [event])

    def _enumerate(self, name, depth, ancestors, inherited, chosen='AUTO'):
        options = self.options(name, depth, ancestors) if chosen == 'AUTO' else [chosen]
        values = [self.values(name, option, depth, inherited) for option in options]
        scores = [base + advantage + self.lib.config['exploration'] * explore
                  for base, advantage, explore in values]
        order = self.weighted_order(options, scores) if chosen == 'AUTO' else [(chosen, scores[0], 1.0)]
        for selected, _, probability in order:
            trace = []
            if chosen == 'AUTO':
                trace.append({'event': 'sample', 'name': name, 'depth': depth, 'kind': 'node',
                              'options': options, 'scores': scores, 'probability': probability,
                              'selected': selected})
            node = {'name': name, 'version': selected, 'children': []}
            if selected is None:
                yield node, trace
                continue
            spec = self.lib.state['versions'][selected]
            child_inherited = self.values(name, selected, depth, inherited)[2]
            children = spec['children']
            assignments = [({}, [])]
            if self.lib.config['sampling'] == 'edge' and len(children) >= 2:
                assignments = self._edge_assignments(selected, name, children, depth, ancestors,
                                                     child_inherited)
            for assigned, edge_trace in assignments:
                def expand(position, built, child_trace):
                    if position == len(children):
                        yield {'name': name, 'version': selected, 'children': built}, trace + edge_trace + child_trace
                        return
                    child = children[position]
                    forced = assigned.get(position, 'AUTO')
                    for subtree, subtree_trace in self._enumerate(child['name'], depth + 1,
                                                                  (*ancestors, name), child_inherited, forced):
                        yield from expand(position + 1, built + [subtree], child_trace + subtree_trace)
                yield from expand(0, [], [])

    def sample_unique(self, forbidden):
        """Sample a tree while excluding prior pure-recombination compositions.

        Candidate choices are traversed in weighted, without-replacement order.
        A tree containing any unresolved ``None`` version remains eligible because
        its final LLM-generated algorithm is not known yet.
        """
        inherited = credit.exploitation(self.lib.state['root'])
        for tree, trace in self._enumerate(self.lib.entry, 1, (), inherited):
            if any(node['version'] is None for node in walk_tree(tree)) or tree_signature(tree) not in forbidden:
                self.trace = trace
                return tree
        raise RuntimeError('Sampling space contains no unseen candidate')


def walk_tree(tree):
    yield tree
    for child in tree['children']:
        yield from walk_tree(child)
