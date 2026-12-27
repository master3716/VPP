"""Writes vpp/icons.py from the open source icon sets. Run it only to add or update icons:

    npm install --prefix /tmp/icons lucide-static simple-icons
    python tools/make_icons.py /tmp/icons/node_modules
"""
import re
import sys
from pathlib import Path

GROUPS = {
    "Actions": "plus minus check close=x edit=pencil trash=trash-2 save copy search filter=funnel refresh=refresh-cw undo=undo-2 redo=redo-2 "
               "download upload send share=share-2 print=printer login=log-in logout=log-out settings menu more=ellipsis",
    "Arrows": "arrow-up arrow-down arrow-left arrow-right chevron-up chevron-down chevron-left chevron-right external-link maximize zoom-in zoom-out",
    "Things": "home=house user users user-plus mail phone message=message-circle bell calendar clock file folder book=book-open bookmark tag flag "
              "image camera video music mic volume=volume-2 link pin map=map location=map-pin globe",
    "Marks": "heart star thumbs-up thumbs-down eye eye-off lock key shield info help=circle-question-mark warning=triangle-alert success=circle-check "
             "error=circle-x sun moon sparkles lightbulb trophy gift",
    "Work and data": "chart=chart-bar list grid=layout-grid table=table-2 layers database server cloud wifi terminal code bug bot package rocket zap power wrench palette",
    "Shops": "cart=shopping-cart wallet card=credit-card truck",
    "Media": "play pause stop=circle-stop history",
    "Sites": "*github *gitlab *bitbucket *codeberg *discord *youtube *x *mastodon *bluesky *reddit *telegram *whatsapp *instagram *facebook "
             "*tiktok *twitch *stackoverflow *npm *pypi *docker",
}
root = Path(sys.argv[1])
out = ['"""The icons that icon-button knows. Written by tools/make_icons.py.', "",
       "General icons come from Lucide, https://lucide.dev, under this license:", "",
       (root / "lucide-static" / "LICENSE").read_text("utf-8").strip().replace("\\", ""), "",
       'Site icons come from Simple Icons, https://simpleicons.org, under CC0 1.0. The logos belong to their owners."""', "", "# name: (is it a site's logo, the shapes inside the svg)",
       "ICONS = {"]
seen = set()
for words in GROUPS.values():
    for w in words.split():
        logo = w[0] == "*"
        name, _, source = w.strip("*").partition("=")
        assert name not in seen, name
        seen.add(name)
        path = root / "simple-icons" / "icons" / f"{name}.svg" if logo else root / "lucide-static" / "icons" / f"{source or name}.svg"
        svg = re.sub(r"<!--.*?-->|<title>.*?</title>", "", path.read_text("utf-8"), flags=re.S)
        inner = re.sub(r"\s*\n\s*", "", re.search(r"<svg[^>]*>(.*)</svg>", svg, re.S)[1]).replace(" />", "/>")
        assert not re.search(r"\s[a-z]+-[a-z]+=|class=|style=|[{}]", inner), (name, inner)
        out.append(f'    "{name}": ({logo}, {inner!r}),')
out += ["}", "GROUPS = {"]
for g, words in GROUPS.items():
    out.append(f'    "{g}": {[w.strip("*").partition("=")[0] for w in words.split()]!r},')
out.append("}")
Path(__file__).parent.parent.joinpath("vpp", "icons.py").write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
print(len(seen), "icons")
