"""Build the all-in-one download: our bridge + Path of Building + a private Python.

    python make_release.py            -> dist/PoB-Claude-<pob version>.zip

Someone who gets that zip needs neither Python nor git: unzip, double-click 실행.bat.
Path of Building is MIT licensed (its LICENSE.md travels inside pob/). The Python
part is python.org's "embeddable package", fetched once into dist/cache.
"""
from __future__ import annotations

import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
NAME = "PoB-Claude"
PYTHON_VERSION = "3.12.10"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip"
OURS = ["start_pob.py", "install.py", "README.md", "실행.bat", "설치.bat", "업데이트.bat", "사용자_문서"]
TEST_BUILD = "spec/TestBuilds/3.13/Dual Wield Cospris CoC.xml"  # install.py's self-test

sys.path.insert(0, str(ROOT / "bridge"))
import pob_update  # noqa: E402


def copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def main() -> None:
    stage = DIST / NAME
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)

    # 1. our own files
    for name in OURS:
        src = ROOT / name
        if src.is_dir():
            shutil.copytree(src, stage / name)
        else:
            copy(src, stage / name)
    for f in sorted((ROOT / "bridge").iterdir()):
        if f.suffix in (".py", ".lua"):
            copy(f, stage / "bridge" / f.name)

    # 2. Path of Building: exactly the files of its release list, so the updater sees a clean copy
    pob = ROOT / "pob"
    manifest = (pob / "manifest.xml").read_text(encoding="utf-8")
    wanted = pob_update.entries(manifest)
    bad = [rel for rel, sha in wanted if not pob_update.same_on_disk(pob / rel, sha)]
    if bad:
        sys.exit(f"pob/ does not match its release list ({len(bad)} files, e.g. {bad[0]}). Run: python install.py --update")
    for rel, _ in wanted:
        copy(pob / rel, stage / "pob" / rel)
    for rel in pob_update.EXTRA + ["manifest.xml", TEST_BUILD]:
        copy(pob / rel, stage / "pob" / rel)

    # 3. a private Python (no installation, nothing added to the PC)
    cache = DIST / "cache" / PYTHON_URL.rsplit("/", 1)[1]
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        print("downloading", PYTHON_URL)
        urllib.request.urlretrieve(PYTHON_URL, cache)
    with zipfile.ZipFile(cache) as z:
        z.extractall(stage / "python")
    # the ._pth file switches off the normal search path; without it scripts find their neighbours
    for pth in (stage / "python").glob("python*._pth"):
        pth.unlink()

    # 4. zip it
    version = pob_update.local_version()
    out = DIST / f"{NAME}-{version}.zip"
    out.unlink(missing_ok=True)
    files = [f for f in stage.rglob("*") if f.is_file()]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for i, f in enumerate(files):
            z.write(f, Path(NAME) / f.relative_to(stage))
            if i % 300 == 0:
                print(f"  zipping {i}/{len(files)}")
    print(f"{out}  {out.stat().st_size / 1e6:.0f} MB, {len(files)} files, PoB {version}")


if __name__ == "__main__":
    main()
