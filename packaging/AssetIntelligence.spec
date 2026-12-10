# PyInstaller recipe for the desktop app.  Build:  pyinstaller packaging/AssetIntelligence.spec
#   Windows -> dist/AssetIntelligence.exe        (single file, no console window)
#   macOS   -> dist/Asset Intelligence.app       (menu-bar-less agent app; opens the dashboard in the browser)
# Only program files are bundled.  Company data never is: it lives in the per-user data folder
# (%LOCALAPPDATA%\AssetIntelligence or ~/Library/Application Support/AssetIntelligence).
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent
datas = [(str(ROOT / "aic" / "server" / "static"), "aic/server/static"),
         (str(ROOT / "reference" / "seed"), "reference/seed"),
         (str(ROOT / "config" / "public_sources.json"), "config")]
hidden = collect_submodules("aic") + ["launch.run"]
excl = ["tkinter", "tests", "public_research", "pytest", "PIL", "numpy", "IPython"]
icon = str(ROOT / "packaging" / "icon.png")

a = Analysis([str(ROOT / "launch" / "app_main.py")], pathex=[str(ROOT)], datas=datas,
             hiddenimports=hidden, excludes=excl, noarchive=False)
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="AssetIntelligence", console=False, icon=icon)
    coll = COLLECT(exe, a.binaries, a.datas, name="AssetIntelligence")
    app = BUNDLE(coll, name="Asset Intelligence.app", icon=icon, bundle_identifier="local.assetintelligence.centre",
                 info_plist={"LSUIElement": True, "NSHighResolutionCapable": True,
                             "CFBundleShortVersionString": "1.0.0", "CFBundleDisplayName": "Asset Intelligence"})
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="AssetIntelligence", console=False, icon=icon,
              upx=False, version=None)
