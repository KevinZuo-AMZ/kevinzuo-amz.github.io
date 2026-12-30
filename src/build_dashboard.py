"""Build the local dashboard and a public source without embedded business data."""

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from shutil import copy2
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[3]
LOCAL = ROOT / "work/amz-manager"
PUBLIC = ROOT / "work/public-amz-manager"
DELIVERY = ROOT / "outputs/A-AMZ-Manager-决策工作台"
SNAPSHOT = re.compile(
    r'<script id="adEngineSnapshot" type="application/json">.*?</script>', re.S
)
ENG_SNAP = re.compile(r"^function engSnap\(\)\{.*\}$", re.M)
TEMPLATE_END = "</template>\n<script>\n(function(){"


def render_index(path: Path, dashboard: str, version: str) -> str:
    old = path.read_text(encoding="utf-8")
    prefix, rest = old.split('<template id="dashfb">', 1)
    _, tail = rest.rsplit(TEMPLATE_END, 1)
    suffix = TEMPLATE_END + tail
    suffix, count = re.subn(
        r"var EMB_VER='[^']*';", "var EMB_VER='" + version + "';", suffix, count=1
    )
    if count != 1:
        raise ValueError(f"Index loader version marker missing: {path}")
    return prefix + '<template id="dashfb">' + dashboard.rstrip("\n") + "\n" + suffix


def write_site(site: Path, source: str, version: str) -> None:
    index = render_index(site / "index.html", source, version)
    (site / "src/live-dashboard.html").write_text(source, encoding="utf-8")
    (site / "dashboard.html").write_text(source, encoding="utf-8")
    (site / "index.html").write_text(index, encoding="utf-8")
    (site / "version.json").write_text(
        json.dumps({"v": version, "t": datetime.now(timezone.utc).isoformat()}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    source = (LOCAL / "src/live-dashboard.html").read_text(encoding="utf-8")
    version = datetime.now(timezone.utc).strftime("%Y%m%d.%H%M-") + hashlib.sha256(source.encode()).hexdigest()[:8]
    public, count = SNAPSHOT.subn("", source)
    if count != 1:
        raise ValueError("Expected exactly one private advertising snapshot")
    public, count = ENG_SNAP.subn("function engSnap(){ return null; }", public, count=1)
    if count != 1 or "adEngineSnapshot" in public:
        raise ValueError("Public dashboard still references the private advertising snapshot")
    # Prepare both index files before changing any deliverable.
    render_index(LOCAL / "index.html", source, version)
    render_index(PUBLIC / "index.html", public, version)
    write_site(LOCAL, source, version)
    write_site(PUBLIC, public, version)
    for relative in ("src/live-dashboard.html", "src/build_dashboard.py", "src/plan_data_collection.py",
                     "dashboard.html", "index.html", "version.json"):
        target = DELIVERY / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        copy2(LOCAL / relative, target)
    copy2(LOCAL / "src/build_dashboard.py", PUBLIC / "src/build_dashboard.py")
    copy2(LOCAL / "src/plan_data_collection.py", PUBLIC / "src/plan_data_collection.py")
    with ZipFile(ROOT / "outputs/A-AMZ-Manager-决策工作台.zip", "w", ZIP_DEFLATED) as archive:
        for file in sorted(DELIVERY.rglob("*")):
            if file.is_file():
                archive.write(file, file.relative_to(ROOT / "outputs"))
    print(version)


if __name__ == "__main__":
    main()
