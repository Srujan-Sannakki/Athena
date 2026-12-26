"""Fail on fixable high/critical image advisories; report unfixed ones explicitly."""
import json
import sys
from pathlib import Path

data = json.loads(Path(sys.argv[1]).read_text())
if not isinstance(data.get("Results"), list) or not data["Results"]:
    raise SystemExit("Scanner did not return image results; cannot validate.")
fixable = unfixed = 0
for result in data["Results"]:
    for v in result.get("Vulnerabilities") or []:
        if v["Severity"] not in {"HIGH", "CRITICAL"}:
            continue
        fixed = v.get("FixedVersion")
        print(v["Severity"], v["VulnerabilityID"], v["PkgName"], v["InstalledVersion"],
              "fixed in " + fixed if fixed else "no published fix",
              "target:", result.get("Target", ""), "package path:", v.get("PkgPath", ""))
        if fixed:
            fixable += 1
        else:
            unfixed += 1
print(f"High/critical advisories: {fixable} fixable, {unfixed} without published fixes.")
raise SystemExit(bool(fixable))
