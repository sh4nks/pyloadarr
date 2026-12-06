#!/bin/sh
set -eu

config_file=/config/settings/pyload.cfg

if [ ! -f "$config_file" ]; then
    mkdir -p "$(dirname "$config_file")"
    cp /usr/local/share/pyload/pyload.cfg "$config_file"
fi

exec pyloadarr --userdir /config --storagedir /downloads "$@"
