#!/usr/bin/env bash
set -euo pipefail

# Run from any directory; the virtual environment stays inside this checkout.
repo_root="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

venv_python=.venv-cloud/bin/python
if [[ ! -x "$venv_python" ]] || ! "$venv_python" -m pip --version >/dev/null 2>&1; then
    python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Python 3.11 or later is required")'
    python3 -m venv .venv-cloud
fi
"$venv_python" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Python 3.11 or later is required")'
"$venv_python" -m pip install --disable-pip-version-check -r requirements.txt -r news/requirements.txt -r wind_map/requirements.txt
"$venv_python" -m pip check
printf '%s\n' 'Setup complete. Activate with: source .venv-cloud/bin/activate'
