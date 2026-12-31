"""Check local Markdown links and parse the artwork without network access."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET

root = Path(__file__).resolve().parents[1]
files = [*root.glob("*.md"), *root.glob("docs/**/*.md"), *root.glob("examples/*.md"),
         *root.glob(".github/**/*.md")]
errors = []
for file in files:
    body = file.read_text(encoding="utf-8")
    for ref in re.findall(r'\]\(([^)]+)\)|(?:src|href)="([^"]+)"', body):
        target = next(filter(bool, ref))
        if "://" in target:
            continue
        name, _, anchor = target.partition("#")
        path = file.parent / name if name else file
        if not path.exists():
            errors.append(f"{file.name} links to missing {target}")
        elif anchor and path.suffix == ".md":
            headings = re.findall(r"^#+ (.+)$", path.read_text(encoding="utf-8"), re.M)
            if anchor not in {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings}:
                errors.append(f"{file.name} links to missing heading {target}")
for path in [*root.glob("docs/assets/**/*.svg"), *root.glob("web/studio/*.svg")]:
    ET.parse(path)
if errors:
    raise SystemExit("\n".join(errors))
print(f"Checked local references in {len(files)} Markdown files and parsed SVG assets.")
