"""The characters of Course Hunter, drawn once and used in the slides and in the dashboard."""

INK, YELLOW, CORAL, TEAL, SKY, LIGHT = "#10243E", "#FFD233", "#FF5C39", "#12B5A6", "#CDEBFF", "#FBFDFF"
SKIN, HAIR = "#F6BE93", "#5A2A4B"
LINE = f'stroke="{INK}" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"'


def limb(d, color, width=26):
    """A thick line with an ink outline: arms, legs, handles."""
    ends = 'fill="none" stroke-linecap="round" stroke-linejoin="round"'
    return (f'<path d="{d}" {ends} stroke="{INK}" stroke-width="{width + 16}"/>'
            f'<path d="{d}" {ends} stroke="{color}" stroke-width="{width}"/>')


def eyes(x1, x2, y, r=34, look=(8, 4), lid=None):
    out = ""
    for x in (x1, x2):
        out += (f'<circle cx="{x}" cy="{y}" r="{r}" fill="{LIGHT}" {LINE}/>'
                f'<circle cx="{x + look[0]}" cy="{y + look[1]}" r="{r * .5:.0f}" fill="{INK}"/>'
                f'<circle cx="{x + look[0] + r * .18:.0f}" cy="{y + look[1] - r * .2:.0f}" r="{r * .16:.0f}" fill="{LIGHT}"/>')
        if lid:  # a tired eyelid over the upper half
            out += f'<path d="M{x - r} {y} A{r} {r} 0 0 1 {x + r} {y} Z" fill="{lid}" {LINE}/>'
    return out


def hunter(caught=False):
    """The agent: explorer hat, big eyes and a net. caught=True holds the net low, full and proud."""
    hat = (f'<path d="M150 116 C150 26 310 26 310 116 Z" fill="{YELLOW}" {LINE}/>'
           f'<path d="M161 78 H299 L310 112 H150 Z" fill="{CORAL}" {LINE}/>'
           f'<ellipse cx="230" cy="122" rx="142" ry="23" fill="{YELLOW}" {LINE}/>')
    body = (f'<path d="M112 178 C112 118 348 118 348 178 V318 C348 412 112 412 112 318 Z" fill="{TEAL}" {LINE}/>'
            f'<path d="M112 306 L348 306" stroke="{INK}" stroke-width="30"/><path d="M112 306 L348 306" stroke="{YELLOW}" stroke-width="14"/>'
            f'<rect x="206" y="286" width="48" height="40" rx="9" fill="{CORAL}" {LINE}/>')
    smile = f'<path d="M196 236 Q230 {282 if caught else 268} 264 236 Z" fill="{INK}" {LINE}/><path d="M212 252 Q230 266 248 252" fill="{CORAL}" stroke="none"/>'
    legs = limb("M180 388 V440", TEAL) + limb("M280 388 V440", TEAL)
    boots = "".join(f'<path d="M{x} 432 H{x + 48} Q{x + 82} 436 {x + 80} 466 H{x} Z" fill="{CORAL}" {LINE}/>' for x in (158, 258))
    if caught:
        net, arms = "", limb("M116 250 Q60 250 66 180", TEAL) + limb("M344 250 Q400 250 394 180", TEAL)
    else:
        net = (limb("M424 326 L500 96", "#C98A3D", 14)
               + f'<path d="M448 84 C462 190 560 220 594 118 Z" fill="{LIGHT}" fill-opacity=".85" {LINE}/>'
               + f'<path d="M478 100 L528 184 M516 106 L566 168 M560 112 L500 172 M520 104 L472 142" stroke="{INK}" stroke-width="4" fill="none"/>'
               + f'<ellipse cx="521" cy="100" rx="76" ry="22" transform="rotate(12 521 100)" fill="{SKY}" {LINE}/>')
        arms = limb("M116 250 Q58 262 62 318", TEAL) + limb("M344 262 Q410 290 442 262", TEAL)
    width = 460 if caught else 620
    return svg(width, 480, legs + boots + net + arms + body + hat + eyes(188, 272, 188) + smile
               + f'<circle cx="146" cy="232" r="13" fill="{CORAL}"/><circle cx="314" cy="232" r="13" fill="{CORAL}"/>')


def chair(caught=False, color=CORAL):
    """The free seat everybody wants. It runs, until it is caught."""
    back = f'<rect x="118" y="34" width="176" height="178" rx="42" fill="{color}" {LINE}/>'
    seat = f'<rect x="92" y="206" width="236" height="50" rx="25" fill="{color}" {LINE}/>'
    if caught:
        legs = "".join(limb(f"M{x} 250 V336", color, 20) for x in (128, 292))
        shoes = "".join(shoe(x, 330) for x in (112, 276))
        mouth, sweat = f'<path d="M176 152 Q206 184 236 152" fill="none" {LINE}/>', ""
    else:
        legs = (limb("M128 250 L92 300 L38 288", color, 20) + limb("M190 252 L172 336", color, 20)
                + limb("M252 252 L300 304 L286 360", color, 20) + limb("M296 250 L358 282 L392 250", color, 20))
        shoes = shoe(8, 276, -58) + shoe(154, 330) + shoe(268, 352, 12) + shoe(378, 236, -38)
        mouth = f'<ellipse cx="206" cy="166" rx="18" ry="22" fill="{INK}"/><ellipse cx="206" cy="176" rx="10" ry="8" fill="{YELLOW}"/>'
        sweat = "".join(f'<path d="M{x} {y} q-15 24 0 32 q15 -8 0 -32 Z" fill="{SKY}" stroke="{INK}" stroke-width="6" stroke-linejoin="round"/>'
                        for x, y in ((92, 30), (64, 78)))
    return svg(456, 368 if caught else 400, legs + shoes + back + seat + eyes(170, 242, 104, 30, (0, 6) if caught else (-9, 2)) + mouth + sweat)


