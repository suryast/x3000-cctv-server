#!/bin/sh
# Runs every test with a coverage report. Needs Python 3.9 or later, and on the
# first run internet access to fetch tests/requirements.txt. No camera, model or
# FFmpeg is used.
set -e
cd "$(dirname "$0")/.."
W=.test-work
[ -x "$W/venv/bin/python" ] || python3 -m venv "$W/venv"
PY="$W/venv/bin/python"
"$PY" -m pip install -q --disable-pip-version-check -r tests/requirements.txt
export COVERAGE_FILE="$PWD/$W/coverage" PYTHONDONTWRITEBYTECODE=1
rm -f "$W"/coverage*
"$PY" -m coverage run --rcfile=tests/coveragerc -m unittest discover -s tests
"$PY" -m coverage combine --rcfile=tests/coveragerc -q
"$PY" -m coverage report --rcfile=tests/coveragerc -m
"$PY" -m coverage html --rcfile=tests/coveragerc -q -d "$W/report"
echo "HTML report: $W/report/index.html"
