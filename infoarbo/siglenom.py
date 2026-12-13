import argparse
from collections import Counter, defaultdict
import csv
from email.errors import MessageError
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate
import os
from pathlib import Path
import re
import shutil
import smtplib
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
import unicodedata

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins


CHAMPS_CSV = ("Sigle", "Essence_latin", "Essence_fr")
CHAMPS_COMPTES = (*CHAMPS_CSV, "count_star()")
ENTETES = ("Sigle", "Nom latin", "Nom français")
CLASSEUR_CDN = "SigleNom-CDNNDG.xlsx"


def lire_csv(chemin, champs):
    with chemin.open(encoding="utf-8-sig", newline="") as fichier:
        lecteur = csv.reader(fichier)
        if next(lecteur, None) != list(champs):
            raise ValueError(f"Colonnes inattendues dans {chemin.name}.")
        lignes = [tuple(ligne) for ligne in lecteur]
    if not lignes or any(len(ligne) != len(champs) for ligne in lignes):
        raise ValueError(f"Fichier vide ou ligne incomplète dans {chemin.name}.")
    return lignes


def normaliser(nom):
    return "".join(c for c in unicodedata.normalize("NFKD", nom.strip().casefold()) if not unicodedata.combining(c))


def cle_essence(essence):
    sigle, latin, francais = essence
    return tuple(map(normaliser, (latin or francais or sigle, sigle, francais))) + essence


def cle_arrondissement(nom):
    return re.sub(r"[^a-z0-9]", "", normaliser(nom))


def ecrire_bloc(feuille, premiere_colonne, essences):
    for colonne, largeur in enumerate((12, 34, 34), start=premiere_colonne):
        feuille.column_dimensions[get_column_letter(colonne)].width = largeur
    entete = PatternFill("solid", fgColor="25635E")
    fond_alterne = PatternFill("solid", fgColor="EFF5F4")
    police_entete = Font(bold=True, color="FFFFFFFF")
    police_sigle = Font(bold=True, size=10)
    police_nom = Font(size=10)
    alignement = Alignment(vertical="top", wrap_text=True)
    for ligne, valeurs in enumerate((ENTETES, *essences), start=1):
        for index, valeur in enumerate(valeurs):
            cellule = feuille.cell(ligne, premiere_colonne + index)
            if valeur:
                cellule.value = valeur
                cellule.data_type = "s"
            cellule.alignment = alignement
            if ligne == 1:
                cellule.fill = entete
                cellule.font = police_entete
            else:
                cellule.font = police_sigle if index == 0 else police_nom
                if ligne % 2 == 0:
                    cellule.fill = fond_alterne


def creer_classeur(essences, avec_comptes, lignes_par_bloc):
    if lignes_par_bloc < 1:
        raise ValueError("Le nombre de lignes par bloc doit être positif.")
    classement = sorted(avec_comptes, key=lambda ligne: (-int(ligne[3]), cle_essence(ligne[:3])))
    selection = [ligne[:3] for ligne in classement[:3 * lignes_par_bloc]]

    classeur = Workbook()
    liste = classeur.active
    liste.title = "siglenom"
    ecrire_bloc(liste, 1, sorted(essences, key=cle_essence))
    liste.auto_filter.ref = liste.dimensions

    impression = classeur.create_sheet("siglenomprint")
    taille, reste = divmod(len(selection), 3)
    debut = 0
    for index, colonne in enumerate((1, 5, 9)):
        fin = debut + taille + (index < reste)
        ecrire_bloc(impression, colonne, sorted(selection[debut:fin], key=cle_essence))
        debut = fin
    impression.column_dimensions["D"].width = 2
    impression.column_dimensions["H"].width = 2
    impression.print_area = impression.dimensions
    impression.print_title_rows = "1:1"
    impression.page_setup.orientation = "landscape"
    impression.page_setup.paperSize = impression.PAPERSIZE_A4
    impression.page_margins = PageMargins(left=0.25, right=0.25, top=0.25, bottom=0.25, header=0, footer=0)
    impression.page_setup.fitToWidth = 1
    impression.page_setup.fitToHeight = 1
    impression.sheet_properties.pageSetUpPr.fitToPage = True
    impression.print_options.horizontalCentered = True
    for feuille in classeur:
        feuille.freeze_panes = "A2"
        feuille.sheet_view.showGridLines = False
    return classeur


def generer_classeur(dossier, lignes_par_bloc):
    essences = lire_csv(dossier / "siglenom-CDNNDG.csv", CHAMPS_CSV)
    avec_comptes = lire_csv(dossier / "siglenom_with_count-CDNNDG.csv", CHAMPS_COMPTES)
    if Counter(essences) != Counter(ligne[:3] for ligne in avec_comptes):
        raise ValueError("Les deux CSV ne contiennent pas les mêmes essences.")
    creer_classeur(essences, avec_comptes, lignes_par_bloc).save(dossier / CLASSEUR_CDN)


