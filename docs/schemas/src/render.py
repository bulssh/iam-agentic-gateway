"""Génère les SVG des schémas : python3 render.py <dossier_sortie>."""
import importlib
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
out = pathlib.Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
only = sys.argv[2:] or None
for mod in sorted(pathlib.Path(__file__).parent.glob("d[0-9]*_*.py")):
    name = mod.stem
    if only and not any(name[1:].startswith(o) for o in only):
        continue
    d = importlib.import_module(name).build()
    target = out / (name[1:].replace("_", "-") + ".svg")
    target.write_text(d.svg(), encoding="utf-8")
    print(target)
