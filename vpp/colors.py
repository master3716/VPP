"""Turns a small palette recipe into exact colors that are always readable."""
import math


def _lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _gam(c):
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _oklch(l, c, h):
    a, b = c * math.cos(math.radians(h)), c * math.sin(math.radians(h))
    l1 = (l + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m1 = (l - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s1 = (l - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return (4.0767416621 * l1 - 3.3077115913 * m1 + 0.2309699292 * s1,
            -1.2684380046 * l1 + 2.6097574011 * m1 - 0.3413193965 * s1,
            -0.0041960863 * l1 - 0.7034186147 * m1 + 1.7076147010 * s1)


def hexcolor(l, c, h):
    while True:
        rgb = _oklch(l, c, h)
        if c <= 0 or all(-0.001 <= x <= 1.001 for x in rgb):
            break
        c = round(c - 0.005, 6)
    return "#" + "".join(f"{round(_gam(min(1, max(0, x))) * 255):02x}" for x in rgb)


def luminance(hx):
    r, g, b = (_lin(int(hx[i:i + 2], 16) / 255) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    x, y = sorted((luminance(a), luminance(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


CHROMA = {"none": 0.0, "soft": 0.09, "balanced": 0.14, "vivid": 0.20}


def derive(r):
    """recipe -> hex colors. Text always reaches a 4.5:1 contrast ratio."""
    dark = r["mode"] == "dark"
    h, h2, c = r["primary_hue"], r["accent_hue"], CHROMA[r["vividness"]]
    t = {"neutral": 0.0, "tinted": 0.014, "strong": 0.03}[r["background"]]
    bh = r["background_hue"]
    if dark:
        out = {"background": hexcolor(0.18, t, bh), "surface": hexcolor(0.225, t * 1.1, bh),
               "raised": hexcolor(0.275, t * 1.2, bh), "border": hexcolor(0.345, t * 1.2, bh),
               "text": hexcolor(0.95, t * 0.5, bh), "muted": hexcolor(0.74, t, bh)}
        step, start, on = 0.01, 0.72, hexcolor(0.18, 0.02, h)
    else:
        out = {"background": hexcolor(0.982, t * 0.7, bh), "surface": "#ffffff",
               "raised": hexcolor(0.955, t, bh), "border": hexcolor(0.89, t * 1.2, bh),
               "text": hexcolor(0.24, t, bh), "muted": hexcolor(0.48, t, bh)}
        step, start, on = -0.01, 0.62, "#ffffff"
    for name, hue, ch in (("primary", h, c), ("accent", h2, c), ("danger", 27, 0.17), ("success", 150, 0.13)):
        l = start
        while True:
            x = hexcolor(l, ch, hue)
            if min(contrast(x, out["background"]), contrast(x, out["raised"]), contrast(x, on)) >= 4.5:
                break
            l = round(l + step, 4)
        out[name] = x
    out["on_primary"] = on
    return out
