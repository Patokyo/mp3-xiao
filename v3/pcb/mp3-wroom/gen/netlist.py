"""Extract a net list from a KiCad schematic (wires + labels + pins, union-find)."""
import sys
from collections import defaultdict
import sexpr as S


def pin_points(sym_node, lib_syms, ox, oy, rot, mirror):
    lib_id = str(S.find(sym_node, 'lib_id')[1])
    name = lib_id.split(':', 1)[1] if ':' in lib_id else lib_id
    if name not in lib_syms:
        return []
    unit = int(S.val(sym_node, 'unit', 1))
    pts = []
    for p in S.pin_list(lib_syms, name, unit):
        px, py = p['x'], p['y']
        if mirror == 'y':
            px = -px
        elif mirror == 'x':
            py = -py
        import math
        c = round(math.cos(math.radians(rot)))
        s = round(math.sin(math.radians(rot)))
        sx = ox + px * c + py * s
        sy = oy + px * s - py * c
        pts.append((round(sx, 3), round(sy, 3), p))
    return pts


class UF:
    def __init__(self):
        self.p = {}

    def find(self, a):
        self.p.setdefault(a, a)
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def on_segment(pt, a, b):
    (x, y), (x1, y1), (x2, y2) = pt, a, b
    if abs((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)) > 1e-6:
        return False
    return min(x1, x2) - 1e-6 <= x <= max(x1, x2) + 1e-6 and \
        min(y1, y2) - 1e-6 <= y <= max(y1, y2) + 1e-6


def main(path):
    sch = S.load(path)
    lib_syms = {}
    for s in S.findall(S.find(sch, 'lib_symbols'), 'symbol'):
        nm = str(s[1])
        lib_syms[nm.split(':', 1)[1] if ':' in nm else nm] = s
    uf = UF()
    wires = []
    for w in S.findall(sch, 'wire'):
        pts = [(float(x[1]), float(x[2])) for x in S.findall(S.find(w, 'pts'), 'xy')]
        for a, b in zip(pts, pts[1:]):
            wires.append((a, b))
            uf.union(a, b)
    labels = defaultdict(list)   # point -> names
    for lbl in S.findall(sch, 'label') + S.findall(sch, 'global_label'):
        at = S.find(lbl, 'at')
        pt = (round(float(at[1]), 3), round(float(at[2]), 3))
        labels[pt].append(str(lbl[1]))
    pins = []  # (point, ref, pinname, pinnum)
    for sym in S.findall(sch, 'symbol'):
        at = S.find(sym, 'at')
        ox, oy = float(at[1]), float(at[2])
        rot = float(at[3]) if len(at) > 3 else 0.0
        mir = S.find(sym, 'mirror')
        ref = ''
        for pr in S.findall(sym, 'property'):
            if str(pr[1]) == 'Reference':
                ref = str(pr[2])
        for x, y, p in pin_points(sym, lib_syms, ox, oy, rot, mir[1] if mir else None):
            pins.append(((x, y), ref, p['name'], p['num']))
            uf.union((x, y), (x, y))
    # attach pins/labels that fall on a wire
    for pt in list(labels) + [p[0] for p in pins]:
        for a, b in wires:
            if on_segment(pt, a, b):
                uf.union(pt, a)
    # merge every point that carries the same label name
    by_name = defaultdict(list)
    for pt, names in labels.items():
        for n in names:
            by_name[n].append(pt)
    for n, pts in by_name.items():
        for p in pts[1:]:
            uf.union(pts[0], p)
    nets = defaultdict(lambda: {'names': set(), 'pins': []})
    for pt, names in labels.items():
        for n in names:
            nets[uf.find(pt)]['names'].add(n)
    for pt, ref, nm, num in pins:
        nets[uf.find(pt)]['pins'].append('%s.%s(%s)' % (ref, nm, num))
    out = []
    for k, v in nets.items():
        if not v['pins'] and not v['names']:
            continue
        out.append((sorted(v['names']) or ['<unnamed %s>' % (k,)], sorted(v['pins'])))
    for names, plist in sorted(out, key=lambda x: (x[0][0], x[1])):
        print('%s : %s' % ('/'.join(names), '  '.join(plist)))


if __name__ == '__main__':
    main(sys.argv[1])
