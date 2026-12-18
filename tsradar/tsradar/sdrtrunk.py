import os
from pathlib import Path
from shutil import which


def profil_sdrtrunk():
    return Path(os.environ.get("TSRADAR_PROFIL_SDRTRUNK", "data/sdrtrunk")).expanduser().resolve()


def dossier_enregistrements():
    return profil_sdrtrunk() / "SDRTrunk" / "recordings"


def lancer_sdrtrunk(lanceur, profil, sans_interface):
    if lanceur is None:
        lanceur = which("./data/outils/sdrtrunk/bin/sdr-trunk") or "sdr-trunk"
    if "/" in lanceur or lanceur.startswith("~"):
        lanceur = str(Path(lanceur).expanduser().resolve())
    chemin = which(lanceur)
    if chemin is None:
        raise ValueError("Lanceur SDRTrunk introuvable. Lance just deps-sdrtrunk ou indique son chemin avec --lanceur.")
    profil = profil.expanduser().resolve()
    if '"' in str(profil):
        raise ValueError("Le chemin du profil SDRTrunk doit être dépourvu de guillemets doubles.")
    profil.mkdir(parents=True, exist_ok=True, mode=0o700)
    options = [
        os.environ.get("JAVA_TOOL_OPTIONS", ""),
        f'-Duser.home="{profil}"',
        f'-Djava.util.prefs.userRoot="{profil}"',
        "-Duser.timezone=UTC",
    ]
    if sans_interface:
        options.append("-Djava.awt.headless=true")
    os.execve(chemin, [chemin], dict(os.environ, JAVA_TOOL_OPTIONS=" ".join(options).strip()))