"""Render three editable paper figures (SVG + 300-dpi PNG).

Dependencies: matplotlib, pygments. Code examples are schematic function
templates based on skill_eg.txt, not runnable CVRP benchmark algorithms.
"""
from pathlib import Path
import os
os.environ.setdefault('MPLCONFIGDIR', str(Path(__file__).resolve().parent / '.mpl-cache'))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Circle
from matplotlib.font_manager import FontProperties
from pygments import lex
from pygments.lexers import PythonLexer
from pygments.token import Token

OUT = Path(__file__).resolve().parent
plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 15,
                     'svg.fonttype': 'none', 'axes.unicode_minus': False})
INK, MUTED, LINE = '#243449', '#64758A', '#ABB8C6'
BLUE, TEAL, PURPLE, ORANGE, GREEN = '#2865A5', '#087F83', '#7755AA', '#C48429', '#26835E'
RED = '#B56360'
PALE = {BLUE: '#EDF3FC', TEAL: '#EAF6F4', PURPLE: '#F1ECF8', ORANGE: '#FBF2E4', GREEN: '#EAF5EF'}


class Figure:
    def __init__(self, height, title):
        self.h = height
        self.fig, self.ax = plt.subplots(figsize=(20, height))
        self.fig.subplots_adjust(left=.012, right=.988, bottom=.025, top=.985)
        self.ax.set(xlim=(0, 20), ylim=(0, height))
        self.ax.axis('off')
        self.text(.20, height-.30, title, 22, weight='bold', ha='left')

    def text(self, x, y, label, size=15, color=INK, weight='normal', ha='center', **kw):
        return self.ax.text(x, y, label, fontsize=size, color=color, weight=weight,
                            ha=ha, va='center', linespacing=1.35, zorder=7, **kw)

    def box(self, x, y, w, h, label='', color=LINE, fill='white', size=15,
            weight='normal', dashed=False, background=False, radius=.10):
        p = FancyBboxPatch((x, y), w, h, boxstyle=f'round,pad=.012,rounding_size={radius}',
                          edgecolor=color, facecolor=fill, linewidth=1.25,
                          linestyle='--' if dashed else '-', zorder=0 if background else 4)
        self.ax.add_patch(p)
        if label:
            self.text(x+w/2, y+h/2, label, size, color if color != LINE else INK, weight)
        return p

    def arrow(self, points, color=LINE, width=1.5, head=True, dashed=False):
        if len(points) > 2:
            self.ax.plot([p[0] for p in points[:-1]], [p[1] for p in points[:-1]],
                         color=color, lw=width, linestyle='--' if dashed else '-', zorder=2)
        self.ax.add_patch(FancyArrowPatch(points[-2], points[-1], arrowstyle='-|>' if head else '-',
                                         color=color, lw=width, mutation_scale=14,
                                         linestyle='--' if dashed else '-',
                                         shrinkA=0, shrinkB=0, zorder=2))

    def curve(self, start, end, color=ORANGE, width=1.6, rad=.23, dashed=True, head=True):
        self.ax.add_patch(FancyArrowPatch(start, end, connectionstyle=f'arc3,rad={rad}',
                                         arrowstyle='-|>' if head else '-', mutation_scale=13,
                                         color=color, lw=width, linestyle='--' if dashed else '-',
                                         shrinkA=0, shrinkB=0, zorder=3))

    def node(self, x, y, label, color=TEAL, selected=False, virtual=False, radius=.27, faded=False):
        patch = Circle((x, y), radius, edgecolor=color if selected or virtual else LINE,
                       facecolor=PALE[color] if selected else 'white',
                       linewidth=2.6 if selected else 1.35, linestyle='--' if virtual else '-', zorder=5)
        self.ax.add_patch(patch)
        self.text(x, y, label, 15, MUTED if faded else color if selected or virtual else INK,
                  weight='bold' if selected else 'normal')

    def label_panel(self, x, y, label, color):
        self.text(x, y, label, 18, color, weight='bold', ha='left')

    def save(self, name):
        self.fig.canvas.draw()
        renderer = self.fig.canvas.get_renderer()
        bounds = self.ax.get_window_extent(renderer)
        overflow = []
        for t in self.ax.texts:
            bb = t.get_window_extent(renderer)
            if bb.x0 < bounds.x0-2 or bb.x1 > bounds.x1+2 or bb.y0 < bounds.y0-2 or bb.y1 > bounds.y1+2:
                overflow.append(t.get_text()[:80])
        if overflow:
            raise ValueError(f'{name}: text outside figure: {overflow}')
        for extension in ('svg', 'png'):
            self.fig.savefig(OUT / f'{name}.{extension}', dpi=300, facecolor='white')
        plt.close(self.fig)
        print(name)


