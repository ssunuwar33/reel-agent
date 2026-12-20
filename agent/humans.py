"""Real-looking people: installs MPFB (the MakeHuman character generator for Blender, assets CC0) and the
MakeHuman system assets (skins, eyes, hair, clothes; CC0) so blender/people.py can build dressed people.

    python -m agent.humans setup     # run once per GitHub run (everything is cached between runs)
"""
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

MPFB_TAG = "v2.0.18"
MPFB_REPO = "https://github.com/makehumancommunity/mpfb2"
ASSET_ZIPS = ["https://files.makehumancommunity.org/asset_packs/makehuman_system_assets/makehuman_system_assets_cc0.zip",
              "https://files2.makehumancommunity.org/asset_packs/makehuman_system_assets/makehuman_system_assets_cc0.zip"]
CACHE = Path(os.environ.get("PEOPLE_CACHE", Path.home() / ".cache" / "reel-agent-people"))
BLENDER_CFG = Path(os.environ.get("BLENDER_USER_CONFIG_ROOT", Path.home() / ".config" / "blender"))


def _bpy_version() -> str:
    try:
        out = subprocess.run([sys.executable, "-c", "import bpy;print('%d.%d' % bpy.app.version[:2])"],
                             capture_output=True, text=True, timeout=120).stdout.strip().splitlines()
        return out[-1] if out else "5.3"
    except Exception:
        return "5.3"


def _paths():
    v = _bpy_version()
    ext = BLENDER_CFG / v / "extensions" / "user_default" / "mpfb"
    user_data = BLENDER_CFG / v / "extensions" / ".user" / "user_default" / "mpfb" / "data"
    return ext, user_data


def _log(msg):
    print(f"▶ {msg}", flush=True)


def _get_mpfb() -> Path | None:
    src = CACHE / f"mpfb-{MPFB_TAG}"
    if not (src / "__init__.py").exists():
        tmp = CACHE / "mpfb-clone"
        shutil.rmtree(tmp, ignore_errors=True)
        r = subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", MPFB_TAG, MPFB_REPO, str(tmp)],
                           capture_output=True, text=True, timeout=600)
        if r.returncode or not (tmp / "src" / "mpfb" / "__init__.py").exists():
            _log(f"People: MPFB download failed ({(r.stderr or '')[:150]})")
            return None
        shutil.rmtree(src, ignore_errors=True)
        shutil.move(str(tmp / "src" / "mpfb"), str(src))
        shutil.rmtree(tmp, ignore_errors=True)
    return src


def _assets_root(base: Path) -> Path | None:
    """The folder that holds skins/, clothes/, eyes/… inside the unpacked pack."""
    for d in [base] + sorted(p for p in base.rglob("*") if p.is_dir() and p.name == "skins"):
        cand = d if (d / "skins").is_dir() else d.parent
        if (cand / "skins").is_dir() and (cand / "clothes").is_dir():
            return cand
    return None


def _get_assets() -> Path | None:
    base = CACHE / "system_assets"
    root = _assets_root(base) if base.exists() else None
    if root:
        return root
    import requests
    tmpzip = CACHE / "system_assets.zip"
    CACHE.mkdir(parents=True, exist_ok=True)
    for url in ASSET_ZIPS:
        try:
            with requests.get(url, stream=True, timeout=60, headers={"User-Agent": "reel-agent"}) as r:
                r.raise_for_status()
                with open(tmpzip, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            break
        except Exception as e:
            _log(f"People: assets from {url.split('/')[2]} failed ({str(e)[:120]})")
            tmpzip.unlink(missing_ok=True)
    if not tmpzip.exists():
        return None
    shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True)
    with zipfile.ZipFile(tmpzip) as z:
        for m in z.infolist():                      # safe extraction (nothing outside the folder)
            target = (base / m.filename).resolve()
            if base.resolve() in target.parents and not m.is_dir():
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(m))
    tmpzip.unlink(missing_ok=True)
    return _assets_root(base)


def setup() -> bool:
    ext, user_data = _paths()
    src = _get_mpfb()
    if not src:
        return False
    if ext.exists() or ext.is_symlink():
        if ext.is_symlink() or ext.is_file():
            ext.unlink()
        else:
            shutil.rmtree(ext)
    ext.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, ext)                         # a real copy: Blender scans extension folders
    assets = _get_assets()
    if not assets:
        _log("People: MakeHuman clothes/skins not available → reels show no people this run")
        return False
    if user_data.exists() or user_data.is_symlink():
        if user_data.is_symlink() or user_data.is_file():
            user_data.unlink()
        else:
            shutil.rmtree(user_data)
    user_data.parent.mkdir(parents=True, exist_ok=True)
    user_data.symlink_to(assets, target_is_directory=True)
    n = sum(1 for _ in (assets / "clothes").rglob("*.mhclo"))
    _log(f"People: MPFB {MPFB_TAG} + MakeHuman system assets ready ({n} clothes)")
    return True


def available() -> bool:
    """True when people can be drawn dressed (checked before the director plans scenes)."""
    ext, user_data = _paths()
    return (ext / "__init__.py").exists() and any((user_data / "clothes").rglob("*.mhclo")) \
        if (user_data / "clothes").exists() else False


if __name__ == "__main__":
    if sys.argv[1:] == ["setup"]:
        setup()                                       # never fails the run: no people is the fallback
    else:
        print(available())
