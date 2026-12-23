#!/usr/bin/env bash
set -euo pipefail

cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
destination="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
parametres="$destination/tsradar-sync-daily.service.d"
install -d -- "$parametres"
install -m 0644 -- systemd/tsradar-sync-daily.service systemd/tsradar-sync-daily.timer "$destination/"
# systemd interprète % comme le début d’un spécificateur dans WorkingDirectory.
printf '[Service]\nWorkingDirectory=%s\n' "${PWD//%/%%}" > "$parametres/projet.conf"

systemctl --user daemon-reload
systemctl --user enable --now tsradar-sync-daily.timer