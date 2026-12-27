"""Draws every V++ brand file from one set of shapes and colors. Run: python brand/make_brand.py"""
from pathlib import Path

HERE = Path(__file__).parent
INK, DEEP, PURPLE, FUR, BRIGHT, LILAC, PALE = "#160a2b", "#2a1052", "#4b2191", "#7443cf", "#a878ff", "#d9c4ff", "#f3ebff"
SKIN, PAW, GOLD = "#25103f", "#40207a", "#ffcf5c"


def svg(w, h, body, title, box=None):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{box or f"0 0 {w} {h}"}" width="{w}" height="{h}" role="img" aria-label="{title}">\n'
            f"<title>{title}</title>\n{body}\n</svg>\n")


def plus(x, y, r, t, color):
    return f'<path d="M{x - r} {y}H{x + r}M{x} {y - r}V{y + r}" stroke="{color}" stroke-width="{t}" stroke-linecap="round" fill="none"/>'


# ---- logo: a shield, for the gate, that points down like the V inside it ----
def mark(shield=DEEP, edge=FUR, v=PALE, p=BRIGHT):
    return f'''<path d="M58 52H342Q364 52 364 76V196C364 286 296 342 200 376C104 342 36 286 36 196V76Q36 52 58 52Z" fill="{shield}" stroke="{edge}" stroke-width="16" stroke-linejoin="round"/>
<path d="M90 126L166 284L230 152" fill="none" stroke="{v}" stroke-width="46" stroke-linecap="round" stroke-linejoin="round"/>
{plus(270, 228, 26, 18, p)}
{plus(304, 146, 26, 18, p)}'''


# ---- mascot ----
def head(x=200, y=170, eyes="open", mouth="smile"):
    eye = {
        "open": f'''<g fill="{PALE}"><ellipse cx="-31" cy="0" rx="19" ry="22"/><ellipse cx="31" cy="0" rx="19" ry="22"/></g>
<g fill="{GOLD}"><circle cx="-28" cy="2" r="14"/><circle cx="28" cy="2" r="14"/></g>
<g fill="{INK}"><circle cx="-27" cy="3" r="8.5"/><circle cx="27" cy="3" r="8.5"/></g>
<g fill="#fff"><circle cx="-31" cy="-3" r="4"/><circle cx="23" cy="-3" r="4"/></g>''',
        "happy": f'<path d="M-46 5Q-31 -17 -16 5M16 5Q31 -17 46 5" stroke="{PALE}" stroke-width="7" fill="none" stroke-linecap="round"/>',
        "hidden": "",
    }[eyes]
    lips = {
        "smile": f'<path d="M-24 47Q0 69 24 47" stroke="{PALE}" stroke-width="6" fill="none" stroke-linecap="round"/>',
        "laugh": f'<path d="M-25 44Q0 50 25 44Q20 73 0 73Q-20 73 -25 44Z" fill="{PALE}"/><path d="M-14 65Q0 56 14 65Q9 73 0 73Q-9 73 -14 65Z" fill="{BRIGHT}"/>',
        "oops": f'<path d="M-18 56Q-9 46 0 55T18 54" stroke="{PALE}" stroke-width="6" fill="none" stroke-linecap="round"/>',
    }[mouth]
    return f'''<g transform="translate({x} {y})">
<g fill="{FUR}"><circle cx="-96" cy="8" r="31"/><circle cx="96" cy="8" r="31"/></g>
<g fill="{SKIN}"><circle cx="-98" cy="9" r="19"/><circle cx="98" cy="9" r="19"/></g>
<path d="M-94 14C-98 -56 -54 -98 0 -98C54 -98 98 -56 94 14C90 66 48 92 0 92C-48 92 -90 66 -94 14Z" fill="{FUR}"/>
<path d="M-20 -95Q-13 -122 2 -118Q-2 -110 4 -106Q14 -116 24 -108Q14 -104 18 -94Z" fill="{FUR}"/>
<path d="M-74 -20L-100 34L-84 32L-90 62L-70 56L-66 82L-40 70L-24 92H24L40 70L66 82L70 56L90 62L84 32L100 34L74 -20Z" fill="{LILAC}" stroke="{LILAC}" stroke-width="6" stroke-linejoin="round"/>
<path d="M-58 -26C-34 -36 -12 -24 0 -10C12 -24 34 -36 58 -26C72 -2 66 32 48 54C36 78 18 86 0 86C-18 86 -36 78 -48 54C-66 32 -72 -2 -58 -26Z" fill="{SKIN}"/>
<path d="M-72 -26C-66 -56 -24 -58 0 -20C24 -58 66 -56 72 -26" fill="none" stroke="{PALE}" stroke-width="19" stroke-linecap="round" stroke-linejoin="round"/>
{eye}
<path d="M-7 27Q0 23 7 27Q5 35 0 35Q-5 35 -7 27Z" fill="{LILAC}"/>
{lips}
</g>'''