def code_card(f, x, y, w, h, title, code, color, font=13.5, step=.245):
    f.box(x, y, w, h, fill='#FAFBFE', color='#CBD5E2', background=True)
    f.box(x, y+h-.45, w, .45, title, color=color, fill=PALE[color], size=15, weight='bold')
    f.fig.canvas.draw()
    fp = FontProperties(family='DejaVu Sans Mono', size=font)
    renderer = f.fig.canvas.get_renderer()
    advance = renderer.get_text_width_height_descent('M', fp, ismath=False)[0] * 20 / f.ax.bbox.width
    top = y+h-.70
    for index, line in enumerate(code.splitlines()):
        if '...' in line:
            f.box(x+.54, top-index*step-.115, w-.70, .23, fill='#F0ECF8', color='#F0ECF8', background=True, radius=.015)
        f.text(x+.36, top-index*step, str(index+1), 10.5, '#91A0B2', ha='right', fontfamily='DejaVu Sans Mono')
    row, column = 0, 0
    for kind, value in lex(code, PythonLexer()):
        c, style, weight = INK, 'normal', 'normal'
        if kind in Token.Keyword:
            c, weight = PURPLE, 'bold'
        elif kind in Token.Name.Function:
            c = BLUE
        elif kind in Token.Comment:
            c, style = MUTED, 'italic'
        elif kind in Token.Literal.String:
            c = GREEN
        elif kind in Token.Literal.Number:
            c = ORANGE
        elif kind in Token.Operator:
            c = '#546786'
        parts = value.split('\n')
        for i, part in enumerate(parts):
            if part and not part.isspace():
                f.text(x+.62+column*advance, top-row*step, part, font, c, weight,
                       ha='left', fontfamily='DejaVu Sans Mono', fontstyle=style, parse_math=False)
            column += len(part)
            if i < len(parts)-1:
                row, column = row+1, 0


