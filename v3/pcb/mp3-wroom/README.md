# V3 board — ESP32-S3-WROOM-1 + BQ24074 power path

Single-sheet KiCad schematic for the "drop the XIAO" version of the player: a bare
`ESP32-S3-WROOM-1` module with a charger that is **always** connected to the cell, and a
power switch that only gates the 3V3 converter.

| File | What it is |
|---|---|
| `mp3-wroom.kicad_sch` | The schematic (KiCad 10, `version 20260306`, 594 × 297 mm sheet) |
| `mp3-wroom.kicad_pro` | Project file (root-sheet uuid matches the schematic) |
| `schematic-preview.png` | Quick render of the same data — KiCad is the real renderer |
| `gen/gen_schematic.py` | Generator: component table, nets, block layout |
| `gen/sexpr.py` | S-expression reader/writer used by the generator |
| `gen/netlist.py` | Netlist extractor (wires + labels + pins), used to verify connectivity |
| `gen/preview.py` | PNG preview + layout collision check |
| `gen/validate.py` | Structural check against KiCad's own parser rules (see below) |

---

## Why this replaces the XIAO

On the XIAO the cell hangs off the `BAT` pads through `SW4`, and the on-board SGM40567
charger is fed from the same `VBUS` that turns on the `SGM6029` buck. So:

* switch **open** → charger has no cell → no charging;
* USB plugged in → VBUS → buck → 3V3, whatever the switch does → the device is powered.

This board separates the two jobs instead:

```
USB-C ─ F1 ─┬─────────────► BQ24074 IN            OUT ──► VSYS ──[SW4]──► VSYS_SW ──► TPS63031 ──► +3V3
            │                 │  │                                                   (buck-boost)
            └── R7+LED ◄── ~CHG │  └─ BAT ──────────────────────────────► cell (+)          └─► ESP32-S3,
                              (charging)                                          OLED, SD, PCM5102A
```

* `BAT` is wired straight to the cell — **charging never depends on `SW4`**.
* `OUT` is the system rail; `SW4` sits between it and the 3V3 converter. Switch off means
  the converter, the module and every peripheral are unpowered, and the cell still charges.
* Because `SW4` is after the charger, USB-in while switched off cannot power the player:
  the only thing alive is the charger and the red LED.

| SW4 | USB-C | Cell | Board |
|---|---|---|---|
| off | out | on charger, idle | dead (a few µA) |
| off | in | **charging** | dead — charger only, red LED on |
| on | out | discharging | running |
| on | in | **charging** (DPPM shares input) | running, single USB-C port flashes + charges |

---

## Charger settings (U1, BQ24074RGT)

| Pin | Net | Why |
|---|---|---|
| `IN` (13) | `VBUS_F` (VBUS through F1) | 0.75 A polyfuse + 10 µF / 100 nF |
| `TS` (1) | 10 k to GND (`R3`) | no NTC fitted; the datasheet's "no thermistor" resistor |
| `~CE` (4) | GND | charging always enabled |
| `EN2` / `EN1` (5/6) | `VBUS_F` / GND | EN2=1, EN1=0 → input limit set by `ILIM` |
| `ILIM` (12) | 3.3 k (`R5`) | 1525–1610 AΩ / 3.3 k = **462–488 mA** input budget (system + charge) |
| `ISET` (16) | 3.0 k (`R4`) | 890 AΩ (797–975) / 3.0 k = **265–325 mA**, nominal **297 mA** (≈0.5 C for 600 mAh) |
| `ITERM` (15) | 3.0 k (`R6`) | (3.0 k × 0.03 A) / 3.0 k = **30 mA** termination |
| `TMR` (14) | GND | safety timers disabled (populate a resistor instead if you want them) |
| `~PGOOD` (7) | — | no-connect, open drain unused |
| `~CHG` (9) | LED1 (red) + `R7` 1 k to `VBUS_F` | lit while charging; off when done |
| `OUT` (10/11) | `VSYS` + 10 µF (`C3`) | system rail, DPPM + battery supplement |
| `BAT` (2/3) | `VBAT` + 10 µF (`C4`) | cell, permanently connected |

## 3V3 rail (U2, TPS63031DSK)