def limb(d, w=34, c=FUR):
    return f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"/>'


def hand(x, y, r=19):
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="{PAW}"/>'


def covering(x, y):
    """A hand over an eye, with fingers."""
    fingers = "".join(limb(f"M{x + d} {y - 4}V{y - 26 - (d == 0) * 5}", 13, PAW) for d in (-15, 0, 15))
    lines = "".join(f'<path d="M{x + d} {y - 24}V{y - 4}" stroke="{SKIN}" stroke-width="3" stroke-linecap="round"/>' for d in (-7.5, 7.5))
    return f'<ellipse cx="{x}" cy="{y}" rx="25" ry="21" fill="{PAW}"/>{fingers}{lines}'


def body():
    return f'''{limb("M262 404C340 420 372 366 352 312C338 276 300 290 308 318", 19, PURPLE)}
<path d="M200 236C264 236 288 320 284 380C282 428 244 440 200 440C156 440 118 428 116 380C112 320 136 236 200 236Z" fill="{FUR}"/>
<path d="M200 268C238 268 250 330 248 376C246 414 226 424 200 424C174 424 154 414 152 376C150 330 162 268 200 268Z" fill="{LILAC}"/>
<path d="M178 326L200 372L222 326" fill="none" stroke="{PURPLE}" stroke-width="13" stroke-linecap="round" stroke-linejoin="round"/>'''


def feet():
    return f'''{limb("M140 392Q104 410 118 436", 40)}{limb("M260 392Q296 410 282 436", 40)}
<g fill="{PAW}"><ellipse cx="112" cy="444" rx="35" ry="16"/><ellipse cx="288" cy="444" rx="35" ry="16"/></g>'''


def hello():
    return f'''{body()}{feet()}
{limb("M136 290Q98 320 112 366")}{hand(114, 372)}
{limb("M264 290Q326 276 336 208")}{hand(338, 200, 21)}
{head(eyes="open", mouth="laugh")}
{plus(340, 132, 15, 11, BRIGHT)}{plus(376, 96, 12, 9, LILAC)}'''


def guard():
    small = f'<g transform="translate(110 262) scale(.45)">{mark()}</g>'
    return f'''{body()}{feet()}
{limb("M136 290Q86 304 104 344")}{limb("M264 290Q314 304 296 344")}
{small}{hand(112, 340)}{hand(288, 340)}
{head(eyes="open", mouth="smile")}'''


def oops():
    return f'''{body()}{feet()}
{head(eyes="hidden", mouth="oops")}
{limb("M134 296Q50 270 152 176", 32)}{limb("M266 296Q350 270 248 176", 32)}
{covering(166, 170)}{covering(234, 170)}'''


def text(x, y, s, size, color, weight=800):
    return f'<text x="{x}" y="{y}" font-family="Outfit, Inter, Segoe UI, Arial, sans-serif" font-size="{size}" font-weight="{weight}" fill="{color}">{s}</text>'


def main():
    f = {
        "logo.svg": svg(400, 400, mark(), "V++ logo", "20 34 360 352"),
        "vee.svg": svg(400, 480, hello(), "Vee, the V++ monkey, waving", "50 40 360 430"),
        "vee-guard.svg": svg(400, 480, guard(), "Vee holding the V++ shield", "50 40 360 430"),
        "vee-oops.svg": svg(400, 480, oops(), "Vee covering her eyes", "50 40 360 430"),
        "vee-face.svg": svg(400, 400, head(200, 200, "open", "laugh"), "Vee's face", "66 66 268 236"),
    }
    for name, s in f.items():
        for folder in (HERE, HERE.parent / "docs" / "images"):  # the docs keep their own copy next to the script
            (folder / name).write_text(s, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
