#!/usr/bin/env python3
"""Generate the V3 mp3 player schematic: ESP32-S3-WROOM-1 + BQ24074 power path.

Every symbol comes from the official KiCad symbol libraries (set KICAD_SYMBOLS to
your KiCad symbol directory, e.g. /usr/share/kicad/symbols) and is embedded in the
generated .kicad_sch, so the sheet is self-contained once written.

Connectivity is drawn KiCad-style: a short wire stub leaves every pin and carries a
local label (or a global label for the power rails), exactly like the V2 sheet.

Usage:  python3 gen_schematic.py [--svg-preview]
"""
import math
import os
import sys
import uuid

import sexpr as S

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_SCH = os.path.normpath(os.path.join(HERE, '..', 'mp3-wroom.kicad_sch'))
KICAD_SYMBOLS = os.environ.get('KICAD_SYMBOLS', '/usr/share/kicad/symbols')
PROJECT = 'mp3-wroom'
PAPER_H = 297          # recomputed from the layout in build()
STUB = 5.08

RAILS = {'GND', '+3V3', 'VBUS', 'VBUS_F', 'VSYS', 'VSYS_SW', 'VBAT'}


def U():
    return str(uuid.uuid4())


# --------------------------------------------------------------------------- symbols

def symbol_dir(lib):
    d = os.path.join(KICAD_SYMBOLS, lib + '.kicad_symdir')
    if os.path.isdir(d):
        return ('dir', d)
    f = os.path.join(KICAD_SYMBOLS, lib + '.kicad_sym')
    if os.path.isfile(f):
        return ('file', f)
    raise FileNotFoundError('symbol library %r not found under %s' % (lib, KICAD_SYMBOLS))


_cache = {}


def get_symbol(lib, name):
    """(name, node) list for a symbol and every (extends ...) ancestor, parents first."""
    key = (lib, name)
    if key in _cache:
        return _cache[key]
    kind, path = symbol_dir(lib)
    chain = []
    cur = name
    while True:
        if kind == 'dir':
            table = S.symbols(os.path.join(path, cur + '.kicad_sym'))
        else:
            table = S.symbols(path)
        node = table[cur]
        chain.append((cur, node))
        ext = S.find(node, 'extends')
        if ext is None:
            break
        cur = str(ext[1])
    chain.reverse()
    _cache[key] = chain
    return chain


def pin_map(lib, name):
    """{pin number: {name, angle, x, y}} for the effective (inherited) symbol."""
    key = ('pins', lib, name)
    if key in _cache:
        return _cache[key]
    chain = get_symbol(lib, name)
    table = {n: node for n, node in chain}
    base = chain[0][0]
    pins = {}
    for p in S.pin_list(table, base):
        pins[p['num']] = p
    _cache[key] = pins
    return pins


def embed_symbol(lib, name):
    """A self-contained lib_symbols node for lib:name.

    Two rules come straight from KiCad's parser (sch_io_kicad_sexpr_parser.cpp):

    * only the top-level symbol carries the library nickname, because the child symbols
      that hold each unit's drawing are matched against the item name alone, as
      '<item>_<unit>_<body style>';
    * a symbol built with (extends ...) is written out resolved, with the parent's
      attributes and drawing copied in, which is what KiCad itself saves in a schematic
      cache (see the V2 board, whose PCM5102A has no (extends) and owns its units).
    """
    chain = get_symbol(lib, name)                # parents first
    node = S.parse(S.dump(chain[-1][1]))[0]      # deep copy of the symbol itself
    node[1] = '%s:%s' % (lib, name)

    attrs = []
    for _, src in reversed(chain):               # the symbol's own values win
        for x in src[2:]:
            if isinstance(x, list) and str(x[0]) not in ('property', 'symbol', 'extends') \
                    and str(x[0]) not in [str(a[0]) for a in attrs]:
                attrs.append(x)

    props = {}
    for _, src in chain:                         # later (more derived) wins
        for x in S.findall(src, 'property'):
            props[str(x[1])] = x

    # KiCad writes (embedded_fonts ...) after the unit children, not with the rest
    fonts = [a for a in attrs if str(a[0]) == 'embedded_fonts']
    attrs = [a for a in attrs if str(a[0]) != 'embedded_fonts']

    own = S.findall(chain[-1][1], 'symbol')
    srcs = [(chain[-1][0], own)] if own else [(nm, S.findall(n, 'symbol')) for nm, n in chain]
    children = []
    for src_name, subs in srcs:
        for sub in subs:
            sub = S.parse(S.dump(sub))[0]
            sub_name = str(sub[1])
            if sub_name.startswith(src_name + '_'):
                sub[1] = name + sub_name[len(src_name):]
            children.append(sub)

    return [[node[0], node[1]] + attrs + list(props.values()) + children + fonts]


