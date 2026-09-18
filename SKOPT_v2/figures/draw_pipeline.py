"""Editable publication figure. Run with Python + matplotlib; no LLM required."""
from pathlib import Path
import os
os.environ.setdefault('MPLCONFIGDIR', str(Path(__file__).resolve().parent / '.mpl-cache'))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Circle

OUT = Path(__file__).resolve().parent
plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 15,
                     'svg.fonttype': 'none', 'axes.unicode_minus': False})
fig, ax = plt.subplots(figsize=(19.2, 8.7))
fig.subplots_adjust(left=.012, right=.988, bottom=.02, top=.99)
ax.set(xlim=(0, 19), ylim=(0, 8.55))
ax.axis('off')

INK = '#243449'
MUTED = '#58697A'
LINE = '#9AA9B7'
BLUE = '#2865A5'
TEAL = '#087F83'
PURPLE = '#7755AA'
GREEN = '#26835E'
ORANGE = '#C48429'
RED = '#B95B56'


def text(x, y, label, size=15, color=INK, weight='normal', ha='center', va='center', **kw):
    return ax.text(x, y, label, fontsize=size, color=color, weight=weight,
                   ha=ha, va=va, linespacing=1.4, zorder=6, **kw)


def box(x, y, w, h, label='', fill='white', edge=LINE, size=15, color=INK,
        weight='normal', radius=.10, lw=1.1, linestyle='solid'):
    patch = FancyBboxPatch((x, y), w, h, boxstyle=f'round,pad=0.012,rounding_size={radius}',
                          facecolor=fill, edgecolor=edge, linewidth=lw,
                          linestyle=linestyle, zorder=3)
    ax.add_patch(patch)
    if label:
        text(x+w/2, y+h/2, label, size, color, weight)
    return patch


def arrow(points, color=LINE, lw=1.6, dashed=False, head=True):
    if len(points) > 2:
        ax.plot([p[0] for p in points[:-1]], [p[1] for p in points[:-1]],
                color=color, lw=lw, linestyle='--' if dashed else '-', zorder=2)
    ax.add_patch(FancyArrowPatch(points[-2], points[-1], arrowstyle='-|>' if head else '-',
                                mutation_scale=13, linewidth=lw, color=color,
                                linestyle='--' if dashed else '-', zorder=2,
                                shrinkA=0, shrinkB=0))


def node(x, y, label, virtual=False, selected=False):
    circle = Circle((x, y), .205, facecolor='#E7F4F2' if selected else 'white',
                    edgecolor=TEAL if selected else LINE, linewidth=1.6,
                    linestyle='--' if virtual else '-', zorder=4)
    ax.add_patch(circle)
    text(x, y, label, size=13.5, color=TEAL if selected else INK)


def panel(x, width, label, color, fill):
    box(x, 2.40, width, 4.20, fill=fill, edge='#D9E1E8', radius=.14).set_zorder(0)
    ax.plot([x+.18, x+width-.18], [6.00, 6.00], color=color, lw=1.7, zorder=4)
    text(x+.20, 6.30, label, size=18, color=color, weight='bold', ha='left')


# Bootstrap is a distinct one-time stage; the feedback lane enters only the library.
text(.22, 8.22, 'SKOPT', size=25, weight='bold', ha='left')
text(2.0, 8.22, 'LLM-driven algorithm design with a compositional skill library', size=19, ha='left')
box(.22, 6.95, 18.50, .88, fill='#F1F5FA', edge='#D9E1E8', radius=.12).set_zorder(0)
text(.44, 7.39, 'BOOTSTRAP', 15, BLUE, 'bold', ha='left')
box(2.29, 7.10, 3.10, .57, 'Problem + entry interface', edge='#BCCDE0', size=15)
box(5.85, 7.10, 3.27, .57, 'LLM: complete algorithm', edge='#BCCDE0', size=15)
box(9.59, 7.10, 3.22, .57, 'Split into reusable skills', edge='#BCCDE0', size=15)
box(13.29, 7.10, 4.99, .57, 'Validate; retain 10 feasible algorithms', edge='#BCCDE0', size=15)
for a, b in [(5.39, 5.85), (9.12, 9.59), (12.81, 13.29)]:
    arrow([(a, 7.385), (b, 7.385)], BLUE)
