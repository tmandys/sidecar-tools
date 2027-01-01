#!/bin/sh
# Build from the project directory, even when invoked from another directory.
set -eu
case $0 in
    */*) build_root=${0%/*} ;;
    *) build_root=. ;;
esac
CDPATH= cd -- "$build_root"

if [ -n "${PYTHON:-}" ]; then
    build_python=$PYTHON
elif [ -n "${VIRTUAL_ENV:-}" ] && [ -x "$VIRTUAL_ENV/bin/python" ]; then
    build_python=$VIRTUAL_ENV/bin/python
elif [ -x .venv/bin/python ]; then
    build_python=$PWD/.venv/bin/python
elif command -v python3 >/dev/null 2>&1; then
    build_python=python3
else
    build_python=python
fi

if ! "$build_python" -c 'import build' >/dev/null 2>&1; then
    printf '%s\n' 'Python with the build package is required. Install it with:' >&2
    printf '"%s" -m pip install build\n' "$build_python" >&2
    exit 1
fi

exec "$build_python" -m build --outdir dist "$@"
