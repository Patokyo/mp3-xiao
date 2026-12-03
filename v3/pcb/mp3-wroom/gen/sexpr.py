"""Minimal S-expression reader/writer for KiCad files (used by gen_schematic.py)."""


class Sym(str):
    """An unquoted atom, kept distinct from quoted strings."""


def tokenize(s):
    i, n, out = 0, len(s), []
    while i < n:
        c = s[i]
        if c in ' \t\r\n':
            i += 1
            continue
        if c in '()':
            out.append(c)
            i += 1
            continue
        if c == '"':
            j, buf = i + 1, []
            while j < n:
                if s[j] == '\\' and j + 1 < n:
                    buf.append(s[j])
                    buf.append(s[j + 1])
                    j += 2
                    continue
                if s[j] == '"':
                    break
                buf.append(s[j])
                j += 1
            out.append(('q', ''.join(buf)))
            i = j + 1
            continue
        j = i
        while j < n and s[j] not in ' \t\r\n()"':
            j += 1
        out.append(('a', s[i:j]))
        i = j
    return out


def parse(s):
    toks = tokenize(s)
    pos = 0

    def rd():
        nonlocal pos
        t = toks[pos]
        pos += 1
        if t == '(':
            lst = []
            while toks[pos] != ')':
                lst.append(rd())
            pos += 1
            return lst
        kind, val = t
        return Sym(val) if kind == 'a' else val

    res = []
    while pos < len(toks):
        res.append(rd())
    return res


_ESCAPES = {'\\': '\\\\', '"': '\\"'}


def quote(s):
    return '"' + ''.join(_ESCAPES.get(ch, ch) for ch in s) + '"'


def dump(node, indent=0):
    pad = '\t' * indent
    if not isinstance(node, list):
        if isinstance(node, Sym):
            return str(node)
        if isinstance(node, (int, float)):
            return ('%d' % node) if isinstance(node, int) else ('%g' % node)
        return quote(node)
    head = []
    for i, x in enumerate(node):
        if isinstance(x, list):
            break
        # the first element of a node is the token/head and is never a string
        head.append(str(x) if i == 0 and isinstance(x, str) else dump(x))
    tail = node[len(head):]
    if not tail:
        return pad + '(' + ' '.join(head) + ')'
    parts = [pad + '(' + ' '.join(head)]
    for x in tail:
        if isinstance(x, list):
            parts.append(dump(x, indent + 1))
        else:
            parts.append('\t' * (indent + 1) + dump(x))
    parts.append(pad + ')')
    return '\n'.join(parts)


def find(node, key):
    for x in node:
        if isinstance(x, list) and x and x[0] == key:
            return x
    return None


def findall(node, key):
    return [x for x in node if isinstance(x, list) and x and x[0] == key]


def val(node, key, default=None):
    x = find(node, key)
    return x[1] if x is not None and len(x) > 1 else default


def load(path):
    with open(path, encoding='utf-8') as f:
        return parse(f.read())[0]


def symbols(path):
    lib = load(path)
    return {str(s[1]): s for s in findall(lib, 'symbol')}


def resolve(lib, name):
    sym = lib[name]
    base, seen = sym, set()
    while find(base, 'extends') is not None:
        parent = str(find(base, 'extends')[1])
        if parent in seen:
            break
        seen.add(parent)
        base = lib[parent]
    return sym, base


def pin_list(lib, name, unit=1):
    """Effective pins of a symbol, inheriting geometry through (extends ...)."""
    sym, base = resolve(lib, name)
    pins = []
    for sub in findall(base, 'symbol'):
        subname = str(sub[1])
        try:
            u = int(subname.rsplit('_', 2)[-2])
        except Exception:
            u = 0
        if u not in (0, unit):
            continue
        for p in findall(sub, 'pin'):
            at = find(p, 'at')
            num = find(p, 'number')
            nm = find(p, 'name')
            pins.append({
                'num': str(num[1]),
                'name': str(nm[1]) if nm else '',
                'etype': str(p[1]),
                'x': float(at[1]),
                'y': float(at[2]),
                'angle': float(at[3]) if len(at) > 3 else 0.0,
                'length': float(val(p, 'length', 0) or 0),
            })
    return pins


if __name__ == '__main__':
    import sys
    lib = symbols(sys.argv[1])
    for p in pin_list(lib, sys.argv[2]):
        print('%-5s %-12s %-11s %7.2f %7.2f %6.0f len=%g' % (
            p['num'], p['name'], p['etype'], p['x'], p['y'], p['angle'], p['length']))
