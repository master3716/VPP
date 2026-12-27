"""Styles and palettes that ship with the language, plus the shape of every open word."""

HUES = list(range(0, 360, 15))
STYLE_FIELDS = {
    "radius": [0, 2, 4, 8, 12, 16, 24, 999],
    "font": ["system", "humanist", "geometric", "rounded", "serif", "slab", "mono", "pixel"],
    "weight": [400, 500, 600, 700, 800],
    "density": ["compact", "cozy", "roomy"],
    "border": [0, 1, 2, 3],
    "shadow": ["none", "soft", "lifted", "hard", "glow"],
    "fill": ["solid", "soft", "outline"],
    "case": ["normal", "upper", "lower"],
    "tracking": ["tight", "normal", "wide"],
}
PALETTE_FIELDS = {
    "mode": ["light", "dark"],
    "primary_hue": HUES,
    "accent_hue": HUES,
    "vividness": ["none", "soft", "balanced", "vivid"],
    "background": ["neutral", "tinted", "strong"],
    "background_hue": HUES,
}


def _s(radius, font, weight, density, border, shadow, fill, case="normal", tracking="normal"):
    return dict(radius=radius, font=font, weight=weight, density=density, border=border,
                shadow=shadow, fill=fill, case=case, tracking=tracking)


def _p(mode, primary, accent, vivid, bg, bgh):
    return dict(mode=mode, primary_hue=primary, accent_hue=accent, vividness=vivid,
                background=bg, background_hue=bgh)


STYLES = {
    "plain": _s(8, "system", 600, "cozy", 1, "none", "solid"),
    "apple": _s(12, "system", 600, "cozy", 0, "soft", "solid", tracking="tight"),
    "pill": _s(999, "geometric", 600, "cozy", 0, "none", "solid"),
    "brutalist": _s(0, "mono", 800, "cozy", 3, "hard", "solid", case="upper"),
    "paper": _s(4, "serif", 600, "roomy", 1, "soft", "outline"),
    "terminal": _s(0, "mono", 500, "compact", 1, "none", "outline", case="lower"),
    "friendly": _s(16, "rounded", 700, "roomy", 0, "lifted", "solid"),
    "dense": _s(4, "system", 500, "compact", 1, "none", "solid"),
}
PALETTES = {
    "plain": _p("light", 255, 180, "balanced", "neutral", 255),
    "sunset": _p("light", 30, 345, "vivid", "tinted", 60),
    "ocean": _p("light", 240, 195, "balanced", "tinted", 225),
    "forest": _p("light", 150, 90, "balanced", "tinted", 135),
    "midnight": _p("dark", 270, 195, "balanced", "tinted", 270),
    "ember": _p("dark", 45, 15, "vivid", "tinted", 45),
    "mono": _p("light", 0, 0, "none", "neutral", 0),
    "dark purple": _p("dark", 300, 330, "vivid", "strong", 300),
    "lavender": _p("light", 300, 330, "vivid", "tinted", 300),
    "matrix": _p("dark", 150, 135, "vivid", "tinted", 150),
}

FONTS = {  # fonts are bundled with the app, so text looks the same on every PC
    "system": ("Inter Variable", "@fontsource-variable/inter", "sans-serif"),
    "humanist": ("Source Sans 3 Variable", "@fontsource-variable/source-sans-3", "sans-serif"),
    "geometric": ("Outfit Variable", "@fontsource-variable/outfit", "sans-serif"),
    "rounded": ("Nunito Variable", "@fontsource-variable/nunito", "sans-serif"),
    "serif": ("Source Serif 4 Variable", "@fontsource-variable/source-serif-4", "serif"),
    "slab": ("Roboto Slab Variable", "@fontsource-variable/roboto-slab", "serif"),
    "mono": ("JetBrains Mono Variable", "@fontsource-variable/jetbrains-mono", "monospace"),
    "pixel": ("Press Start 2P", "@fontsource/press-start-2p", "monospace"),
}