def representation():
    f = Figure(10.7, '1   Skills: versioned Python functions with composable child slots')
    f.label_panel(.24, 9.85, '(A) Three-level skill-library graph', TEAL)
    f.label_panel(8.50, 9.85, '(B) Syntax-highlighted skill code', BLUE)
    # A name layer plus its implementation layer counts as ONE function depth.
    for y, h, label, c in [(7.15, 2.22, 'FRAMEWORK', BLUE), (4.66, 2.18, 'COMPONENT', TEAL), (1.88, 2.45, 'SUB-COMPONENT', PURPLE)]:
        f.box(.25, y, 7.78, h, fill=PALE[c], color=PALE[c], background=True)
        f.text(.52, y+h/2, label, 11.5, c, weight='bold', rotation=90)
    f.box(3.15, 8.66, 2.3, .42, 'solve_cvrp', BLUE)
    for x in (2.7, 5.65):
        f.arrow([(4.30, 8.66), (x, 8.01)], head=False)
    f.node(2.70, 7.73, '$F_1$', BLUE, True)
    f.node(5.65, 7.73, '$F_2$', BLUE)
    names = [('A: destroy', 1.85), ('B: repair', 4.35), ('C: improve', 6.77)]
    for label, x in names:
        f.box(x-.90, 6.05, 1.80, .43, label, TEAL, size=13.5)
    for parent, child in [(2.7, 1.85), (2.7, 4.35), (2.7, 6.77), (5.65, 1.85), (5.65, 6.77)]:
        f.arrow([(parent, 7.46), (child, 6.48)], width=1.1)
    for name_x, vx in [(1.85, 1.33), (1.85, 2.37), (4.35, 3.83), (4.35, 4.87), (6.77, 6.77)]:
        f.arrow([(name_x, 6.05), (vx, 5.51)], head=False, width=1.1)
    for x, label, selected in [(1.33, '$A_1$', True), (2.37, '$A_2$', False), (3.83, '$B_1$', False), (4.87, '$B_2$', False), (6.77, '$C_1$', False)]:
        f.node(x, 5.23, label, TEAL, selected)
    f.curve((1.46, 4.99), (3.68, 4.99), rad=.18)
    f.box(1.35, 3.53, 1.65, .43, 'S: score', PURPLE, size=13.5)
    f.box(4.24, 3.53, 2.50, .43, 'T: choose_visit', PURPLE, size=13.5)
    for parent, child in [(1.33, 2.175), (1.33, 5.49), (2.37, 2.175)]:
        f.arrow([(parent, 4.96), (child, 3.96)], width=1.1)
    for name_x, vx in [(2.175, 1.62), (2.175, 2.73), (5.49, 4.93), (5.49, 6.05)]:
        f.arrow([(name_x, 3.53), (vx, 2.91)], head=False, width=1.1)
    for x, label, selected in [(1.62, '$S_1$', False), (2.73, '$S_2$', True), (4.93, '$T_1$', False), (6.05, '$T_2$', False)]:
        f.node(x, 2.63, label, PURPLE, selected)
    f.curve((2.87, 2.40), (4.79, 2.40), rad=.17)
    f.text(4.3, 1.56, 'Boxes = function names     Circles = implementation versions', 12.3, MUTED)
    f.arrow([(1.25, 1.10), (1.84, 1.10)], width=1.2)
    f.text(1.98, 1.10, 'contains a child', 11.5, MUTED, ha='left')
    f.arrow([(4.13, 1.10), (4.65, 1.10)], head=False, width=1.2)
    f.text(4.78, 1.10, 'has a version', 11.5, MUTED, ha='left')
    f.curve((1.25, .73), (1.84, .73), rad=0)
    f.text(1.98, .73, 'adjacent children under the same parent version', 11.5, MUTED, ha='left')
    framework = '''def solve_cvrp(dist, demands, capacity):
    """Large-neighborhood search for CVRP."""
    def destroy(routes, dist): ...
    def repair(routes, dist, demands, capacity): ...
    def improve(routes, dist): ...
    routes = [[0, i, 0] for i in range(1, len(demands))]
    for _ in range(100):
        routes = destroy(routes, dist)
        routes = repair(routes, dist, demands, capacity)
        routes = improve(routes, dist)
    return routes'''
    component = '''def destroy(routes, dist):
    """Remove a visit selected using a score."""
    def score(prev, node, nxt, dist): ...
    def choose_visit(routes, dist, score): ...
    r, j = choose_visit(routes, dist, score)
    partial = [route[:] for route in routes]
    partial[r].pop(j)
    return partial'''
    subcomponent = '''def score(prev, node, nxt, dist):
    """Distance saved by removing a customer."""
    return dist[prev, node] + dist[node, nxt] - dist[prev, nxt]'''
    code_card(f, 8.50, 6.00, 11.24, 3.38, '$F_1$   |   Framework template', framework, BLUE, font=13.5)
    code_card(f, 8.50, 3.04, 11.24, 2.73, '$A_1$   |   Component template', component, TEAL, font=13.5)
    code_card(f, 8.50, 1.22, 11.24, 1.59, '$S_2$   |   Leaf implementation', subcomponent, PURPLE, font=13.5)
    f.text(14.12, .82, 'Highlighted “...” bodies are child slots; version IDs stay outside the code.', 12.2, MUTED)
    f.text(10, .28, 'Skill = (name, version, description, code, max_depth, evaluation_info)', 15, INK)
    f.save('fig1_skill_representation')