Buck-boost, so it holds 3.3 V over the whole cell range (3.0–4.2 V) and the 5 V input from
USB. `VIN`/`VINA`/`EN` on `VSYS_SW`, `PS/SYNC` to GND (power-save, ~30 µA quiescent),
`FB` tied to `VOUT` (fixed 3.3 V part), 1.5 µH (`L1`), 10 µF in, 2 × 10 µF out, 100 nF on
`VINA`, `R21` 100 k pulls `VSYS_SW` down so `EN` cannot float when the switch is open.
Good for 800 mA in step-down — the module (≈350 mA peak), OLED, microSD and DAC fit easily.

## Battery sense

`R8`/`R9` 100 k / 100 k + `C5` 100 nF → `IO11` (`VBAT_SENSE`), 2.10 V at 4.2 V.
Same divider as V2, just on a real GPIO.

## I2C

`R22`/`R23` 4.7 k pull `I2C_SDA`/`I2C_SCL` to +3V3, as on V2 — the OLED module may
bring its own pull-ups, which just puts 2.35 k in parallel. Still safe at 400 kHz.

---

## Firmware pin map (unchanged where it matters)

| Net | GPIO | WROOM pin | Peripheral |
|---|---|---|---|
| `I2S_BCLK` | IO4 | 4 | PCM5102A `BCK` |
| `I2S_LRC` | IO2 | 38 | PCM5102A `LRCK` |
| `I2S_DOUT` | IO3 | 15 | PCM5102A `DIN` |
| `I2C_SDA` / `I2C_SCL` | IO5 / IO6 | 5 / 6 | OLED (4-pin header) |
| `SD_SCK` / `SD_MISO` / `SD_MOSI` | IO7 / IO8 / IO9 | 7 / 12 / 17 | microSD SPI |
| `SD_CS` | IO10 | 18 | microSD `DAT3/CD` |
| `VBAT_SENSE` | IO11 | 19 | battery divider |
| `BTN_ADC` | IO1 | 39 | 3-button resistor ladder |
| `USB_D-` / `USB_D+` | IO19 / IO20 | 13 / 14 | USB-C (native USB, flashing) |
| `EN_MCU` / `BOOT` | EN / IO0 | 3 / 27 | RESET / BOOT buttons |
| `DAC_OUT_L/R` | — | — | PCM5102A outputs → 10 µF → 47 R → jack |

Changes the old sketch needs:

```c
#define SD_CS     10   // was 44 (UART0 RX on the XIAO; now a normal GPIO)
// VBAT_SENSE is on IO11; the rest of the pin map is identical to mp3-xiao-firmware.ino
```

`IO43`/`IO44` are left as `TXD0`/`RXD0` no-connects here, so UART0 stays available for
debug — that is the one deliberate difference from the V2 layout, which used them for
`SD_CS`/`VBAT_SENSE`.

---

## BOM

80 % of the passives are the 0805 hand-solder footprints already used in V2.