def compter_essences(releve, referentiel):
    acronymes = {}
    noms = {}
    with referentiel.open(encoding="utf-8-sig", newline="") as fichier:
        lecteur = csv.DictReader(fichier)
        if not {"Nom officiel", "Acronyme"}.issubset(lecteur.fieldnames or []):
            raise ValueError("Le référentiel doit contenir les colonnes « Nom officiel » et « Acronyme ».")
        for ligne in lecteur:
            nom = (ligne["Nom officiel"] or "").strip()
            cle = cle_arrondissement(nom)
            acronyme = (ligne["Acronyme"] or "").strip().upper()
            if not cle or not re.fullmatch(r"[A-Z]+", acronyme) or cle in acronymes or acronyme in noms:
                raise ValueError("Nom ou acronyme d’arrondissement invalide ou en double dans le référentiel.")
            acronymes[cle] = acronyme
            noms[acronyme] = nom

    comptes = defaultdict(Counter)
    with releve.open(encoding="utf-8-sig", newline="") as fichier:
        lecteur = csv.DictReader(fichier)
        for champ in ("ARROND_NOM", *CHAMPS_CSV):
            if champ not in (lecteur.fieldnames or []):
                raise ValueError(f"Colonne manquante dans {releve.name} · {champ}.")
        non_reconnus = set()
        for ligne in lecteur:
            nom = ligne["ARROND_NOM"] or ""
            cle = cle_arrondissement(nom)
            if acronyme := acronymes.get(cle):
                comptes[acronyme][tuple(ligne[champ] or "" for champ in CHAMPS_CSV)] += 1
            elif cle:
                non_reconnus.add(nom)
    if non_reconnus:
        print(f"Arrondissements absents du référentiel · {', '.join(sorted(non_reconnus))}", file=sys.stderr)
    if not comptes:
        raise ValueError("Aucun arrondissement du relevé ne correspond au référentiel municipal.")
    return comptes, noms


def ecrire_csv(chemin, champs, lignes):
    with chemin.open("w", encoding="utf-8", newline="") as fichier:
        ecrivain = csv.writer(fichier)
        ecrivain.writerow(champs)
        ecrivain.writerows(lignes)


def convertir_pdf(classeurs, destination, profil):
    executable = shutil.which("libreoffice")
    if not executable:
        raise ValueError("LibreOffice Calc est requis pour produire les PDF. Lance just deps.")
    runtime = profil.parent / "runtime"
    runtime.mkdir(mode=0o700)
    resultat = subprocess.run(
        [executable, f"-env:UserInstallation={profil.resolve().as_uri()}", "--headless",
         "--convert-to", "pdf:calc_pdf_Export", "--outdir", str(destination), *map(str, classeurs)],
        capture_output=True, text=True, timeout=180,
        env={**os.environ, "XDG_RUNTIME_DIR": str(runtime.resolve()),
             "XDG_CACHE_HOME": str((profil.parent / "cache").resolve())},
    )
    if resultat.returncode:
        raise ValueError(f"Échec de la conversion PDF par LibreOffice.\n{resultat.stderr.strip()}")
    for classeur in classeurs:
        pdf = destination / classeur.with_suffix(".pdf").name
        if not pdf.is_file() or not pdf.stat().st_size:
            raise ValueError(f"LibreOffice n’a pas produit {pdf.name}.\n{resultat.stderr.strip()}")


def installer_exports(source, destination):
    # Le dossier géré contient uniquement les exports de la génération courante.
    if not source.is_dir() or source.is_symlink():
        raise ValueError(f"Répertoire d’exports introuvable · {source}")
    with TemporaryDirectory(prefix=".siglenom-precedent.", dir=destination.parent) as sauvegarde:
        precedent = Path(sauvegarde) / destination.name
        if destination.exists() or destination.is_symlink():
            destination.rename(precedent)
        try:
            source.rename(destination)
        except OSError:
            if precedent.exists() or precedent.is_symlink():
                precedent.rename(destination)
            raise