def sampling_graph(f, ox, edge_mode=False):
    # Both panels condition on F1 and expose exactly the same available graph.
    f.box(ox+.1, 3.07, 9.56, 4.90, fill='#F8FAFC', color='#E0E6ED', background=True)
    f.box(ox+3.25, 7.29, 2.36, .39, 'solve_cvrp', BLUE, size=14)
    for x in (2.72, 5.07, 7.47):
        f.arrow([(ox+4.43, 7.29), (ox+x, 6.82)], head=False, width=1.1)
    for x, label, chosen, virtual in [(2.72, '$F_1$', True, False), (5.07, '$F_2$', False, False), (7.47, '$F_{+}$', False, True)]:
        f.node(ox+x, 6.54, label, BLUE if not virtual else PURPLE, chosen, virtual)
    for parent, child in [(2.72, 1.96), (2.72, 4.82), (2.72, 7.68), (5.07, 1.96), (5.07, 7.68)]:
        f.arrow([(ox+parent, 6.27), (ox+child, 5.84)], width=1.0)
    for x, label in [(1.96, 'A: destroy'), (4.82, 'B: repair'), (7.68, 'C: improve')]:
        f.box(ox+x-.85, 5.41, 1.70, .43, label, TEAL, size=13)
    selected = {'A2', 'B1', 'C+'} if edge_mode else {'A2', 'B+', 'C1'}
    locations = {}
    for group, x in [('A', 1.96), ('B', 4.82), ('C', 7.68)]:
        for offset, subscript in [(-.85, '1'), (0, '2'), (.85, '+')]:
            vx = ox+x+offset
            key = group+subscript
            locations[key] = (vx, 4.74)
            f.arrow([(ox+x, 5.41), (vx, 5.02)], head=False, width=1.0)
            f.node(vx, 4.74, f'${group}_{{{subscript}}}$', PURPLE if subscript == '+' else TEAL,
                   key in selected, subscript == '+')
    if edge_mode:
        a, b, c = locations['A2'], locations['B1'], locations['C+']
        f.curve((a[0]+.10, a[1]-.24), (b[0]-.10, b[1]-.24), width=2.6, rad=.24)
        f.curve((b[0]+.10, b[1]-.24), (c[0]-.10, c[1]-.24), width=2.6, rad=.23)
        bad_b, bad_c = locations['B2'], locations['C1']
        f.curve((bad_b[0]+.10, bad_b[1]+.05), (bad_c[0]-.10, bad_c[1]+.05), RED, width=1.3, rad=-.40)
        f.text((bad_b[0]+bad_c[0])/2, 5.15, '×', 16, RED)
        f.text(ox+2.43, 3.94, '1: select A₂ → B₁', 12.5, ORANGE)
        f.text(ox+6.83, 3.78, '2: select B₁ → C₊', 12.5, ORANGE)
        f.text(ox+4.85, 3.31, 'Mask B₂ / B₊ edges once B₁ is fixed.', 13, MUTED)
    else:
        for key in ('A2', 'B+', 'C1'):
            x, y = locations[key]
            f.arrow([(x, y-.29), (x, 3.98)], TEAL if key != 'B+' else PURPLE, width=1.8)
        f.text(ox+4.85, 3.61, 'Draw one version for each component name.', 14, MUTED)
        f.text(ox+4.85, 3.28, 'A₂ selected      B₊ selected      C₁ selected', 13, TEAL)


