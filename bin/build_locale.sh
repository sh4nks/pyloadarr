#!/bin/sh
set -eu

cd "$(dirname "$0")/.."
locale_dir=src/pyload/locale
mkdir -p "$locale_dir"

pybabel extract --mapping-file babel_v3.cfg --keywords _l --output-file "$locale_dir/pyload.pot" src/pyload
pybabel init --domain pyload --input-file "$locale_dir/pyload.pot" --output-dir "$locale_dir" --locale en
pybabel compile --domain pyload --directory "$locale_dir"
