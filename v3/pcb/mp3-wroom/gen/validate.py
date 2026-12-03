#!/usr/bin/env python3
"""Structural validation of the generated schematic against KiCad's parser rules.

KiCad is not available where this board is generated, so this script mirrors the
checks that made KiCad reject earlier output:

  * lib_symbols child names must be "<item name>_<unit>_<body style>", where the item
    name is the top-level symbol name *without* the library nickname
    (sch_io_kicad_sexpr_parser.cpp: StartsWith( m_symbolName )).
  * every token field (shape, type, justify, hide, ...) must be an unquoted symbol.
  * every instance must point at a lib_symbols entry, carry all of that symbol's pins,
    and use the project's root-sheet uuid.

Usage: python3 validate.py [file.kicad_sch]
"""
import re
import sys

import sexpr as S

TOKEN_FIELDS = {
    'shape', 'type', 'justify', 'hide', 'exclude_from_sim', 'in_bom', 'on_board',
    'in_pos_files', 'dnp', 'fields_autoplaced', 'show_name', 'do_not_autoplace', 'mirror',
    'stroke', 'fill', 'pin_numbers', 'pin_names', 'embedded_fonts', 'effects', 'font',
    'thickness', 'bold', 'italic', 'unit', 'body_style', 'width', 'offset', 'stroke',
    'level', 'color', 'href',
}


def item_name(lib_id):
    return lib_id.split(':', 1)[1] if ':' in lib_id else lib_id


def check(path):
    errors = []
    sch = S.load(path)

    def err(msg):
        errors.append(msg)

    # ---------------------------------------------------------------- header
    if str(sch[0]) != 'kicad_sch':
        err('root node is not kicad_sch')
    for key in ('version', 'generator', 'generator_version', 'uuid', 'paper',
                'title_block', 'lib_symbols', 'sheet_instances'):
        if S.find(sch, key) is None:
            err('missing top level ( %s )' % key)
    root_uuid = str(S.find(sch, 'uuid')[1])
    paper = S.find(sch, 'paper')
    if str(paper[1]) == 'User':
        if len(paper) != 4:
            err('paper User needs width and height')
        else:
            w, h = float(paper[2]), float(paper[3])
            if not (100 <= w <= 10000 and 100 <= h <= 10000):
                err('paper size out of range: %s x %s' % (w, h))

    # ------------------------------------------------------------ lib_symbols
    libs = S.find(S.find(sch, 'lib_symbols') if False else S.find(sch, 'lib_symbols'), 'symbol') or []
    libs = S.findall(S.find(sch, 'lib_symbols'), 'symbol')
    symbols = {}
    for node in libs:
        name = str(node[1])
        if ':' not in name:
            err('lib_symbols entry %r has no library nickname' % name)
        item = item_name(name)
        symbols[name] = node
        for sub in S.findall(node, 'symbol'):
            sub_name = str(sub[1])
            if not sub_name.startswith(item + '_'):
                err('%s: unit name %r must start with %r' % (name, sub_name, item + '_'))
                continue
            rest = sub_name[len(item) + 1:]
            parts = rest.split('_')
            if len(parts) != 2 or not all(re.fullmatch(r'\d+', p) for p in parts):
                err('%s: unit name %r must end with _<unit>_<body style>' % (name, sub_name))
        if S.find(node, 'extends') is not None:
            parent = str(S.find(node, 'extends')[1])
            if not any(item_name(k) == parent for k in symbols):
                err('%s extends %r which is not embedded' % (name, parent))

    # -------------------------------------------------------------- instances
    insts = S.findall(sch, 'symbol')
    refs = []
    for inst in insts:
        lib_id = str(S.find(inst, 'lib_id')[1])
        if lib_id not in symbols:
            err('instance for %r but no lib_symbols entry' % lib_id)
            continue
        at = S.find(inst, 'at')
        if len(at) != 4 or not all(isinstance(v, S.Sym) and _num(v) for v in at[1:]):
            err('%s: bad (at ...)' % lib_id)
        want = {p['num'] for p in S.pin_list({item_name(k): v for k, v in symbols.items()},
                                             item_name(lib_id))}
        have = {str(S.find(p, 'x')[1]) if False else str(p[1])
                for p in S.findall(inst, 'pin')}
        missing = want - have
        if missing:
            err('instance %s is missing pin entries %s' % (lib_id, sorted(missing)))
        prop_ref = [str(p[2]) for p in S.findall(inst, 'property') if str(p[1]) == 'Reference']
        if not prop_ref:
            err('instance %s has no Reference property' % lib_id)
        else:
            refs.append(prop_ref[0])
        inst_blk = S.find(inst, 'instances')
        if inst_blk is None:
            err('instance %s has no (instances ...)' % lib_id)
        else:
            proj = S.find(inst_blk, 'project')
            path_node = S.find(proj, 'path')
            if str(path_node[1]) != '/' + root_uuid:
                err('instance %s path %r != root uuid' % (lib_id, str(path_node[1])))
    dups = {r for r in refs if refs.count(r) > 1}
    if dups:
        err('duplicate references: %s' % sorted(dups))

    # ------------------------------------------------------------ token check
    def walk(node):
        for x in node:
            if not isinstance(x, list):
                continue
            if str(x[0]) in TOKEN_FIELDS:
                for y in x[1:]:
                    if isinstance(y, str) and not isinstance(y, S.Sym):
                        err('quoted token in (%s ...): %r' % (str(x[0]), y))
            walk(x)

    walk(sch)

    # -------------------------------------------------------------- labels etc
    for lbl in S.findall(sch, 'label') + S.findall(sch, 'global_label'):
        ang = S.find(lbl, 'at')[3]
        if str(ang) not in ('0', '90', '180', '270'):
            err('label %r has angle %s' % (str(lbl[1]), ang))

    # ------------------------------------------------------------------ uuid
    uuids = []

    def collect(node):
        for x in node:
            if isinstance(x, list):
                if x and x[0] == 'uuid':
                    uuids.append(str(x[1]))
                collect(x)

    collect(sch)
    if len(uuids) != len(set(uuids)):
        err('duplicate uuids')

    return errors


def _num(v):
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def main(path):
    errs = check(path)
    for e in errs:
        print('ERROR:', e)
    print('%d problems' % len(errs))
    return 1 if errs else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else '../mp3-wroom.kicad_sch'))