# --------------------------------------------------------------------------- geometry

def pin_sheet_pos(p, ox, oy, rot):
    """Sheet position of a pin's connection point."""
    px, py = p['x'], p['y']
    c = round(math.cos(math.radians(rot)))
    s = round(math.sin(math.radians(rot)))
    return (round(ox + px * c + py * s, 2), round(oy + px * s - py * c, 2))


def outward_vec(p, rot):
    """Unit vector on the sheet pointing away from the symbol body."""
    a = math.radians((p['angle'] + 180) % 360)
    dx, dy = math.cos(a), math.sin(a)
    c = round(math.cos(math.radians(rot)))
    s = round(math.sin(math.radians(rot)))
    vx, vy = dx * c + dy * s, dx * s - dy * c
    return (round(vx), round(vy))


def label_angle(v):
    if v[0] > 0:
        return 0
    if v[0] < 0:
        return 180
    return 90 if v[1] < 0 else 270


def symbol_description(lib, name):
    node = get_symbol(lib, name)[-1][1]
    for p in S.findall(node, 'property'):
        if str(p[1]) == 'Description' and len(p) > 2:
            try:
                return str(p[2])
            except Exception:
                pass
    return name


def graphic_extent(lib, name):
    """Bounding box of the symbol body graphics, in symbol coordinates."""
    node = get_symbol(lib, name)[0][1]
    xs, ys = [], []
    for sub in S.findall(node, 'symbol'):
        for kind in ('rectangle', 'polyline', 'circle', 'arc'):
            for g in S.findall(sub, kind):
                for key in ('start', 'end', 'center', 'mid', 'xy'):
                    for pt in S.findall(g, key):
                        xs.append(float(pt[1]))
                        ys.append(float(pt[2]))
                pts = S.find(g, 'pts')
                if pts is not None:
                    for pt in S.findall(pts, 'xy'):
                        xs.append(float(pt[1]))
                        ys.append(float(pt[2]))
    if not xs:
        return symbol_extent(lib, name)
    return (min(xs), max(xs), -max(ys), -min(ys))   # sheet-space convention


def symbol_extent(lib, name):
    """Rough bbox of pins as (left, right, bottom, top) sheet-space offsets."""
    pins = pin_map(lib, name)
    xs = [p['x'] for p in pins.values()] or [0]
    ys = [p['y'] for p in pins.values()] or [0]
    return (min(xs), max(xs), -max(ys), -min(ys))


