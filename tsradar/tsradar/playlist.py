import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as XML

from .configuration import charger_configuration, lire_sources, talkgroup_valide


TYPE_XML = "{http://www.w3.org/2001/XMLSchema-instance}type"
CARACTERES_REMPLACES = str.maketrans({c: "-" for c in "#%&{}\\<>*?/ $!'\":@+`|=,"})


def plages_enregistrement(sources, prefixe):
    plages = []
    for source in sources:
        if source.prefixe != prefixe:
            continue
        if not source.plages_talkgroups and not source.destinations:
            raise ValueError(f"Indique les talkgroups à enregistrer pour « {source.nom} ».")
        for destination in source.destinations:
            if not re.fullmatch(r"0*[0-9]{1,5}", destination) or not talkgroup_valide(int(destination)):
                raise ValueError(f"Utilise un talkgroup P25 décimal pour « {destination} » dans « {source.nom} ».")
            valeur = int(destination)
            plages.append((valeur, valeur))
        plages.extend(source.plages_talkgroups)
    if not plages:
        raise ValueError(f"Ajoute une source avec le préfixe SDRTrunk « {prefixe} ».")

    fusion = []
    for debut, fin in sorted(plages):
        if fusion and debut <= fusion[-1][1] + 1:
            precedent, borne = fusion[-1]
            fusion[-1] = (precedent, max(borne, fin))
        else:
            fusion.append((debut, fin))
    return fusion


def exporter_playlist(config, sortie):
    configuration = charger_configuration(config)
    sdrtrunk = configuration.get("sdrtrunk")
    if not isinstance(sdrtrunk, dict):
        raise ValueError("Ajoute une section [sdrtrunk] pour exporter une liste de lecture P25.")
    if sdrtrunk.keys() - {"systeme", "site", "canal", "frequences_hz", "modulation"}:
        raise ValueError("Champs inconnus dans la section [sdrtrunk].")
    noms = [sdrtrunk.get(cle) for cle in ("systeme", "site", "canal")]
    if not all(isinstance(nom, str) and nom.strip() for nom in noms):
        raise ValueError("Renseigne systeme, site et canal dans [sdrtrunk].")
    systeme, site, canal = (nom.strip() for nom in noms)
    frequences = sdrtrunk.get("frequences_hz")
    if not isinstance(frequences, list) or not frequences or not all(
        type(valeur) is int and 0 < valeur < 2**63 for valeur in frequences
    ):
        raise ValueError("Indique les fréquences de contrôle en hertz entiers dans frequences_hz.")
    modulation = sdrtrunk.get("modulation", "LSM")
    if modulation not in ("LSM", "C4FM"):
        raise ValueError("La modulation P25 doit être LSM ou C4FM.")

    prefixe = f"{systeme}_{site}_T-{canal}".translate(CARACTERES_REMPLACES)
    plages = plages_enregistrement(lire_sources(configuration), prefixe)
    XML.register_namespace("xsi", "http://www.w3.org/2001/XMLSchema-instance")
    playlist = XML.Element("playlist", version="4")
    alias = XML.SubElement(playlist, "alias", {"name": "Captures TSRadar", "list": "TSRadar"})
    for debut, fin in plages:
        if debut == fin:
            XML.SubElement(alias, "id", {TYPE_XML: "talkgroup", "protocol": "APCO25", "value": str(debut)})
        else:
            XML.SubElement(alias, "id", {
                TYPE_XML: "talkgroupRange", "protocol": "APCO25", "min": str(debut), "max": str(fin),
            })
    XML.SubElement(alias, "id", {TYPE_XML: "record"})

    chaine = XML.SubElement(playlist, "channel", system=systeme, site=site, name=canal, enabled="false")
    XML.SubElement(chaine, "alias_list_name").text = "TSRadar"
    XML.SubElement(chaine, "decode_configuration", {
        TYPE_XML: "decodeConfigP25Phase1", "modulation": "CQPSK" if modulation == "LSM" else modulation,
        "ignore_data_calls": "true", "ignore_encrypted_calls": "true",
    })
    source = XML.SubElement(chaine, "source_configuration", {TYPE_XML: "sourceConfigTunerMultipleFrequency"})
    for frequence in dict.fromkeys(frequences):
        XML.SubElement(source, "frequency").text = str(frequence)
    XML.indent(playlist, space="    ")
    contenu = XML.tostring(playlist, encoding="utf-8", xml_declaration=True)

    if sortie.resolve() == config.resolve():
        raise ValueError("Indique un fichier de sortie distinct de la configuration TOML.")
    try:
        if sortie.read_bytes() == contenu:
            return
    except FileNotFoundError:
        pass
    sortie.parent.mkdir(parents=True, exist_ok=True)
    fichier = NamedTemporaryFile(dir=sortie.parent, delete=False)
    temporaire = Path(fichier.name)
    try:
        with fichier:
            fichier.write(contenu)
        temporaire.replace(sortie)
    finally:
        temporaire.unlink(missing_ok=True)