def sampling():
    f = Figure(9.65, '2   Sampling new algorithms from the skill-library graph')
    f.label_panel(.27, 8.83, '(A) Node sampling', BLUE)
    f.label_panel(10.34, 8.83, '(B) Adjacent-edge sampling', ORANGE)
    f.text(10, 8.40, 'Select a framework version first; its child slots define the component sequence. Here both panels select F₁.', 14, MUTED)
    sampling_graph(f, 0)
    sampling_graph(f, 10.06, edge_mode=True)
    f.box(.24, 1.00, 9.36, 1.76, fill=PALE[BLUE], color='#CBD9EB', background=True)
    f.box(10.30, 1.00, 9.36, 1.76, fill=PALE[ORANGE], color='#E8D5B6', background=True)
    f.text(4.92, 2.36, r'$p(v\mid name)=\mathrm{softmax}(best_v+mean_v+C\,E_v)$', 17, BLUE)
    f.text(14.98, 2.36, r'$p(e)=\mathrm{softmax}(best_e+mean_e)$', 17, ORANGE)
    f.text(4.92, 1.86, 'SAMPLED ALGORITHM', 11.5, BLUE, weight='bold')
    f.text(14.98, 1.86, 'SAMPLED ALGORITHM', 11.5, ORANGE, weight='bold')
    f.text(4.92, 1.41, r'$F_1\,[A_2,\;B_{new},\;C_1]$', 22, BLUE)
    f.text(14.98, 1.41, r'$F_1\,[A_2,\;B_1,\;C_{new}]$', 22, ORANGE)
    f.node(.62, .49, '+', PURPLE, virtual=True, radius=.17)
    f.text(.95, .49, 'virtual version: generate a new implementation', 12.3, MUTED, ha='left')
    f.node(7.40, .49, '', TEAL, selected=True, radius=.17)
    f.text(7.73, .49, 'sampled version', 12.3, MUTED, ha='left')
    f.curve((10.91, .49), (11.54, .49), width=2.0, rad=0)
    f.text(11.77, .49, 'selected adjacent edge', 12.3, MUTED, ha='left')
    f.text(16.34, .49, '×', 18, RED)
    f.text(16.63, .49, 'masked conflict', 12.3, MUTED, ha='left')
    f.save('fig2_graph_sampling')


def composition(f, x, y, versions, virtual=False, small=False):
    # Centered at x; the complete mini-tree spans 3.3 units.
    f.node(x, y, '$F_1$', BLUE, selected=True, radius=.26)
    for offset, version in zip((-1.15, 0, 1.15), versions):
        f.arrow([(x, y-.27), (x+offset, y-.74)], width=1.2)
        is_new = '+' in version or version == 'B_3'
        f.node(x+offset, y-1.02, '$'+version+'$', PURPLE if is_new else TEAL,
               selected=True, virtual='+' in version, radius=.25)


