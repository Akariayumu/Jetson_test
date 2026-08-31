#!/bin/sh

set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

if ! command -v python3 >/dev/null 2>&1; then
    echo "factory-test: python3 is not installed" >&2
    exit 127
fi

cd "$SCRIPT_DIR"
if [ "$#" -eq 0 ]; then
    exec python3 -m factory_test.toolbox
fi
exec python3 -m factory_test.main "$@"
