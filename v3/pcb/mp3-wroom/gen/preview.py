#!/usr/bin/env python3
"""Render a PNG preview of the generated sheet and report layout collisions.

The preview is only for reviewing the layout; KiCad is the real renderer.
Usage: python3 preview.py [out.png]
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

import gen_schematic as G
import sexpr as S

SCALE = float(os.environ.get('SCALE', '3.0'))     # px per mm
FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'


def font(size_mm):
    px = max(6, int(size_mm * SCALE * 1.1))
    try:
        return ImageFont.truetype(FONT, px)
    except OSError:
        return ImageFont.load_default()


def label_box(net, pt, ang):
    w = (0.95 * 1.27 * len(net)) + (2.0 if net in G.RAILS else 0.6)
    h = 1.7
    if ang == 0:
        return (pt[0], pt[0] + w, pt[1] - h, pt[1] + 0.3)
    if ang == 180:
        return (pt[0] - w, pt[0], pt[1] - h, pt[1] + 0.3)
    if ang == 90:
        return (pt[0] - h / 2, pt[0] + h / 2, pt[1] - w, pt[1])
    return (pt[0] - h / 2, pt[0] + h / 2, pt[1], pt[1] + w)


def draw_vertical(d, text, x, y, up, fnt):
    """Draw rotated (90/270 degree) label text, anchored at (x, y)."""
    tw = int(d.textlength(text, font=fnt)) + 4
    th = int(fnt.size * 1.6)
    tmp = Image.new('RGBA', (tw, th), (255, 255, 255, 0))
    ImageDraw.Draw(tmp).text((0, 0), text, fill='darkgreen', font=fnt)
    tmp = tmp.rotate(90, expand=True)
    if up:
        d._image.paste(tmp, (int(x - th / 2), int(y - tw)), tmp)
    else:
        d._image.paste(tmp, (int(x - th / 2), int(y)), tmp)


def overlap(a, b, pad=0.0):
    return not (a[1] + pad <= b[0] or b[1] + pad <= a[0] or
                a[3] + pad <= b[2] or b[3] + pad <= a[2])


def main(out='preview.png'):
    tree, draw = G.build()
    # collision report ---------------------------------------------------
    bodies = {}
    for c in draw['components']:
        left, right, bottom, top = G.graphic_extent(*c['lib_id'].split(':', 1))
        e = G.envelope(c['ref'], c['lib_id'], c['value'])
        ox, oy = c['x'], c['y']
        bodies[c['ref']] = (ox + left, ox + right, oy + top, oy + bottom)
        c['envelope'] = (ox + e[0], ox + e[1], oy + e[2], oy + e[3])

    boxes = [(net, label_box(net, pt, ang), owner)
             for net, pt, ang, _ in draw['labels']
             for owner in [None]]
    problems = 0
    refs = [c['ref'] for c in draw['components']]
    # labels against every body
    for net, box, _ in boxes:
        for ref, bb in bodies.items():
            if overlap(box, bb):
                print('LABEL/%-6s  %-12s at (%.1f,%.1f)' % (ref, net, box[0], box[2]))
                problems += 1
    # labels against each other
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            if overlap(boxes[i][1], boxes[j][1]):
                print('LABEL/LABEL %-10s %-10s at (%.1f,%.1f) vs (%.1f,%.1f)' % (
                    boxes[i][0], boxes[j][0], boxes[i][1][0], boxes[i][1][2],
                    boxes[j][1][0], boxes[j][1][2]))
                problems += 1
    # bodies against each other
    envs = {c['ref']: c['envelope'] for c in draw['components']}
    for i in range(len(refs)):
        for j in range(i + 1, len(refs)):
            a, b = envs[refs[i]], envs[refs[j]]
            if overlap(a, b):
                print('ENVELOPE    %s <-> %s' % (refs[i], refs[j]))
                problems += 1
    print('%d layout collisions' % problems)

    # draw ---------------------------------------------------------------
    paper = S.find(tree, 'paper')
    W = int(float(paper[2]) * SCALE)
    H = int(float(paper[3]) * SCALE)
    img = Image.new('RGB', (W, H), 'white')
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W - 1, H - 1], outline='black')
    f_ref = font(1.27)
    f_lbl = font(1.27)
    f_txt = font(2.0)

    for c in draw['components']:
        bb = bodies[c['ref']]
        x0, x1 = min(bb[0], bb[1]), max(bb[0], bb[1])
        y0, y1 = min(bb[2], bb[3]), max(bb[2], bb[3])
        d.rectangle([x0 * SCALE, y0 * SCALE, x1 * SCALE, y1 * SCALE], outline='black')
        for num, pt in c['pins'].items():
            d.rectangle([pt[0] * SCALE - 1, pt[1] * SCALE - 1,
                         pt[0] * SCALE + 1, pt[1] * SCALE + 1], fill='red')
        d.text((x0 * SCALE + 2, y0 * SCALE + 2), '%s %s' % (c['ref'], c['value']),
               fill='blue', font=f_ref)

    for a, b in draw['wires']:
        d.line([a[0] * SCALE, a[1] * SCALE, b[0] * SCALE, b[1] * SCALE], fill='green')

    for net, pt, ang, rail in draw['labels']:
        if ang in (0, 180):
            tw = d.textlength(net, font=f_lbl)
            x0 = pt[0] * SCALE if ang == 0 else pt[0] * SCALE - tw
            d.text((x0, pt[1] * SCALE - 12), net, fill='darkgreen', font=f_lbl)
            if rail:
                d.rectangle([x0 - 2, pt[1] * SCALE - 12, x0 + tw + 2, pt[1] * SCALE + 2],
                            outline='green')
        else:
            draw_vertical(d, net, pt[0] * SCALE, pt[1] * SCALE, ang == 90, f_lbl)

    for pt in draw['ncs']:
        d.line([pt[0] * SCALE - 3, pt[1] * SCALE - 3, pt[0] * SCALE + 3, pt[1] * SCALE + 3],
               fill='red')
        d.line([pt[0] * SCALE - 3, pt[1] * SCALE + 3, pt[0] * SCALE + 3, pt[1] * SCALE - 3],
               fill='red')

    for x, y, size, text in draw['texts']:
        d.text((x * SCALE, y * SCALE - size * SCALE), text,
               fill='black', font=font(size))

    img.save(out)
    print('wrote %s (%dx%d px)' % (out, W, H))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'preview.png')