# A thin labeled bootstrapping connection terminates at the library header.
arrow([(18.28, 7.385), (18.87, 7.385), (18.87, 6.77), (2.28, 6.77), (2.28, 6.60)], BLUE, 1.1)

panel(.22, 4.13, '(a) Skill library', TEAL, '#F3F9F8')
panel(4.81, 4.13, '(b) Graph sampling', BLUE, '#F3F7FC')
panel(9.40, 4.13, '(c) Candidate construction', PURPLE, '#F8F5FB')
panel(13.99, 4.73, '(d) Dataset evaluation', GREEN, '#F4F9F5')

# Library: name rectangles, implementation circles, and local combination edges.
box(1.20, 5.44, 2.08, .38, 'solve_cvrp', edge=TEAL, size=15)
for x in (1.42, 3.04):
    arrow([(2.24, 5.44), (x, 5.11)], LINE, 1.1, head=False)
node(1.42, 4.91, '$F_1$', selected=True)
node(3.04, 4.91, '$F_2$')
for a, b in [(1.42, 1.0), (1.42, 2.35), (3.04, 2.35), (3.04, 3.59)]:
    arrow([(a, 4.705), (b, 4.37)], LINE, 1.2)
for x, label in [(1.0, 'A'), (2.35, 'B'), (3.59, 'C')]:
    box(x-.29, 4.00, .58, .37, label, edge=TEAL, size=15)
for a, b in [(1.0, .69), (1.0, 1.35), (2.35, 2.20), (2.35, 2.85), (3.59, 3.62)]:
    arrow([(a, 4.0), (b, 3.70)], LINE, 1.1, head=False)
for x, label, selected, virtual in [(.69, '$A_1$', True, False), (1.35, '$A_2$', False, False),
                                    (2.20, '$B_1$', True, False), (2.85, '+', False, True),
                                    (3.62, '$C_1$', False, False)]:
    node(x, 3.49, label, virtual, selected)
# Combination edge is visually distinct from hierarchical dependencies.
ax.add_patch(FancyArrowPatch((.78, 3.31), (2.11, 3.31), connectionstyle='arc3,rad=.32',
                            arrowstyle='-', color=ORANGE, lw=1.7, linestyle='--', zorder=5))
text(2.85, 3.08, 'new version', 11.5, MUTED)
text(2.27, 2.71, 'Recursive subcomponents · depth ≤ 3', 13, MUTED)

# Sampling distinguishes node exploration from one-hop compatibility credit.
box(5.10, 4.93, 3.55, .84, fill='white', edge='#C4D4E7')
text(6.875, 5.50, 'Node sampling', 16, BLUE, 'bold')
text(6.875, 5.17, r'$s_v = best + mean + C\,E$', 16)
text(6.875, 4.825, 'OR', 9.5, MUTED)
box(5.10, 3.88, 3.55, .84, fill='white', edge='#C4D4E7')
text(6.875, 4.45, 'Adjacent-edge sampling', 15.5, BLUE, 'bold')
text(6.875, 4.12, r'$s_e = best + mean$', 16)
text(6.875, 3.58, 'Softmax · mask conflicting edges', 13, MUTED)
box(5.10, 2.73, 3.55, .61, 'Sampled version composition', fill='#E6EFF9', edge='#B5CBE3', size=14.5)

# Candidate realization: two explicitly colored routes converge to assembly.
box(9.69, 5.02, 3.55, .75, fill='#E8F3F3', edge='#ABD0CE')
text(11.465, 5.51, 'Existing versions only', 15.5, TEAL, 'bold')
text(11.465, 5.21, 'Pure recombination · no LLM call', 12.8, MUTED)
box(9.69, 3.68, 3.55, 1.10, fill='#EEE7F6', edge='#CDBCDD')
text(11.465, 4.53, 'Virtual version → LLM synthesis', 13, PURPLE, 'bold')
text(11.465, 4.18, r'e1 / e2 / m1 / m2     $P(parent)\propto 1/rank$', 11.8)
text(11.465, 3.88, 'Crossover unavailable → fresh generation', 11.5, MUTED)
box(9.69, 2.73, 3.55, .66, fill='white', edge='#CDBCDD')
text(11.465, 3.16, 'Check & assemble', 15.5, PURPLE, 'bold')
text(11.465, 2.87, 'New library calls → best compatible version', 11.2, MUTED)
arrow([(11.465, 3.68), (11.465, 3.39)], PURPLE)
arrow([(13.24, 5.39), (13.38, 5.39), (13.38, 3.22), (13.24, 3.22)], TEAL, 1.4)

