"""_usersite.py - re-add the Roaming user-site under `python -s` (import side effect, idempotent).

Why: hook processes start with `python -s` to skip the user-site scan that dominates interpreter
startup on this machine (measured 2026-07-09: 364ms -> 110ms best-of-4; the system sitecustomize -
including the ib_trade_gate_patch safety perimeter - still runs, only -S would skip it). But numpy
lives IN the Roaming user-site, so any consumer that needs it imports this shim first. Appending
(not prepending) is a deliberate simplification: the only package hooks pull from user-site is
numpy, which exists nowhere else, so precedence cannot flip anything; a future dual-installed
package would need the stock ordering instead.

Off Windows the user site is site.getusersitepackages() (~/Library/Python/X.Y/lib/python/site-packages
on a framework macOS Python, ~/.local/lib/pythonX.Y/site-packages on Linux); `python -s` skips it the
same way, so the same re-add applies when a package was installed with pip --user.
"""
import os
import sys

_cands = []
if os.name == "nt":
    _cands.append(os.path.join(os.path.expanduser("~"), "AppData", "Roaming", "Python",
                               "Python%d%d" % sys.version_info[:2], "site-packages"))
try:
    import site
    # on Windows too: a Microsoft Store Python keeps its user site under %LOCALAPPDATA%\Packages\...\LocalCache
    _cands.append(site.getusersitepackages())
except Exception:
    pass
for _p in _cands:
    if _p and os.path.isdir(_p) and _p not in sys.path:
        sys.path.append(_p)
