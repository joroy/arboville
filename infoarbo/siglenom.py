import argparse
from collections import Counter
import csv
from email.errors import MessageError
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate
import os
from pathlib import Path
import smtplib
import ssl
import unicodedata

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins


CHAMPS_CSV = ("Sigle", "Essence_latin", "Essence_fr")
ENTETES = ("Sigle", "Nom latin", "Nom français")
CLASSEUR = "SigleNom.xlsx"


def lire_csv(chemin, champs):
    with chemin.open(encoding="utf-8-sig", newline="") as fichier:
        lecteur = csv.reader(fichier)
        if next(lecteur, None) != list(champs):
            raise ValueError(f"Colonnes inattendues dans {chemin.name}.")
        lignes = [tuple(ligne) for ligne in lecteur]
    if not lignes or any(len(ligne) != len(champs) for ligne in lignes):
        raise ValueError(f"Fichier vide ou ligne incomplète dans {chemin.name}.")
    return lignes


def cle_essence(essence):
    sigle, latin, francais = essence
    return tuple(
        "".join(c for c in unicodedata.normalize("NFKD", nom.strip().casefold()) if not unicodedata.combining(c))
        for nom in (latin or francais or sigle, sigle, francais)
    ) + essence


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


def generer_classeur(dossier, lignes_par_bloc):
    if lignes_par_bloc < 1:
        raise ValueError("Le nombre de lignes par bloc doit être positif.")
    essences = lire_csv(dossier / "siglenom.csv", CHAMPS_CSV)
    avec_comptes = lire_csv(dossier / "siglenom_with_count.csv", (*CHAMPS_CSV, "count_star()"))
    if Counter(essences) != Counter(ligne[:3] for ligne in avec_comptes):
        raise ValueError("Les deux CSV ne contiennent pas les mêmes essences.")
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
    classeur.save(dossier / CLASSEUR)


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
    parser = argparse.ArgumentParser(description="Génère ou envoie le classeur des essences.")
    commandes = parser.add_subparsers(dest="commande", required=True)
    generer = commandes.add_parser("generer")
    generer.add_argument("dossier", type=Path)
    generer.add_argument("lignes_par_bloc", type=int)
    envoyer = commandes.add_parser("envoyer")
    envoyer.add_argument("classeur", type=Path)
    envoyer.add_argument("destinataire")
    args = parser.parse_args()

    try:
        if args.commande == "generer":
            generer_classeur(args.dossier, args.lignes_par_bloc)
        else:
            if not args.classeur.is_file():
                parser.exit(1, "Classeur introuvable. Lance just siglenom-cdn.\n")
            envoyer_classeur(args.classeur, args.destinataire, os.environ)
            print(f"Courriel accepté par le serveur SMTP pour {args.destinataire}.")
    except (OSError, ValueError, csv.Error, MessageError) as erreur:
        parser.exit(1, f"{erreur}\n")


if __name__ == "__main__":
    main()
