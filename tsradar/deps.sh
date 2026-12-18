#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

installer_python() {
    if ! venv/bin/python -m pip --version >/dev/null 2>&1; then
        python3 -m venv venv
    fi
    venv/bin/python -m pip install -e "$1"
}

installer_sdrtrunk() (
    version=v1.1.0
    architecture=$(uname -m)
    case "$(uname -s):$architecture" in
        Linux:x86_64) empreinte=e79d184bd6eef53a7cc35b194d88cd4a4d6215d4ea8def63929861bfad74a79b ;;
        Linux:aarch64) empreinte=203ce319d79062431b666f82e48e7af8fca80acbb31b2dc706a9c450e8817a8b ;;
        *)
            printf '%s\n' 'La recette SDRTrunk prend en charge Linux x86_64 et aarch64.' >&2
            exit 1
            ;;
    esac

    outils=data/outils
    distribution="sdr-trunk-linux-$architecture-$version"
    destination="$outils/$distribution"
    mkdir -p -- "$outils"
    exec 9>"$outils/.sdrtrunk.lock"
    flock 9

    if [[ -x "$destination/bin/sdr-trunk" && -x "$destination/bin/java" ]]; then
        if [[ $(readlink -- "$outils/sdrtrunk" || true) == "$distribution" ]]; then
            printf 'SDRTrunk %s est disponible dans %s/sdrtrunk.\n' "$version" "$outils"
            exit 0
        fi
    elif [[ -e $destination || -L $destination ]]; then
        printf 'Installation incomplète dans %s. Déplace ce répertoire avant de relancer.\n' "$destination" >&2
        exit 1
    fi

    travail=$(mktemp -d "$outils/.sdrtrunk.XXXXXX")
    trap 'rm -rf -- "$travail"' EXIT
    if [[ ! -d $destination ]]; then
        archive="$travail/$distribution.zip"
        curl --fail --location --silent --show-error --retry 2 --max-time 180 \
            "https://github.com/DSheirer/sdrtrunk/releases/download/$version/$distribution.zip" \
            --output "$archive"
        if ! printf '%s  %s\n' "$empreinte" "$archive" | sha256sum --check --status; then
            printf 'Empreinte SHA-256 invalide pour %s.zip.\n' "$distribution" >&2
            exit 1
        fi
        unzip -q "$archive" -d "$travail"
        if [[ ! -x "$travail/$distribution/bin/sdr-trunk" || ! -x "$travail/$distribution/bin/java" ]]; then
            printf 'Distribution SDRTrunk incomplète dans %s.zip.\n' "$distribution" >&2
            exit 1
        fi
        mv -T -- "$travail/$distribution" "$destination"
    fi

    ln -s -- "$distribution" "$travail/sdrtrunk"
    mv -Tf -- "$travail/sdrtrunk" "$outils/sdrtrunk"
    printf 'SDRTrunk %s est disponible dans %s/sdrtrunk.\n' "$version" "$outils"
)

case "${1:-python}" in
    python) installer_python '.[test]' ;;
    audio) installer_python '.[audio,test]' ;;
    sdrtrunk) installer_sdrtrunk ;;
    *)
        printf '%s\n' 'Usage : bash deps.sh [python|audio|sdrtrunk]' >&2
        exit 2
        ;;
esac