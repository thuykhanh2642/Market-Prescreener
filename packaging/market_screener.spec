from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

root = Path(SPECPATH).parent
datas = collect_data_files("streamlit")
datas += copy_metadata("streamlit")
datas += copy_metadata("keyring", recursive=True)
datas += [(str(root / "market_screener" / "app.py"), "market_screener")]
# st.navigation runs each page as a script file next to app.py.
datas += [(str(root / "market_screener" / "pages"), "market_screener/pages")]
hiddenimports = collect_submodules("market_screener")
# Streamlit imports some modules only at runtime (e.g. magic_funcs, injected into every
# page script), which PyInstaller's static analysis cannot see.
hiddenimports += collect_submodules("streamlit")
hiddenimports += ["keyring.backends.Windows" if sys.platform == "win32" else "keyring.backends.macOS"]

analysis = Analysis([str(root / "launch.py")], pathex=[str(root)], binaries=[], datas=datas,
                    hiddenimports=hiddenimports, excludes=["pytest", "playwright", "ruff", "pip_audit"])
archive = PYZ(analysis.pure)
exe = EXE(archive, analysis.scripts, [], exclude_binaries=True, name="MarketScreener",
          console=False, disable_windowed_traceback=True)
bundle = COLLECT(exe, analysis.binaries, analysis.datas, name="MarketScreener")
if sys.platform == "darwin":
    app = BUNDLE(bundle, name="MarketScreener.app", bundle_identifier="local.marketscreener.app")
