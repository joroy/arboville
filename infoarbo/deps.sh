#!/usr/bin/env bash
set -euo pipefail

installer_systeme() {
    local packages=() apt=(apt-get)
    command -v wget >/dev/null || packages+=(wget)
    command -v csvcut >/dev/null || packages+=(csvkit)
    command -v libreoffice >/dev/null && command -v localc >/dev/null || packages+=(libreoffice-calc)
    command -v awk >/dev/null || packages+=(mawk)
    command -v flock >/dev/null || packages+=(util-linux)
    command -v sha256sum >/dev/null || packages+=(coreutils)
    command -v python3 >/dev/null || packages+=(python3)
    command -v openssl >/dev/null || packages+=(openssl)
    if ! venv/bin/python3 -m pip --version >/dev/null 2>&1 &&
        ! python3 -m ensurepip --version >/dev/null 2>&1; then
        packages+=(python3-venv)
    fi
    test -s /etc/ssl/certs/ca-certificates.crt || packages+=(ca-certificates)

    if ((${#packages[@]} == 0)); then
        return
    fi
    if ! command -v apt-get >/dev/null; then
        printf 'Installe les dépendances système suivantes : %s\n' "${packages[*]}" >&2
        exit 1
    fi
    if ((EUID != 0)); then
        apt=(sudo apt-get)
    fi
    "${apt[@]}" update
    "${apt[@]}" install -y "${packages[@]}"
}

installer_python() {
    if ! venv/bin/python3 -m pip --version >/dev/null 2>&1; then
        python3 -m venv venv
    fi
    venv/bin/python3 -m pip install matplotlib numpy "$@"
}

geographie=('shapely>=2.1,<3' 'pyproj>=3,<4' 'ijson>=3,<4')
tests_python=(openpyxl 'Flask>=2.2,<4' pytest 'ruff>=0.17,<0.18' "${geographie[@]}")
case "$1" in
    graphiques) installer_python ;;
    tests) installer_python "${tests_python[@]}" ;;
    tests-e2e)
        installer_python "${tests_python[@]}" 'pytest-playwright>=0.7,<1'
        venv/bin/python3 -m playwright install chromium
        ;;
    complet)
        installer_systeme
        installer_python "${tests_python[@]}" -e .
        if ! command -v duckdb >/dev/null; then
            venv/bin/python3 -m pip install duckdb-cli
        fi
        mkdir -p -- "$2" "$3"
        ;;
esac