# Evaluation reports a dataset mean and permits admission only on full feasibility.
box(14.28, 4.93, 4.15, .84, fill='white', edge='#BFD8C8')
text(16.355, 5.50, 'Evaluate the full validation set', 15, GREEN, 'bold')
text(16.355, 5.17, '120 s total · plain / anytime', 14, MUTED)
box(14.28, 3.83, 4.15, .85, fill='white', edge='#BFD8C8')
text(16.355, 4.42, 'All instances feasible?', 16, weight='bold')
text(16.355, 4.08, 'fitness = − mean route length', 15)
arrow([(16.355, 4.93), (16.355, 4.68)], GREEN)
box(14.28, 2.73, 1.96, .70, 'PASS\nAdmit & assign credit', fill='#E2F1E7', edge='#A8CDB7', size=12.3, color=GREEN)
box(16.48, 2.73, 1.95, .70, 'FAIL\nDiscard; no credit', fill='#FAEBE9', edge='#DDB7B3', size=12.3, color=RED)
arrow([(15.25, 3.83), (15.25, 3.43)], GREEN)
arrow([(17.46, 3.83), (17.46, 3.43)], RED)

# Explicit branches from the sampled composition, followed by shared assembly.
arrow([(4.35, 5.50), (4.81, 5.50)], INK, 1.9)
arrow([(8.65, 3.035), (9.15, 3.035), (9.15, 5.39), (9.69, 5.39)], TEAL, 1.5)
arrow([(9.15, 4.23), (9.69, 4.23)], PURPLE, 1.5)
arrow([(13.24, 2.90), (13.76, 2.90), (13.76, 5.35), (14.28, 5.35)], INK, 1.6)

# Feedback loop and experiment-wide control layer are separated spatially.
arrow([(15.25, 2.73), (15.25, 1.95), (2.28, 1.95), (2.28, 2.40)], GREEN, 2.1)
box(5.07, 1.73, 7.80, .44, 'Successful evaluations update node / edge statistics and the library',
    fill='white', edge='white', color=GREEN, size=14.3, lw=0)

text(.35, 1.32, 'Library key:', size=12.5, color=MUTED, ha='left')
box(1.86, 1.18, .26, .27, fill='white', edge=TEAL, radius=.035)
text(2.24, 1.32, 'skill name', size=12.5, ha='left')
ax.add_patch(Circle((4.04, 1.32), .125, facecolor='white', edgecolor=LINE, lw=1.3))
text(4.26, 1.32, 'implementation', size=12.5, ha='left')
ax.add_patch(Circle((6.58, 1.32), .125, facecolor='white', edgecolor=LINE, lw=1.3, linestyle='--'))
text(6.58, 1.32, '+', size=10)
text(6.80, 1.32, 'virtual version', size=12.5, ha='left')
ax.plot([9.1, 9.64], [1.32, 1.32], color=ORANGE, lw=1.7, linestyle='--')
text(9.80, 1.32, 'adjacent-component interaction', size=12.5, ha='left')
text(18.47, 1.32, 'E: exploration term', size=12.5, color=MUTED, ha='right')

box(.22, .27, 18.50, .66, fill='#F2F4F7', edge='#D9E1E8', radius=.10)
text(.48, .60, 'EXPERIMENT CONTROLLER', size=13, weight='bold', ha='left')
text(5.24, .60, 'Soft budgets: 2 h / 30 dataset evaluations / 10M tokens', size=14, ha='left')
text(18.44, .60, 'Logging · checkpoint / resume · endpoint retry', size=12.7, color=MUTED, ha='right')

for suffix in ('svg', 'png'):
    fig.savefig(OUT / ('skopt_pipeline.' + suffix), dpi=300, facecolor='white')
plt.close(fig)
print(OUT / 'skopt_pipeline.svg')
print(OUT / 'skopt_pipeline.png')