def shoe(x, y, turn=0):
    return (f'<g transform="rotate({turn} {x + 20} {y + 14})"><path d="M{x} {y} H{x + 28} Q{x + 60} {y + 6} {x + 60} {y + 32} H{x} Z" '
            f'fill="{LIGHT}" {LINE}/></g>')


def student(happy=False):
    """She just wants the course. Tired in front of the full course, or happy with a seat."""
    shirt = SKY if happy else YELLOW
    hair_back = f'<circle cx="230" cy="52" r="44" fill="{HAIR}" {LINE}/><path d="M112 190 C96 60 364 60 348 190 V262 H112 Z" fill="{HAIR}" {LINE}/>'
    neck = f'<path d="M204 250 V350 H256 V250 Z" fill="{SKIN}" {LINE}/>'
    face = f'<path d="M136 172 C136 110 324 110 324 172 V206 C324 296 136 296 136 206 Z" fill="{SKIN}" {LINE}/>'
    fringe = f'<path d="M132 182 C132 96 328 96 328 182 C290 176 262 158 246 134 C222 164 180 180 132 182 Z" fill="{HAIR}" {LINE}/>'
    torso = f'<path d="M92 470 V382 C92 306 368 306 368 382 V470 Z" fill="{shirt}" {LINE}/>'
    if happy:
        mouth = f'<path d="M202 244 Q230 280 258 244 Z" fill="{INK}" {LINE}/>'
        look = eyes(190, 270, 212, 22, (0, 0))
        front = limb("M106 390 Q40 350 52 262", shirt) + limb("M354 390 Q420 350 408 262", shirt)
        front += f'<circle cx="52" cy="250" r="22" fill="{SKIN}" {LINE}/><circle cx="408" cy="250" r="22" fill="{SKIN}" {LINE}/>'
    else:
        mouth = f'<path d="M210 262 Q230 246 250 262" fill="none" {LINE}/>'
        look = eyes(190, 270, 212, 22, (0, 6), SKIN) + "".join(
            f'<path d="M{x - 14} 243 Q{x} 250 {x + 14} 243" fill="none" stroke="{HAIR}" stroke-width="5" stroke-linecap="round"/>' for x in (190, 270))
        front = (f'<path d="M112 352 H348 Q358 352 360 362 L372 470 H88 L100 362 Q102 352 112 352 Z" fill="{SKY}" {LINE}/>'
                 f'<circle cx="230" cy="412" r="15" fill="{INK}"/><path d="M62 470 H398" {LINE} fill="none"/>')
    return svg(460, 480, hair_back + neck + torso + face + look + mouth + fringe + front)


def judge():
    """The separate examiner in the lab: an owl with glasses and a checklist."""
    body = (f'<path d="M96 60 L150 92 H290 L344 60 V290 C344 420 96 420 96 290 Z" fill="{CORAL}" {LINE}/>'
            f'<path d="M150 270 C150 220 290 220 290 270 V320 C290 384 150 384 150 320 Z" fill="{YELLOW}" {LINE}/>')
    face = eyes(168, 272, 164, 46, (0, 4)) + f'<path d="M214 164 H226" {LINE}/><path d="M204 200 H236 L220 230 Z" fill="{YELLOW}" {LINE}/>'
    feet = "".join(f'<path d="M{x} 380 v34 M{x - 20} 418 h40" {LINE} fill="none"/>' for x in (184, 256))
    board = (f'<rect x="318" y="232" width="126" height="164" rx="14" fill="{LIGHT}" {LINE}/><rect x="354" y="216" width="54" height="30" rx="9" fill="{TEAL}" {LINE}/>'
             + "".join(f'<path d="M340 {y} l10 11 l18 -22" fill="none" stroke="{TEAL}" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"/>'
                       f'<path d="M384 {y} H424" {LINE}/>' for y in (278, 318, 358)))
    wings = limb("M112 230 Q50 262 70 322", CORAL) + limb("M330 250 Q352 262 352 300", CORAL)
    return svg(460, 440, feet + wings + body + face + board)


def place(name, height, flip=False, label=None):
    """One character at a given height. flip=True makes it face left."""
    drawing = CAST[name]
    _, _, width, tall = (float(n) for n in drawing.split('viewBox="')[1].split('"')[0].split())
    scale = height / tall
    inside = drawing.split(">", 1)[1].rsplit("</svg>", 1)[0]
    turn = f"translate({width * scale:.0f} 0) scale({-scale:.4f} {scale:.4f})" if flip else f"scale({scale:.4f})"
    described = f'aria-label="{label}"' if label else 'data-alt="decorative"'
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width * scale:.0f} {height}" width="{width * scale:.0f}" '
            f'height="{height}" {described}><g transform="{turn}">{inside}</g></svg>')


def svg(width, height, inside):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">{inside}</svg>'


CAST = {"hunter": hunter(), "hunter_caught": hunter(True), "chair": chair(), "chair_caught": chair(True),
        "student": student(), "student_happy": student(True), "judge": judge()}
