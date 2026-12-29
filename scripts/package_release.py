"""Assemble a Windows release from signed NSIS output."""
from check_release import check_release
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
TAURI = ROOT / "desktop-v2/src-tauri"
config = json.loads((TAURI / "tauri.conf.json").read_text("utf8"))
version = config["version"]
notes = (ROOT / "CHANGELOG.md").read_text("utf8").split(f"## {version}", 1)[1].split("## ", 1)[0].strip()
source = TAURI / "target/release/bundle/nsis" / f"{config['productName']}_{version}_x64-setup.exe"
signature = source.with_suffix(".exe.sig").read_text("utf8").strip()
folder = ROOT / "release" / f"v{version}"
folder.mkdir(exist_ok=True, parents=True)
base = f"CopyVault-v{version}-windows-x64"
installer = folder / (base + "-setup.exe")
shutil.copyfile(source, installer)
shutil.copyfile(source.with_suffix(".exe.sig"), installer.with_suffix(".exe.sig"))
skill = folder / f"market-claims-import-v{version}.zip"
with ZipFile(skill, "w", ZIP_DEFLATED) as archive:
    archive.write(ROOT / "skills/market-claims-import/SKILL.md", "SKILL.md")
with ZipFile(folder / (base + ".zip"), "w", ZIP_DEFLATED) as archive:
    for item in (installer, skill, ROOT / "docs/usage.md", ROOT / "CHANGELOG.md"):
        archive.write(item, item.name)
manifest = {
    "version": version,
    "notes": notes,
    "pub_date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "platforms": {"windows-x86_64": {
        "signature": signature,
        "url": f"https://github.com/adolfsu/CopyVault/releases/download/v{version}/{installer.name}",
    }},
}
(folder / "latest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), "utf8")
with (folder / "SHA256SUMS.txt").open("w", encoding="utf8", newline=chr(10)) as output:
    for file in sorted(folder.iterdir()):
        if file.name != "SHA256SUMS.txt":
            print(hashlib.sha256(file.read_bytes()).hexdigest(), file.name, sep="  ", file=output)
check_release(folder)
print(folder)