| Ref | Value | Part | Package / footprint |
|---|---|---|---|
| U1 | BQ24074 | charger + power path | VQFN-16 3×3 (`QFN-16-1EP_3x3mm_P0.5mm`) |
| U2 | TPS63031DSK | 3.3 V buck-boost | WSON-10 2.5×2.5 |
| U3 | ESP32-S3-WROOM-1 | MCU module (N4/N8, PCB antenna) | `RF_Module:ESP32-S3-WROOM-1` |
| U4 | PCM5102A | I2S DAC | TSSOP-20 |
| J1 | USB-C 16P | charge + USB 2.0 data | `USB_C_Receptacle_HRO_TYPE-C-31-M-12` |
| J2 | microSD | card socket | `microSD_HC_Hirose_DM3AT-SF-PEJM5` |
| J3 | OLED | 4-pin I²C header | 1×04 2.54 mm |
| J4 | PJ-320D | 3.5 mm jack | `Jack_3.5mm_KoreanHropartsElec_PJ-320D-4A_Horizontal` |
| BT1 | LiPo 600 mAh | **protected** 503040 cell | JST-PH 2.0 |
| F1 | 0.75 A | polyfuse | 1206 |
| L1 | 1.5 µH | ≥1 A saturating | 3×3 mm |
| LED1 | red | charge indicator | 0805 |
| SW1–SW3 | — | TL3342 tact switches | `SW_SPST_TL3342` |
| SW4 | — | power slide switch | MSK12C02 (from the V2 library) |
| SW5/SW6 | — | RESET / BOOT | `SW_SPST_TL3342` |
| R1, R2 | 5.1 k | USB-C CC pull-downs | 0805 |
| R3 | 10 k | `TS` | 0805 |
| R4 | 3.0 k | `ISET` (297 mA) | 0805, 1 % |
| R5 | 3.3 k | `ILIM` (488 mA) | 0805, 1 % |
| R6 | 3.0 k | `ITERM` (30 mA) | 0805, 1 % |
| R7 | 1 k | charge LED | 0805 |
| R8, R9 | 100 k | battery divider | 0805 |
| R10 | 100 k | button-ladder pull-down | 0805 |
| R11–R13 | 10 k | button ladder | 0805 |
| R14–R17 | 10 k | PCM5102A `FMT`/`FLT`/`DEMP` straps, `XSMT` pull-up | 0805 |
| R18 | 10 k | `EN` pull-up | 0805 |
| R19, R20 | 47 R | jack series resistors | 0805 |
| R21 | 100 k | `EN` pull-down on `VSYS_SW` | 0805 |
| R22, R23 | 4.7 k | I²C pull-ups | 0805 |
| C1, C3, C4, C6, C8, C9, C11, C16, C17 | 10 µF | 0805 X5R/X7R ≥ 6.3 V | 0805 |
| C2, C5, C7, C12, C19, C20, C21 | 100 nF | 0805 | 0805 |
| C10, C13, C18 | 1 µF | 0805 | 0805 |
| C14, C15 | 2.2 µF | PCM5102A flying cap / VNEG (datasheet value) | 0805 |

Full net list, if you want to check the sheet:

```bash
python3 gen/netlist.py mp3-wroom.kicad_sch
```

Key power nets as extracted from the generated file:

```
+3V3     : C8 C9 C11 C12 C13 C19 C20 J2.VDD J3.2 R11 R17 R18 SW3.1 U2.FB U2.VOUT U3.3V3 U4.AVDD U4.CPVDD U4.DVDD
VBUS     : F1.1 J1.VBUS(A4/A9/B4/B9)
VBUS_F   : C1 C2 F1.2 R7.1 U1.EN2 U1.IN
VBAT     : BT1.+ C4 R8 U1.BAT(2,3)
VSYS     : C3 SW4.B U1.OUT(10,11)
VSYS_SW  : C6 C7 R21 SW4.A U2.EN U2.VIN U2.VINA
GND      : everything else, incl. U1.CE, U1.TMR, U2.PS/SYNC, PCM5102A SCK (SCK-to-GND = internal PLL)
```

---

## Component audit against the datasheets

Every external part was checked against its IC's typical-application circuit:

| IC | Datasheet requirement | On this sheet |
|---|---|---|
| BQ24074 | `IN` ≥ 1 µF, `OUT` 4.7–47 µF, `BAT` 4.7–47 µF, `TS` 10 k when no NTC, `ISET`/`ILIM`/`ITERM` resistors, `TMR`/`CE` tied off | C1 10 µF + C2 100 nF, C3 10 µF, C4 10 µF, R3 10 k, R4/R5/R6, TMR + CE to GND |
| TPS63031 | `VIN` ≥ 4.7 µF, `VINA` ≤ 0.22 µF, `VOUT` 2 × 10 µF, L 1.5–4.7 µH, `FB` → `VOUT` (fixed 3.3 V), `PS/SYNC` low for power save | C6 10 µF, C7 100 nF, C8+C9 10 µF, L1 1.5 µH, `FB` to +3V3, `PS/SYNC` to GND |
| ESP32-S3-WROOM-1 | 10 µF + 100 nF on 3V3, `EN` RC | C11 10 µF + C12 100 nF, R18 10 k + C10 1 µF |
| PCM5102A | 2.2 µF between `CAPP`/`CAPM`, 2.2 µF on `VNEG`, `LDOO` decoupling, 100 nF per supply pin, `SCK` low = internal PLL, `XSMT` high = unmuted | C14 2.2 µF, C15 2.2 µF, C18 1 µF, C19/C20/C21 100 nF, `SCK`→GND, R17 10 k to +3V3 |
| microSD | 3.3 V + local decoupling | C13 1 µF |
| USB-C | 5.1 k Rd on CC1/CC2 | R1, R2 |