# --------------------------------------------------------------------------- the design
#
# (ref, library:symbol, value, footprint, x, y, rotation)
# (ref, library:symbol, value, footprint, rotation). Position comes from place().
COMPONENTS = [
    # ---- USB-C input ------------------------------------------------------
    ('J1', 'Connector:USB_C_Receptacle_USB2.0_16P', 'USB-C 16P',
     'Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12', 0),
    ('R1', 'Device:R', '5.1k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R2', 'Device:R', '5.1k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('F1', 'Device:Polyfuse', '0.75A', 'Fuse:Fuse_1206_3216Metric', 0),
    ('C1', 'Device:C', '10uF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('C2', 'Device:C', '100nF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),

    # ---- charger ---------------------------------------------------------
    ('U1', 'Battery_Management:BQ24074RGT', 'BQ24074', 'Package_DFN_QFN:QFN-16-1EP_3x3mm_P0.5mm_EP1.6x1.6mm', 0),
    ('R3', 'Device:R', '10k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R4', 'Device:R', '3.0k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R5', 'Device:R', '3.3k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R6', 'Device:R', '3.0k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('C3', 'Device:C', '10uF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('C4', 'Device:C', '10uF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('R7', 'Device:R', '1k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('LED1', 'Device:LED', 'RED', 'LED_SMD:LED_0805_2012Metric', 0),

    # ---- battery, power switch, sense ------------------------------------
    ('BT1', 'Device:Battery_Cell', 'LiPo 600mAh 3.7V',
     'Connector_JST:JST_PH_S2B-PH-K_1x02_P2.00mm_Horizontal', 0),
    ('SW4', 'Switch:SW_SPDT', 'POWER', 'Button_Switch_SMD:SW_SPDT_Shouhan_MSK12C02', 0),
    ('R8', 'Device:R', '100k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R9', 'Device:R', '100k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('C5', 'Device:C', '100nF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),

    # ---- 3V3 buck-boost --------------------------------------------------
    ('U2', 'Regulator_Switching:TPS63031DSK', 'TPS63031', 'Package_SON:WSON-10-1EP_2.5x2.5mm_P0.5mm_EP1.2x2mm', 0),
    ('L1', 'Device:L', '1.5uH', 'Inductor_SMD:L_3.0x3.0_H2.0', 0),
    ('C6', 'Device:C', '10uF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('C7', 'Device:C', '100nF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('C8', 'Device:C', '10uF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('C9', 'Device:C', '10uF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),

    # ---- ESP32-S3-WROOM-1 ------------------------------------------------
    ('U3', 'RF_Module:ESP32-S3-WROOM-1', 'ESP32-S3-WROOM-1',
     'RF_Module:ESP32-S3-WROOM-1', 0),
    ('R18', 'Device:R', '10k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('C10', 'Device:C', '1uF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('SW5', 'Switch:SW_Push', 'RESET', 'Button_Switch_SMD:SW_SPST_TL3342', 0),
    ('SW6', 'Switch:SW_Push', 'BOOT', 'Button_Switch_SMD:SW_SPST_TL3342', 0),
    ('C11', 'Device:C', '10uF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('C12', 'Device:C', '100nF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),

    # ---- button ladder ---------------------------------------------------
    ('R11', 'Device:R', '10k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R12', 'Device:R', '10k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R13', 'Device:R', '10k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R10', 'Device:R', '100k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('SW1', 'Switch:SW_Push', 'BTN_1', 'Button_Switch_SMD:SW_SPST_TL3342', 0),
    ('SW2', 'Switch:SW_Push', 'BTN_2', 'Button_Switch_SMD:SW_SPST_TL3342', 0),
    ('SW3', 'Switch:SW_Push', 'BTN_3', 'Button_Switch_SMD:SW_SPST_TL3342', 0),

    # ---- microSD, OLED ---------------------------------------------------
    ('J2', 'Connector:Micro_SD_Card_Det1', 'microSD',
     'Connector_Card:microSD_HC_Hirose_DM3AT-SF-PEJM5', 0),
    ('C13', 'Device:C', '1uF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('J3', 'Connector_Generic:Conn_01x04', 'OLED',
     'Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical', 0),

    # ---- PCM5102A DAC + jack --------------------------------------------
    ('U4', 'Audio:PCM5102A', 'PCM5102A', 'Package_SO:TSSOP-20_4.4x6.5mm_P0.65mm', 0),
    ('C14', 'Device:C', '2.2uF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('C15', 'Device:C', '2.2uF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('C16', 'Device:C', '10uF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('C17', 'Device:C', '10uF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('C18', 'Device:C', '1uF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('C19', 'Device:C', '100nF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('C20', 'Device:C', '100nF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('C21', 'Device:C', '100nF', 'Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder', 0),
    ('R22', 'Device:R', '4.7k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R23', 'Device:R', '4.7k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R14', 'Device:R', '10k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R15', 'Device:R', '10k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R16', 'Device:R', '10k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R17', 'Device:R', '10k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R19', 'Device:R', '47R', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R20', 'Device:R', '47R', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('R21', 'Device:R', '100k', 'Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', 0),
    ('J4', 'Connector_Audio:AudioJack4', 'PJ-320D',
     'Connector_Audio:Jack_3.5mm_KoreanHropartsElec_PJ-320D-4A_Horizontal', 0),

    # ---- net drivers -----------------------------------------------------
    ('#FLG01', 'power:PWR_FLAG', 'PWR_FLAG', '', 0),
    ('#FLG02', 'power:PWR_FLAG', 'PWR_FLAG', '', 0),
    ('#FLG03', 'power:PWR_FLAG', 'PWR_FLAG', '', 0),
]

# ref -> {pin number: net}   (net None = explicit no-connect)
NETS = {
    'J1': {'A1': 'GND', 'A12': 'GND', 'B1': 'GND', 'B12': 'GND', 'SH': 'GND',
           'A4': 'VBUS', 'B4': 'VBUS', 'A9': 'VBUS', 'B9': 'VBUS',
           'A5': 'CC1_P', 'B5': 'CC2_P',
           'A6': 'USB_DP', 'B6': 'USB_DP', 'A7': 'USB_DM', 'B7': 'USB_DM',
           'A8': None, 'B8': None},
    'R1': {'1': 'CC1_P', '2': 'GND'},
    'R2': {'1': 'CC2_P', '2': 'GND'},
    'F1': {'1': 'VBUS', '2': 'VBUS_F'},
    'C1': {'1': 'VBUS_F', '2': 'GND'},
    'C2': {'1': 'VBUS_F', '2': 'GND'},

    'U1': {'1': 'TS_P', '2': 'VBAT', '3': 'VBAT', '4': 'GND', '5': 'VBUS_F',
           '6': 'GND', '7': None, '8': 'GND', '9': 'CHG_N', '10': 'VSYS',
           '11': 'VSYS', '12': 'ILIM_P', '13': 'VBUS_F', '14': 'GND',
           '15': 'ITERM_P', '16': 'ISET_P', '17': 'GND'},
    'R3': {'1': 'TS_P', '2': 'GND'},
    'R4': {'1': 'ISET_P', '2': 'GND'},
    'R5': {'1': 'ILIM_P', '2': 'GND'},
    'R6': {'1': 'ITERM_P', '2': 'GND'},
    'R7': {'1': 'VBUS_F', '2': 'CHG_LED'},
    'LED1': {'1': 'CHG_N', '2': 'CHG_LED'},
    'C3': {'1': 'VSYS', '2': 'GND'},
    'C4': {'1': 'VBAT', '2': 'GND'},

    'BT1': {'1': 'VBAT', '2': 'GND'},
    'SW4': {'1': 'VSYS_SW', '2': 'VSYS', '3': None},
    'R8': {'1': 'VBAT', '2': 'VBAT_SENSE'},
    'R9': {'1': 'VBAT_SENSE', '2': 'GND'},
    'C5': {'1': 'VBAT_SENSE', '2': 'GND'},

    'U2': {'1': '+3V3', '2': 'L_SW2', '3': 'GND', '4': 'L_SW1', '5': 'VSYS_SW',
           '6': 'VSYS_SW', '7': 'GND', '8': 'VSYS_SW', '9': 'GND', '10': '+3V3',
           '11': 'GND'},
    'L1': {'1': 'L_SW1', '2': 'L_SW2'},
    'R21': {'1': 'VSYS_SW', '2': 'GND'},
    'C6': {'1': 'VSYS_SW', '2': 'GND'},
    'C7': {'1': 'VSYS_SW', '2': 'GND'},
    'C8': {'1': '+3V3', '2': 'GND'},
    'C9': {'1': '+3V3', '2': 'GND'},

    'U3': {'1': 'GND', '2': '+3V3', '3': 'EN_MCU', '4': 'I2S_BCLK', '5': 'I2C_SDA',
           '6': 'I2C_SCL', '7': 'SD_SCK', '8': None, '9': None, '10': None,
           '11': None, '12': 'SD_MISO', '13': 'USB_DM', '14': 'USB_DP',
           '15': 'I2S_DOUT', '16': None, '17': 'SD_MOSI', '18': 'SD_CS',
           '19': 'VBAT_SENSE', '20': None, '21': None, '22': None, '23': None,
           '24': None, '25': None, '26': None, '27': 'BOOT', '28': None,
           '29': None, '30': None, '31': None, '32': None, '33': None,
           '34': None, '35': None, '36': None, '37': None, '38': 'I2S_LRC',
           '39': 'BTN_ADC', '40': 'GND', '41': 'GND'},
    'R18': {'1': '+3V3', '2': 'EN_MCU'},
    'C10': {'1': 'EN_MCU', '2': 'GND'},
    'SW5': {'1': 'EN_MCU', '2': 'GND'},
    'SW6': {'1': 'BOOT', '2': 'GND'},
    'C11': {'1': '+3V3', '2': 'GND'},
    'C12': {'1': '+3V3', '2': 'GND'},

    'R11': {'1': '+3V3', '2': 'N1'},
    'R12': {'1': 'N1', '2': 'N2'},
    'R13': {'1': 'N2', '2': 'GND'},
    'R10': {'1': 'BTN_ADC', '2': 'GND'},
    'SW1': {'1': 'N1', '2': 'BTN_ADC'},
    'SW2': {'1': 'N2', '2': 'BTN_ADC'},
    'SW3': {'1': '+3V3', '2': 'BTN_ADC'},

    'J2': {'1': None, '2': 'SD_CS', '3': 'SD_MOSI', '4': '+3V3', '5': 'SD_SCK',
           '6': 'GND', '7': 'SD_MISO', '8': None, '9': None, 'SH': 'GND'},
    'C13': {'1': '+3V3', '2': 'GND'},
    'J3': {'1': 'GND', '2': '+3V3', '3': 'I2C_SDA', '4': 'I2C_SCL'},

    'U4': {'1': '+3V3', '2': 'CAPP', '3': 'GND', '4': 'CAPM', '5': 'VNEG',
           '6': 'DAC_OUT_L', '7': 'DAC_OUT_R', '8': '+3V3', '9': 'GND',
           '10': 'DEMP_N', '11': 'FLT_N', '12': 'GND', '13': 'I2S_BCLK',
           '14': 'I2S_DOUT', '15': 'I2S_LRC', '16': 'FMT_N', '17': 'XSMT',
           '18': 'LDOO', '19': 'GND', '20': '+3V3'},
    'C14': {'1': 'CAPP', '2': 'CAPM'},
    'C15': {'1': 'VNEG', '2': 'GND'},
    'C16': {'1': 'DAC_OUT_L', '2': 'AUDIO_L'},
    'C17': {'1': 'DAC_OUT_R', '2': 'AUDIO_R'},
    'C18': {'1': 'LDOO', '2': 'GND'},
    'C21': {'1': '+3V3', '2': 'GND'},
    'R22': {'1': '+3V3', '2': 'I2C_SDA'},
    'R23': {'1': '+3V3', '2': 'I2C_SCL'},
    'C19': {'1': '+3V3', '2': 'GND'},
    'C20': {'1': '+3V3', '2': 'GND'},
    'R14': {'1': 'FMT_N', '2': 'GND'},
    'R15': {'1': 'FLT_N', '2': 'GND'},
    'R16': {'1': 'DEMP_N', '2': 'GND'},
    'R17': {'1': '+3V3', '2': 'XSMT'},
    'R19': {'1': 'AUDIO_L', '2': 'JACK_L'},
    'R20': {'1': 'AUDIO_R', '2': 'JACK_R'},
    'J4': {'T': 'JACK_L', 'R1': 'JACK_R', 'S': 'GND', 'R2': None},

    '#FLG01': {'1': 'GND'},
    '#FLG02': {'1': 'VBUS'},
    '#FLG03': {'1': 'VBUS_F'},
}

# Columns: (x0, x1). Blocks are packed top to bottom inside their column.
COLUMNS = [(10, 272), (280, 447), (455, 585)]
SHEET_TOP = 14
SHEET_BOTTOM = float(os.environ.get('SHEET_BOTTOM', '278'))

# Blocks: title, column, refs in signal-flow order.
BLOCKS = [
    ('USB-C INPUT', 0, ['J1', 'R1', 'R2', 'F1', 'C1', 'C2']),
    ('CHARGER  BQ24074  (power path)', 0,
     ['U1', 'R3', 'R4', 'R5', 'R6', 'R7', 'LED1', 'C3', 'C4']),
    ('BATTERY + POWER SWITCH', 0, ['BT1', 'SW4', 'R8', 'R9', 'C5']),
    ('3V3 BUCK-BOOST', 0, ['U2', 'L1', 'C6', 'C7', 'C8', 'C9', 'R21']),
    ('ESP32-S3-WROOM-1', 1, ['U3', 'R18', 'C10', 'SW5', 'SW6', 'C11', 'C12']),
    ('BUTTON LADDER', 1, ['R11', 'R12', 'R13', 'R10', 'SW1', 'SW2', 'SW3']),
    ('PCM5102A DAC + JACK', 2,
     ['U4', 'C14', 'C15', 'C16', 'C17', 'C18', 'C19', 'C20', 'C21',
      'R14', 'R15', 'R16', 'R17', 'R19', 'R20', 'J4']),
    ('microSD + OLED', 1, ['J2', 'C13', 'J3', 'R22', 'R23']),
    ('NET DRIVERS', 2, ['#FLG01', '#FLG02', '#FLG03']),
]

NOTES = [
    (10, 402, 1.5, 'BQ24074: RISET 3k0 = 300 mA charge, RILIM 3k3 = ~490 mA input,'),
    (10, 407, 1.5, 'RITERM 3k0 = 30 mA termination, TMR/CE to GND, TS 10k to GND.'),
    (10, 412, 1.5, 'SW4 OFF: cell still charges through U1, 3V3 rail dead.'),
]

GAP_X = 6.0
GAP_Y = 8.0


def _label_box(net, pt, ang):
    """Approximate drawn extent of a label."""
    w = 0.95 * 1.27 * len(net) + (2.2 if net in RAILS else 0.8)
    h = 1.7
    if ang == 0:
        return (pt[0], pt[0] + w, pt[1] - h, pt[1] + 0.3)
    if ang == 180:
        return (pt[0] - w, pt[0], pt[1] - h, pt[1] + 0.3)
    if ang == 90:
        return (pt[0] - h / 2, pt[0] + h / 2, pt[1] - w, pt[1])
    return (pt[0] - h / 2, pt[0] + h / 2, pt[1], pt[1] + w)


def envelope(ref, lib_id, value):
    """Full extent of a placed component (body, labels, ref/value) around its origin."""
    lib, name = lib_id.split(':', 1)
    left, right, bottom, top = graphic_extent(lib, name)
    box = [left, right, top, bottom]
    if ref.startswith('#'):
        # PWR_FLAG: pin at origin, flag drawn above
        box = [min(box[0], -2), max(box[1], 2), min(box[2], -6), max(box[3], 1)]
    for num, p in pin_map(lib, name).items():
        pos = pin_sheet_pos(p, 0, 0, 0)
        v = outward_vec(p, 0)
        end = (pos[0] + STUB * v[0], pos[1] + STUB * v[1])
        net = NETS[ref].get(num)
        if net is not None:
            lb = _label_box(net, end, label_angle(v))
            box = [min(box[0], lb[0]), max(box[1], lb[1]),
                   min(box[2], lb[2]), max(box[3], lb[3])]
    tw = 0.95 * 1.27 * max(len(ref), len(value)) + 1.0
    cx = (left + right) / 2.0
    vertical = (bottom - top) > (right - left)
    npins = len(pin_map(lib, name))
    if npins <= 2 and vertical:
        box = [box[0], max(box[1], right + 1.6 + tw), box[2], box[3]]
    elif npins <= 2:
        box = [min(box[0], cx - tw / 2), max(box[1], cx + tw / 2),
               min(box[2], top - 3.0), max(box[3], bottom + 4.5)]
    return tuple(round(v, 2) for v in box)


BLOCK_TOPS = []


def place():
    """Pack every block into its column, top to bottom. Returns ref -> (x, y, rot)."""
    pos = {}
    BLOCK_TOPS.clear()
    bottom_of_column = [SHEET_TOP] * len(COLUMNS)
    for title, col, refs in BLOCKS:
        x0, x1 = COLUMNS[col]
        top = bottom_of_column[col]
        if title:
            BLOCK_TOPS.append((title, x0, round(top + 4.5, 2)))
        cursor_x, cursor_y = x0 + 3, top + (12 if title else 4)
        row_h = 0.0
        for ref in refs:
            _, lib_id, value, fp, rot = COMPONENTS_BY_REF[ref]
            e = envelope(ref, lib_id, value)
            w, h = e[1] - e[0], e[3] - e[2]
            if cursor_x + w > x1 and cursor_x > x0 + 3:
                cursor_x = x0 + 3
                cursor_y += row_h + GAP_Y
                row_h = 0.0
            ox = round(cursor_x - e[0], 2)
            oy = round(cursor_y - e[2], 2)
            pos[ref] = (ox, oy, rot)
            cursor_x += w + GAP_X
            row_h = max(row_h, h)
        bottom_of_column[col] = cursor_y + row_h + 8
        if bottom_of_column[col] > SHEET_BOTTOM:
            raise SystemExit('column %d runs to %.1f mm (limit %d) at block %r'
                             % (col, bottom_of_column[col], SHEET_BOTTOM, title))
    return pos





COMPONENTS_BY_REF = {c[0]: c for c in COMPONENTS}


def build():
    """Return (schematic sexpr tree, drawable primitives for the preview)."""
    libs = {}
    body = []
    draw = {'components': [], 'wires': [], 'labels': [], 'ncs': [], 'texts': []}
    placed = place()

    # lib_symbols ----------------------------------------------------------
    for ref, lib_id, value, fp, rot in COMPONENTS:
        lib, name = lib_id.split(':', 1)
        for node in embed_symbol(lib, name):
            nm = str(node[1])
            if nm not in libs:
                libs[nm] = node

    # symbol instances -----------------------------------------------------
    for ref, lib_id, value, fp, rot in COMPONENTS:
        lib, name = lib_id.split(':', 1)
        x, y, rot = placed[ref]
        pins = pin_map(lib, name)
        want = NETS[ref]
        hidenum = ref.startswith('#')
        w = symbol_extent(lib, name)
        desc = symbol_description(lib, name)
        body.append(instance(ref, lib_id, value, fp, desc, x, y, rot, pins, hidenum, w))
        e = envelope(ref, lib_id, value)
        draw['components'].append({
            'ref': ref, 'lib_id': lib_id, 'value': value, 'x': x, 'y': y, 'rot': rot,
            'pins': {n: pin_sheet_pos(p, x, y, rot) for n, p in pins.items()},
            'extent': symbol_extent(lib, name),
            'envelope': (x + e[0], x + e[1], y + e[2], y + e[3]),
        })
        # stubs, labels, no-connects
        seen = {}
        for num, p in sorted(pins.items(), key=lambda kv: (kv[1]['y'], kv[1]['x'])):
            if num not in want:
                raise SystemExit('%s pin %s has no net assignment' % (ref, num))
            net = want[num]
            pos = pin_sheet_pos(p, x, y, rot)
            v = outward_vec(p, rot)
            # connector symbols stack same-net pins on one point: draw them once
            if pos in seen:
                if seen[pos] != net:
                    raise SystemExit('%s: stacked pins at %s have different nets' % (ref, pos))
                continue
            seen[pos] = net
            if net is None:
                body.append(['no_connect', ['at', pos[0], pos[1]], ['uuid', U()]])
                draw['ncs'].append(pos)
                continue
            end = (round(pos[0] + STUB * v[0], 2), round(pos[1] + STUB * v[1], 2))
            body.append(wire(pos, end))
            ang = label_angle(v)
            body.append(label(net, end, ang))
            draw['wires'].append((pos, end))
            draw['labels'].append((net, end, ang, net in RAILS))
        # pins not in the symbol
        for num in want:
            if num not in pins:
                raise SystemExit('%s: no pin %s on %s' % (ref, num, lib_id))

    for title, x0, ty in BLOCK_TOPS:
        body.append(text_node(title, x0, ty, 3.0))
        draw['texts'].append((x0, ty, 3.0, title))
    for x, y, size, text in NOTES:
        body.append(text_node(text, x, y, size))
        draw['texts'].append((x, y, size, text))

    paper_h = int(max(297, max(bottom for bottom in
                              (c['envelope'][3] for c in draw['components'])) + 8))
    tree = [
        S.Sym('kicad_sch'),
        ['version', S.Sym('20260306')],
        ['generator', 'eeschema'],
        ['generator_version', '10.0'],
        ['uuid', ROOT_UUID],
        ['paper', 'User', 594, PAPER_H],
        ['title_block',
         ['title', 'mp3-wroom  ESP32-S3-WROOM-1 + BQ24074 power path'],
         ['date', '2026-12-03'],
         ['rev', 'V3'],
         ['comment', 1, 'Charger always connected to the cell; SW4 gates the system rail only.']],
        ['lib_symbols'] + list(libs.values()),
        *body,
        ['sheet_instances', ['path', '/', ['page', '1']]],
        ['embedded_fonts', S.Sym('no')],
    ]
    return tree, draw


def props(ref, value, fp, desc, x, y, w, hide_ref=False, npins=2):
    """Reference/Value/Footprint/Datasheet/Description property block.

    Two-pin vertical parts get their text beside the body, two-pin horizontal parts
    above/below it, and multi-pin parts inside the body, so nothing lands on a label.
    """
    left, right, bottom, top = w
    cx = round(x + (left + right) / 2.0, 2)
    cy = round(y + (top + bottom) / 2.0, 2)
    vertical = (bottom - top) > (right - left)
    out = []
    if npins <= 2 and vertical:
        tx = round(x + right + 1.6, 2)
        rx, ry, vx, vy = tx, cy - 0.9, tx, cy + 2.2
        rjust, vjust = 'left', 'left'
    elif npins <= 2:
        rx, ry, vx, vy = cx, y + top - 1.6, cx, y + bottom + 3.4
        rjust, vjust = 'center', 'center'
    else:
        rx, ry, vx, vy = cx, y + top + 3.2, cx, y + top + 6.6
        rjust, vjust = 'center', 'center'
    out.append(['property', 'Reference', ref,
                ['at', rx, ry, 0]] +
               ([['hide', S.Sym('yes')]] if hide_ref else []) +
               [['show_name', S.Sym('no')], ['do_not_autoplace', S.Sym('no')],
                ['effects', ['font', ['size', 1.27, 1.27]],
                 ['justify', S.Sym(rjust)]]])
    out.append(['property', 'Value', value,
                ['at', vx, vy, 0],
                ['show_name', S.Sym('no')], ['do_not_autoplace', S.Sym('no')],
                ['effects', ['font', ['size', 1.27, 1.27]],
                 ['justify', S.Sym(vjust)]]])
    for key, v in (('Footprint', fp), ('Datasheet', '~'), ('Description', desc)):
        out.append(['property', key, v,
                    ['at', vx, round(vy + 2.54, 2), 0], ['hide', S.Sym('yes')],
                    ['show_name', S.Sym('no')], ['do_not_autoplace', S.Sym('no')],
                    ['effects', ['font', ['size', 1.27, 1.27]]]])
    return out


def instance(ref, lib_id, value, fp, desc, x, y, rot, pins, hide_ref, w):
    node = ['symbol',
            ['lib_id', lib_id],
            ['at', x, y, rot],
            ['unit', 1],
            ['body_style', 1],
            ['exclude_from_sim', S.Sym('no')],
            ['in_bom', S.Sym('no' if hide_ref else 'yes')],
            ['on_board', S.Sym('no' if hide_ref else 'yes')],
            ['in_pos_files', S.Sym('yes')],
            ['dnp', S.Sym('no')],
            ['fields_autoplaced', S.Sym('yes')],
            ['uuid', U()]]
    node += props(ref, value, fp, desc, x, y, w, hide_ref, len(pins))
    for num in sorted(pins):
        node.append(['pin', num, ['uuid', U()]])
    node.append(['instances', ['project', PROJECT,
                               ['path', '/%s' % ROOT_UUID,
                                ['reference', ref], ['unit', 1]]]])
    return node


def wire(a, b):
    return ['wire', ['pts', ['xy', a[0], a[1]], ['xy', b[0], b[1]]],
            ['stroke', ['width', 0], ['type', S.Sym('default')]],
            ['uuid', U()]]


def label(net, pt, ang):
    justify = 'left' if ang in (0, 90) else 'right'
    if net in RAILS:
        return ['global_label', net, ['shape', S.Sym('passive')],
                ['at', pt[0], pt[1], ang],
                ['fields_autoplaced', S.Sym('yes')],
                ['effects', ['font', ['size', 1.27, 1.27]],
                 ['justify', S.Sym(justify), S.Sym('bottom')]],
                ['uuid', U()],
                ['property', 'Intersheetrefs', '${INTERSHEET_REFS}',
                 ['at', pt[0], pt[1], 0], ['hide', S.Sym('yes')],
                 ['show_name', S.Sym('no')], ['do_not_autoplace', S.Sym('no')],
                 ['effects', ['font', ['size', 1.27, 1.27]]]]]
    return ['label', net, ['at', pt[0], pt[1], ang],
            ['fields_autoplaced', S.Sym('yes')],
            ['effects', ['font', ['size', 1.27, 1.27]],
             ['justify', S.Sym(justify), S.Sym('bottom')]],
            ['uuid', U()]]


def text_node(text, x, y, size):
    return ['text', text,
            ['exclude_from_sim', S.Sym('no')],
            ['at', x, y, 0],
            ['effects', ['font', ['size', size, size], ['thickness', 0.3]],
             ['justify', S.Sym('left'), S.Sym('bottom')]],
            ['uuid', U()]]


ROOT_UUID = str(uuid.uuid4())


def write_project():
    """Keep the .kicad_pro root-sheet uuid in sync with the schematic."""
    path = os.path.normpath(os.path.join(HERE, '..', '%s.kicad_pro' % PROJECT))
    if not os.path.isfile(path):
        return
    import json
    with open(path, encoding='utf-8') as f:
        proj = json.load(f)
    proj.setdefault('meta', {})['filename'] = '%s.kicad_pro' % PROJECT
    proj['sheets'] = [[ROOT_UUID, 'Root']]
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(proj, f, indent=2)
        f.write('\n')
    print('updated %s' % path)


def main():
    tree, _ = build()
    with open(OUT_SCH, 'w', encoding='utf-8') as f:
        f.write(S.dump(tree) + '\n')
    print('wrote %s (%d components)' % (OUT_SCH, len(COMPONENTS)))
    write_project()


if __name__ == '__main__':
    main()