def filling():
    f = Figure(9.50, '3   Filling sampled algorithms: preserve bindings, resolve newly introduced calls')
    f.label_panel(.28, 8.69, '(A) No new skill version: direct assembly', TEAL)
    f.label_panel(.28, 4.80, '(B) A new skill version: additional library calls need binding', PURPLE)
    for y, h in [(5.27, 3.02), (.91, 3.49)]:
        f.box(.24, y, 19.45, h, fill='#FAFBFD', color='#E0E6ED', background=True)
    # A: sampled variants are not replaced by globally best variants.
    f.text(2.25, 7.90, 'Sampled composition', 15, weight='bold')
    composition(f, 2.25, 7.35, ['A_2', 'B_1', 'C_1'])
    f.arrow([(4.0, 6.50), (5.09, 6.50)], TEAL, width=2)
    f.box(5.12, 5.67, 7.65, 1.75, fill=PALE[TEAL], color='#B6D8D3', background=True)
    f.text(8.945, 7.11, 'Fill each slot with its sampled implementation', 15, TEAL, weight='bold')
    for xx, label in [(5.49, 'destroy → A₂'), (7.94, 'repair → B₁'), (10.39, 'improve → C₁')]:
        f.box(xx, 6.30, 2.00, .43, label, TEAL, size=12.8)
    f.text(8.945, 5.95, 'No LLM call; no re-selection of sampled versions.', 13, MUTED)
    f.arrow([(12.81, 6.50), (13.95, 6.50)], TEAL, width=2)
    f.box(14.00, 5.67, 5.11, 1.75, fill=PALE[GREEN], color='#BAD9C7', background=True)
    f.text(16.555, 7.10, 'Executable algorithm', 16, GREEN, weight='bold')
    f.text(16.555, 6.57, r'$F_1\,[A_2,\;B_1,\;C_1]$', 23, GREEN)
    f.text(16.555, 6.03, 'All sampled bindings are preserved.', 12.5, MUTED)
    # B: B+ is realized as B3. Its newly introduced D/E roles are not sampled A/C.
    f.text(2.25, 4.01, 'Sampled composition', 15, weight='bold')
    composition(f, 2.25, 3.43, ['A_2', 'B_{+}', 'C_1'])
    f.text(2.25, 1.80, 'Keep A₂ and C₁ fixed.', 13, TEAL)
    f.arrow([(4.0, 2.53), (4.56, 2.53)], PURPLE, width=1.9)
    f.box(4.61, 1.53, 4.15, 2.40, fill=PALE[PURPLE], color='#CBBADD', background=True)
    f.text(6.685, 3.57, 'New repair version B₃', 15, PURPLE, weight='bold')
    f.text(6.685, 3.19, 'B₊ is replaced by B₃.', 12.8, MUTED)
    f.box(4.91, 2.48, 3.55, .42, 'D: insertion_cost(…)', PURPLE, size=13)
    f.box(4.91, 1.92, 3.55, .42, 'E: select_position(…)', PURPLE, size=13)
    f.text(6.685, 1.14, 'B₃ introduces calls to D and E.', 12.5, PURPLE)
    f.arrow([(8.79, 2.53), (9.43, 2.53)], PURPLE, width=1.8)
    f.box(9.47, 1.53, 4.46, 2.40, fill='#F4F0FA', color='#CBBADD', background=True)
    f.text(11.70, 3.57, 'Additional library functions', 14, PURPLE, weight='bold')
    f.text(11.70, 3.20, 'Not selected during graph sampling', 11.4, MUTED)
    f.text(9.82, 2.69, 'D', 15, PURPLE)
    for x, label, best in [(10.63, '$D_1$', False), (11.70, '$D_2$', True), (12.77, '$D_3$', False)]:
        f.node(x, 2.69, label, PURPLE, best, radius=.23)
    f.text(9.82, 2.00, 'E', 15, PURPLE)
    for x, label, best in [(10.63, '$E_1$', True), (11.70, '$E_2$', False), (12.77, '$E_3$', False)]:
        f.node(x, 2.00, label, PURPLE, best, radius=.23)
    f.text(11.70, 1.13, 'Bind best compatible versions: D₂, E₁.', 12.0, PURPLE)
    f.arrow([(13.95, 2.53), (14.57, 2.53)], PURPLE, width=1.8)
    f.box(14.61, 1.17, 4.60, 2.76, fill=PALE[GREEN], color='#BAD9C7', background=True)
    f.text(16.91, 3.58, 'Filled executable algorithm', 14.3, GREEN, weight='bold')
    f.node(16.91, 3.00, '$F_1$', BLUE, True, radius=.23)
    for x, label, c in [(15.75, '$A_2$', TEAL), (16.91, '$B_3$', PURPLE), (18.07, '$C_1$', TEAL)]:
        f.arrow([(16.91, 2.77), (x, 2.51)], width=1.2)
        f.node(x, 2.27, label, c, True, radius=.23)
    for x, label in [(16.37, '$D_2$'), (17.45, '$E_1$')]:
        f.arrow([(16.91, 2.04), (x, 1.78)], PURPLE, width=1.3)
        f.node(x, 1.54, label, PURPLE, True, radius=.23)
    f.text(10, .42, 'Sampled bindings stay fixed. Only extra calls introduced by the new version are bound to best compatible library implementations.', 13.3, MUTED)
    f.save('fig3_algorithm_filling')


if __name__ == '__main__':
    representation()
    sampling()
    filling()
