"""Select external templates and bind structured data, without inline instructions."""
import json
from pathlib import Path
from string import Template

ROOT = Path(__file__).resolve().parents[1] / 'prompt'


OPERATORS = {'fresh': 0, 'e1': 2, 'e2': 2, 'm1': 1, 'm2': 1}


def template_files():
    return sorted(ROOT.rglob('*.txt'))


def source(name):
    path = (ROOT / name).resolve()
    if ROOT.resolve() not in path.parents or path.suffix != '.txt':
        raise ValueError(f'Invalid template path: {name}')
    return path.read_text(encoding='utf-8')


def render(name, **values):
    return Template(source(name)).substitute(values)


def entry_description(task_name):
    # The opening paragraph is the task's short entry contract, not a code literal.
    return source(f'tasks/{task_name}/description.txt').strip().split('\n\n', 1)[0].replace('\n', ' ')


def request(phase, context, task, config, instance_count, *, repair=False):
    if phase not in ('initialize', 'split', 'implement'):
        raise ValueError(f'Unknown prompt phase: {phase}')
    if config['runtime'] not in ('plain', 'anytime') or instance_count <= 0:
        raise ValueError('Invalid prompt runtime or instance count')
    templates, operations = [], []
    def load(name, **values):
        if name not in templates:
            templates.append(name)
        return render(name, **values).strip()
    def encode(value):
        return json.dumps(value, ensure_ascii=False, indent=2)

    problem = '\n\n'.join((
        load(f'tasks/{config["task"]}/description.txt'),
        load(f'tasks/{config["task"]}/{config["runtime"]}.txt',
             signature=task.signature(config['runtime']),
             returns=task.return_expression(config['runtime']),
             seconds=config['evaluation_seconds'] / instance_count,
             instance_count=instance_count, evaluation_seconds=config['evaluation_seconds'])))
    environment = load('common/execution_environment.txt')
    data = dict(context)
    references = data.pop('reference_sets', [])
    previous = data.pop('previous_response', None)
    error = data.pop('error', '')
    repair_text = load('common/repair.txt', error=error, previous_response=previous) if repair else ''
    values = dict(problem=problem, execution_environment=environment,
                  context=encode(data), repair=repair_text)
    if phase == 'initialize':
        template = 'operators/initialize.txt'
        operations.append({'name': task.entry, 'operation': 'initialize', 'template': template})
    elif phase == 'split':
        template = 'common/splitter.txt'
        solver = data['solver']
        catalog = data['library']
        values.update(
            description=solver['description'],
            code=solver['code'],
            skill_lib_summary='\n'.join(
                f'{row["name"]} | {row["signature"]} | {row["output"]} | {row["description"]}'
                for row in catalog) or '(empty)',
            remaining_name_budget=data['remaining_names'])
    else:
        template = 'common/implementer.txt'
        targets = [t['name'] for t in data['targets']]
        names = [r['name'] for r in references]
        if not targets or len(set(targets)) != len(targets) or len(set(names)) != len(names) or set(targets) != set(names):
            raise ValueError('Each implementation target needs exactly one operation assignment')
        assigned = {r['name']: r for r in references}
        instructions = []
        for name in targets:
            reference = assigned[name]
            operation = reference['operation']
            if operation not in OPERATORS:
                raise ValueError(f'Unknown implementation operator: {operation}')
            parents = reference['references']
            if len(parents) != OPERATORS[operation]:
                raise ValueError(f'Wrong reference count for operator {operation}')
            operator_template = f'operators/{operation}.txt'
            instructions.append(load(operator_template, target=name, references=encode(parents)))
            operations.append({'name': name, 'operation': operation, 'template': operator_template})
        values['operation_instructions'] = '\n\n'.join(instructions)
    prompt = load(template, **values) + '\n'
    return {'prompt': prompt, 'prompt_metadata': {
        'layout': 'scoped-v2', 'phase': phase, 'task': config['task'],
        'runtime': config['runtime'], 'repair': bool(repair),
        'templates': templates, 'operators': operations}}
