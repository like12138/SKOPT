"""Finite successful dataset rewards; sample standard deviation via Welford."""
import math


def empty():
    return {'best': None, 'average': 0.0, 'm2': 0.0, 'n': 0, 'exploitation': 0.0}


def update(info, fitness):
    if not math.isfinite(fitness):
        raise ValueError('Credit requires finite successful fitness')
    info['n'] += 1
    delta = fitness - info['average']
    info['average'] += delta / info['n']
    info['m2'] += delta * (fitness - info['average'])
    info['best'] = fitness if info['best'] is None else max(info['best'], fitness)


def std(info):
    return math.sqrt(max(0, info['m2']) / (info['n'] - 1)) if info['n'] >= 2 else None


def exploitation(info, inherited=0.0):
    value = std(info)
    return inherited if value is None else value


def node_values(info, inherited, root):
    if not info['n']:
        return root['average'], root['average'], inherited
    return info['best'], info['average'], exploitation(info, inherited)


def virtual_values(root, maximum_std, depth):
    return root['average'], root['average'], maximum_std * depth


def edge_score(info, left, right):
    if info and info['n']:
        return info['best'] + info['average']
    return (left[0] + right[0] + left[1] + right[1]) / 2
