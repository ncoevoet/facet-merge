"""Writes material-icons-ligatures.json, the icon names the shipped font knows. See check-icon-ligatures.mjs."""

import json
from pathlib import Path

from fontTools.ttLib import TTFont

HERE = Path(__file__).resolve().parent
FONT = HERE.parent / "node_modules/@fontsource/material-icons/files/material-icons-icons-400-normal.woff2"

font = TTFont(FONT)
letters = {glyph: chr(code) for code, glyph in font.getBestCmap().items()}
names = set()
for lookup in font["GSUB"].table.LookupList.Lookup:
    for table in lookup.SubTable:
        table = getattr(table, "ExtSubTable", table)
        if table.LookupType != 4:
            continue
        for first, ligatures in table.ligatures.items():
            names.update("".join(letters[glyph] for glyph in [first, *ligature.Component]) for ligature in ligatures)
(HERE / "material-icons-ligatures.json").write_text(json.dumps(sorted(names)) + "\n", encoding="utf-8")
print(f"{len(names)} icon names")
