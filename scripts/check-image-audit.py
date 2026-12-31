"""Reject fixable, unknown or stale-reviewed high/critical image advisories."""
from datetime import date, datetime, timezone
import json
import sys
from pathlib import Path


REVIEW_FILE = Path(__file__).resolve().parents[1] / "deploy/image-review.json"


def evaluate(data, review, image, today):
    if image not in {"app", "db", "proxy", "runner"}:
        raise ValueError("Select an explicit image scope: app, db, proxy or runner.")
    if not isinstance(data.get("Results"), list) or not data["Results"]:
        raise ValueError("Scanner did not return image results; cannot validate.")
    meta = review["_review"]
    reviewed = date.fromisoformat(meta["reviewed_on"])
    expires = date.fromisoformat(meta["expires_on"])
    current = reviewed <= today <= expires and (expires - reviewed).days <= 31
    fixable = unfixed = changed = 0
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
                entry = review.get(v["VulnerabilityID"], {})
                if (not current or entry.get("severity") != v["Severity"]
                        or v["PkgName"] not in entry.get("images", {}).get(image, [])
                        or ("installed_versions" in entry and v["InstalledVersion"] not in entry["installed_versions"])):
                    print("New, changed or expired finding requires review:", image, v["VulnerabilityID"], v["PkgName"])
                    changed += 1
    print(f"High/critical advisories: {fixable} fixable, {unfixed} without published fixes.")
    return int(bool(fixable or changed))


def main():
    if len(sys.argv) != 3:
        print("Usage: check-image-audit.py REPORT.json app|db|proxy|runner", file=sys.stderr)
        return 2
    try:
        data = json.loads(Path(sys.argv[1]).read_text())
        review = json.loads(REVIEW_FILE.read_text())
        return evaluate(data, review, sys.argv[2], datetime.now(timezone.utc).date())
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        print("Invalid scanner report or advisory review; cannot validate.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
