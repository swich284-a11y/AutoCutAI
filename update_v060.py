"""AutoCut AI v0.6.0 updater.

Put this file into the AutoCutAI folder (next to start.bat) and run:
    .venv\\Scripts\\python.exe update_v060.py

Downloads the source archive from GitHub, backs up app/ and prompts/,
then atomically replaces them. Restores the backup on any error.
Only uses the Python standard library.
"""

import io
import os
import shutil
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

URL = "https://github.com/swich284-a11y/AutoCutAI/archive/refs/heads/main.tar.gz"

ROOT = Path(__file__).resolve().parent
if not (ROOT / "app" / "main.py").is_file():
    ROOT = Path.cwd()
if not (ROOT / "app" / "main.py").is_file():
    raise SystemExit(
        "Cannot find app/main.py. Run this script from the AutoCutAI folder."
    )

print("AutoCut AI v0.6.0 updater")
print("Folder:", ROOT)
print("[1/4] Downloading update...")

try:
    request = urllib.request.Request(
        URL, headers={"User-Agent": "AutoCutAI-updater"}
    )
    archive_data = urllib.request.urlopen(request, timeout=90).read()
except Exception as error:
    raise SystemExit("Download failed: %s" % (error,))

print("[2/4] Checking files...")

files = []
try:
    with tarfile.open(fileobj=io.BytesIO(archive_data), mode="r:gz") as archive:
        for member in archive.getmembers():
            if not member.isfile():
                continue
            parts = Path(member.name).parts
            if len(parts) < 3 or parts[1] not in ("app", "prompts"):
                continue
            relative = Path(*parts[1:])
            if relative.is_absolute() or ".." in relative.parts:
                continue
            if relative.suffix not in (".py", ".txt"):
                continue
            stream = archive.extractfile(member)
            if stream is None:
                continue
            files.append((relative, stream.read()))
except tarfile.TarError as error:
    raise SystemExit("Bad archive: %s" % (error,))

required = {
    "app/main.py",
    "app/multireel.py",
    "app/multireel_core.py",
    "app/render_panel.py",
    "app/anti_loop.py",
    "app/director_panel.py",
    "app/analysis_panel.py",
    "prompts/multireel.txt",
}
present = {str(path).replace("\\", "/") for path, _ in files}
missing = sorted(required - present)
if missing:
    raise SystemExit("Archive is missing: " + ", ".join(missing))
for path, data in files:
    if str(path).replace("\\", "/") == "app/main.py" and b"v0.6.0" not in data:
        raise SystemExit("Archive is not v0.6.0. Aborting.")
    if path.suffix == ".py":
        try:
            compile(data, str(path), "exec")
        except SyntaxError as error:
            raise SystemExit("Syntax check failed for %s: %s" % (path, error))

print("[3/4] Backing up app/ and prompts/...")

stamp = time.strftime("%Y%m%d_%H%M%S")
backup = ROOT / "backups" / ("before_v060_" + stamp)
ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
for folder in ("app", "prompts"):
    source = ROOT / folder
    if source.exists():
        shutil.copytree(source, backup / folder, ignore=ignore)

changed = []
try:
    for relative, data in files:
        target = ROOT / relative
        existed = target.is_file()
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + ".new")
        temporary.write_bytes(data)
        os.replace(temporary, target)
        changed.append((relative, existed))

    pycache = ROOT / "app" / "__pycache__"
    if pycache.exists():
        shutil.rmtree(pycache, ignore_errors=True)
except Exception as error:
    print("Update failed, rolling back:", error)
    for relative, existed in reversed(changed):
        target = ROOT / relative
        if existed:
            saved = backup / relative
            if saved.is_file():
                shutil.copy2(saved, target)
        else:
            try:
                target.unlink()
            except OSError:
                pass
    raise SystemExit("Rolled back. Your previous version is unchanged.")

print("[4/4] Done. Backup:", backup)
print("Start AutoCut AI with start.bat.")
