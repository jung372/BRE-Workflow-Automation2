#!/usr/bin/env bash
set -euo pipefail

if (( $# > 1 )) || { (( $# == 1 )) && [[ "$1" != --verify ]]; }; then
    printf 'Usage: %s [--verify]\n' "$0" >&2
    exit 2
fi

# Run from any directory; the virtual environment stays inside this checkout.
repo_root="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

venv_python=.venv-cloud/bin/python
if [[ "${1:-}" == --verify ]]; then
    if [[ ! -x "$venv_python" ]]; then
        printf '%s\n' 'Run bash scripts/codex_cloud_setup.sh before verification.' >&2
        exit 1
    fi
    "$venv_python" -m pip check
    "$venv_python" -m wind_map --help >/dev/null
    "$venv_python" -m unittest discover -s tests -p 'test_wind_map*.py' -v
    node --test tests/test_wind_news_frontend.js tests/test_solar_news_frontend.js tests/test_wind_map_frontend.js
    exit 0
fi

if [[ ! -x "$venv_python" ]] || ! "$venv_python" -m pip --version >/dev/null 2>&1; then
    python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Python 3.11 or later is required")'
    python3 -m venv .venv-cloud
fi
"$venv_python" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Python 3.11 or later is required")'
"$venv_python" -m pip install --disable-pip-version-check -r requirements.txt -r news/requirements.txt -r wind_map/requirements.txt
"$venv_python" -m pip check
printf '%s\n' 'Setup complete. Activate with: source .venv-cloud/bin/activate'