def exporter_arrondissements(releve, referentiel, destination, lignes_par_bloc):
    comptes, noms = compter_essences(releve, referentiel)
    with TemporaryDirectory(prefix=".siglenom.", dir=destination.parent) as temporaire:
        travail = Path(temporaire)
        exports = travail / "exports"
        impression = travail / "impression"
        exports.mkdir()
        impression.mkdir()
        classeurs = []
        for acronyme, essences in sorted(comptes.items()):
            suffixe = f"-{acronyme}"
            nom_classeur = f"SigleNom{suffixe}.xlsx"
            avec_comptes = [(*essence, nombre) for essence, nombre in
                           sorted(essences.items(), key=lambda entree: (-entree[1], entree[0]))]
            liste = [ligne[:3] for ligne in avec_comptes]
            ecrire_csv(exports / f"siglenom{suffixe}.csv", CHAMPS_CSV, liste)
            ecrire_csv(exports / f"siglenom_with_count{suffixe}.csv", CHAMPS_COMPTES, avec_comptes)
            classeur = creer_classeur(liste, avec_comptes, lignes_par_bloc)
            feuille = classeur["siglenomprint"]
            feuille.oddHeader.center.text = noms[acronyme].replace("&", "&&")
            feuille.oddHeader.center.size = 10
            feuille.page_margins.top = 0.40
            feuille.page_margins.header = 0.13
            classeur.save(exports / nom_classeur)
            classeur.remove(classeur["siglenom"])
            classeurs.append(impression / nom_classeur)
            classeur.save(classeurs[-1])
        convertir_pdf(classeurs, exports, travail / "libreoffice")
        installer_exports(exports, destination)


def envoyer_classeur(chemin, destinataire, configuration):
    hote = configuration.get("INFOARBO_SMTP_HOST")
    expediteur = configuration.get("INFOARBO_SMTP_FROM")
    utilisateur = configuration.get("INFOARBO_SMTP_USER")
    mot_de_passe = configuration.get("INFOARBO_SMTP_PASSWORD")
    if not hote or not expediteur:
        raise ValueError("Configure INFOARBO_SMTP_HOST et INFOARBO_SMTP_FROM pour l’envoi.")
    if bool(utilisateur) != bool(mot_de_passe):
        raise ValueError("Renseigne ensemble INFOARBO_SMTP_USER et INFOARBO_SMTP_PASSWORD.")
    port = int(configuration.get("INFOARBO_SMTP_PORT", "587"))
    if not 1 <= port <= 65535:
        raise ValueError("INFOARBO_SMTP_PORT doit être compris entre 1 et 65535.")

    message = EmailMessage()
    message["From"] = Address(addr_spec=expediteur)
    message["To"] = Address(addr_spec=destinataire)
    message["Subject"] = "Répertoire des essences de Côte-des-Neiges–Notre-Dame-de-Grâce"
    message["Date"] = formatdate(localtime=True)
    message.set_content("Bonjour,\n\nLe classeur des essences recensées dans l’arrondissement est joint à ce courriel.\n")
    message.add_attachment(
        chemin.read_bytes(), maintype="application",
        subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet", filename=chemin.name,
    )

    contexte_tls = ssl.create_default_context()
    if port == 465:
        connexion = smtplib.SMTP_SSL(hote, port, timeout=30, context=contexte_tls)
    else:
        connexion = smtplib.SMTP(hote, port, timeout=30)
    with connexion as smtp:
        if port != 465:
            smtp.starttls(context=contexte_tls)
        if utilisateur:
            smtp.login(utilisateur, mot_de_passe)
        smtp.send_message(message)


def main():
    parser = argparse.ArgumentParser(description="Génère les répertoires d’essences ou envoie le classeur par courriel.")
    commandes = parser.add_subparsers(dest="commande", required=True)
    generer = commandes.add_parser("generer")
    generer.add_argument("dossier", type=Path)
    generer.add_argument("lignes_par_bloc", type=int)
    exporter = commandes.add_parser("exporter")
    exporter.add_argument("releve", type=Path)
    exporter.add_argument("referentiel", type=Path)
    exporter.add_argument("destination", type=Path)
    exporter.add_argument("lignes_par_bloc", type=int)
    installer = commandes.add_parser("installer")
    installer.add_argument("source", type=Path)
    installer.add_argument("destination", type=Path)
    envoyer = commandes.add_parser("envoyer")
    envoyer.add_argument("classeur", type=Path)
    envoyer.add_argument("destinataire")
    args = parser.parse_args()

    try:
        if args.commande == "generer":
            generer_classeur(args.dossier, args.lignes_par_bloc)
        elif args.commande == "exporter":
            exporter_arrondissements(args.releve, args.referentiel, args.destination, args.lignes_par_bloc)
            print(args.destination)
        elif args.commande == "installer":
            installer_exports(args.source, args.destination)
        else:
            if not args.classeur.is_file():
                parser.exit(1, "Classeur introuvable. Lance just siglenom-cdn.\n")
            envoyer_classeur(args.classeur, args.destinataire, os.environ)
            print(f"Courriel accepté par le serveur SMTP pour {args.destinataire}.")
    except subprocess.TimeoutExpired:
        parser.exit(1, "La conversion PDF a dépassé le délai de 180 secondes.\n")
    except (OSError, ValueError, csv.Error, MessageError) as erreur:
        parser.exit(1, f"{erreur}\n")


if __name__ == "__main__":
    main()