Values that depend on a formula:

* `I_CHG = K_ISET / R_ISET` = 890 / 3.0 k ≈ 297 mA
* `I_IN = K_ILIM / R_ILIM` = 1525…1610 / 3.3 k ≈ 462…488 mA
* `I_TERM = 0.03 A × R_ITERM / R_ISET` = 0.03 × 3.0 k / 3.0 k = 30 mA
* Charge LED: (5 V − 2 V) / 1 k ≈ 3 mA
* `EN` RC: 10 k × 1 µF = 10 ms
* Battery divider: 4.2 V × 100 k/(100 k + 100 k) = 2.10 V at the ADC, 21 µA drain
* Button ladder taps: 3.3 V / ~2.0 V / ~1.0 V (10 k/10 k/10 k, 100 k pull-down) — three
  clearly separated ADC windows, same network as V2

## Open items / things I did not do

* **No ERC run.** KiCad is not installed in this environment, so the sheet was never opened
  in Eeschema. What *was* checked: the file parses with a strict S-expression reader, every
  symbol pin has exactly one net (or an explicit no-connect), all `lib_id`s exist in
  `lib_symbols`, the layout has no overlapping bodies/labels (`gen/preview.py` reports
  0 collisions) and the extracted net list matches the intended connections above.
* **Two KiCad load failures were found and fixed after the first push** — the file is
  written by a script, not by Eeschema, so it has to obey the parser's rules exactly:
  * `Invalid symbol unit name prefix …` — the per-unit child symbols inside `lib_symbols`
    (`R_0_1`, `USB_C_Receptacle_USB2.0_16P_1_1`, …) must **not** carry the library
    nickname; KiCad matches them against the item name alone. `gen/validate.py` now checks
    every unit name against that rule.
  * Derived symbols (`(extends …)`) are written out **resolved**, with the parent's
    attributes and drawing copied in and the unit names renamed to the symbol itself —
    which is what KiCad saves in a schematic's own symbol cache. The V2 sheet, saved by
    Eeschema, has a flat `Audio:PCM5102A` and no `extends` anywhere; this file now matches
    that structure exactly, and the validator flags any leftover `extends`.
* **No on-board battery protection.** As in V2, the cell must be the protected type (the
  503040 packs with the little PCM tab). If yours is bare, add a DW01A + dual FET.
* **No ESD/TVS** on VBUS or D+/D−. Add a USBLC6-2SC6 and a 5 V TVS if you want a rugged
  front end; it costs two tiny parts.
* **Audio coupling caps kept at V2's 10 µF** into 47 R + 32 Ω, which rolls off around
  200 Hz. If the bass bothers you, change `C16`/`C17` to 100–220 µF (or drop `R19`/`R20`).
  (The PCM5102A itself does not need DC blocking; the caps are there because the output sits
  at mid-rail.)
* **Footprints are proposals.** `SW4`'s MSK12C02 and the JST-PH land patterns come from the
  V2 libraries; everything else is a stock KiCad footprint.
* **No PCB.** This is the schematic only — no netclasses, no placement, no layout.

## Regenerating

```bash
KICAD_SYMBOLS=/usr/share/kicad/symbols python3 gen/gen_schematic.py   # writes the .kicad_sch
python3 gen/validate.py mp3-wroom.kicad_sch                           # parser-rule check
python3 gen/netlist.py mp3-wroom.kicad_sch                            # dump the netlist
python3 gen/preview.py preview.png                                    # needs Pillow
```

`gen_schematic.py` holds three tables that describe the whole board — `COMPONENTS`
(ref, symbol, value, footprint), `NETS` (ref + pin number → net) and `BLOCKS` (which
components go in which sheet block, in signal order). Change those and the sheet,
the preview and the netlist all follow.
