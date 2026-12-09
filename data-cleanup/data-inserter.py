import logging
import os
import csv
from pathlib import Path

import db 
import helpers

from dotenv import load_dotenv

logging.basicConfig(level=logging.WARNING)

# Laad environment variabelen
load_dotenv()

# process all files
def process_csv_files(input_folder = None, conn = None, toets_id=None):
    """
    Hoofdproces: zoekt en verwerkt afnamebestand en bijbehorende logbestanden.
    """
    if not conn:
        logging.error("Geen databaseverbinding beschikbaar.")
        return False
    if not toets_id:
        logging.error("Geen toets_id meegegeven.")
        return False
    if not input_folder:
        logging.error("Input_folder niet meegegeven")
        return False
    folder_path = Path(input_folder)
    if not folder_path.exists():
        logging.error(f"Folder niet gevonden: {input_folder}")
        return False

    afname_file, afname_header, afname_rows = helpers.find_afname_file(folder_path)
    if not afname_file:
        logging.error("Geen afnamebestand gevonden in de folder.")
        return False
    logging.info(f"Afnamebestand gevonden: {afname_file.name}")

    try:
        afnamenaam_idx = afname_header.index('#afnamenaam')
        kandidaatid_idx = afname_header.index('kandidaatid')
        resultaatid_idx = afname_header.index('resultaatid')
        cijfer_idx = afname_header.index('cijfer')
        geslaagd_idx = afname_header.index('geslaagd')
    except ValueError as e:
        logging.error(f"Kan vereiste kolommen niet vinden in {afname_file.name}: {e}")
        return False

    logging.info(f"\n Processing{'Afnamenaam':<50} {'KandidaatID':<15} {'ResultaatID':<15} {'Cijfer':<10} {'Geslaagd':<10}")
    logging.info("-" * 100)

    for row in afname_rows:
        handle_afname_row(row, afnamenaam_idx, kandidaatid_idx, resultaatid_idx, cijfer_idx, geslaagd_idx,folder_path, conn, toets_id)
    return True

# handle afname 
def handle_afname_row(row, afnamenaam_idx, kandidaatid_idx, resultaatid_idx, cijfer_idx, geslaagd_idx, folder_path, conn, toets_id):
    """
    Verwerk één regel uit het afnamebestand en zoek bijbehorend logbestand.
    """
    if len(row) <= max(afnamenaam_idx, kandidaatid_idx, resultaatid_idx, cijfer_idx):
        return
    afnamenaam = row[afnamenaam_idx]
    kandidaatid = row[kandidaatid_idx]
    resultaatid = row[resultaatid_idx]
    cijfer = row[cijfer_idx]
    geslaagd = row[geslaagd_idx]
    # Sla regels zonder ResultaatID over
    if resultaatid.strip() == '':
        return
    # Skip regels waar alle waarden leeg zijn
    if all(val.strip() == '' for val in [afnamenaam, kandidaatid, resultaatid, cijfer, geslaagd]):
        return
    logging.info(f"{afnamenaam:<50} {kandidaatid:<15} {resultaatid:<15} {cijfer:<10} {geslaagd:<10}")
    # Voeg toetsafname toe aan db
    afname_id = db.insert_toetsafname(conn, kandidaatid, toets_id, resultaatid, helpers.to_decimal_1(cijfer), helpers.to_bool_with_identifier(geslaagd))

    log_file_path = helpers.find_afnamelog_file(folder_path, resultaatid)
    if log_file_path:
        try:
            with open(log_file_path, 'r', encoding='utf-8') as logf:
                log_reader = csv.reader(logf, delimiter=';')
                log_header = next(log_reader, None)
                if log_header and (log_header[0].startswith('Tijdstip') or log_header[0].startswith('\ufeffTijdstip')):
                    # Verwerk logregels en voeg toe aan db
                    for log_row in log_reader:
                        try:
                            tijdstip_idx = log_header.index('Tijdstip') if 'Tijdstip' in log_header else log_header.index('\ufeffTijdstip')
                            actie_idx = log_header.index('Actie')
                            vraagnr_idx = log_header.index('Vraagnr')
                            vraagid_idx = log_header.index('VraagID')
                            resultaat_idx = log_header.index('Resultaat')
                            textlengte_idx = log_header.index('Tekstlengte')
                            htmllengte_idx = log_header.index('HTML lengte')
                            score_idx = log_header.index('Score')
                        except ValueError as e:
                            logging.error(f'Kolom niet gevonden in logbestand: {e}')
                            break
                        if len(log_row) > max(tijdstip_idx, actie_idx, vraagnr_idx, vraagid_idx, resultaat_idx, score_idx):
                            datumtijd = log_row[tijdstip_idx]
                            actie = log_row[actie_idx].strip()
                            if (actie == 'Opent blokintro'):
                                bloknr = log_row[vraagnr_idx]  # Using vraagnr column for bloknr in this case
                                # Voeg blokintro toe aan db
                                db.insert_afnamelogregel_blokintro(conn, afname_id, datumtijd, actie, bloknr)
                            else:
                                vraagnr = helpers.to_int_or_null(log_row[vraagnr_idx])
                                vraagid = helpers.to_int_or_null(log_row[vraagid_idx])
                                resultaat = log_row[resultaat_idx]
                                score = helpers.to_decimal_1(log_row[score_idx])
                                tekstlengte = helpers.to_int_or_null(log_row[textlengte_idx]) 
                                htmllengte = helpers.to_int_or_null(log_row[htmllengte_idx])
                                # Voeg logregel toe aan db
                                db.insert_afnamelogregel(conn, afname_id, datumtijd, actie, vraagnr, vraagid, resultaat, score, tekstlengte, htmllengte)
                else:
                    logging.error(f"Bestand {log_file_path.name} bestaat maar is geen tijdstipbestand.")
        except Exception as e:
            logging.error(f"Fout bij openen van {log_file_path.name}: {e}")
    else:
        logging.warning(f"Afnamelog-bestand niet gevonden: Afnamelog_{resultaatid}.csv - kandidaatID: {kandidaatid}")

def process_input_file(input_file, tests_to_process):
    """
    Verwerk de input .csv file en haal relevante kolommen op.
    """
    input_path = Path(input_file)
    if not input_path.exists():
        logging.error(f"Input file niet gevonden: {input_file}")
        return
    
    tests_to_process = tests_to_process.strip()
    if not tests_to_process or tests_to_process.lower() == "all":
        filter_tests = None
    else:
        filter_tests = set([t.strip() for t in tests_to_process.split("|") if t.strip()])

    with open(input_path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f, delimiter=';')
        for row in reader:
            instituut = row.get('Instituut')
            opleiding = row.get('Opleiding')
            toets = row.get('Toets')
            aantal_blokken = row.get('# blokken')
            aantal_vragen = row.get('# vragen')
            afnamedatum = row.get('Afnamedatum')
            folder =  row.get('Folder')

            # Filter op toetsnaam indien nodig
            if filter_tests is not None and (not toets or toets not in filter_tests):
                logging.warning(f"Toets '{toets}' wordt overgeslagen (niet in TESTS_TO_PROCESS)")
                continue

            if instituut and opleiding and toets and folder:
                logging.info(f"Verwerken Instituut: {instituut}, Opleiding: {opleiding}, Toets: {toets}, Blokken: {aantal_blokken}, Vragen: {aantal_vragen}, Afnamedatum: {afnamedatum}, Folder: {folder}")
                conn = db.get_db_connection()
                try:
                    db.get_or_create_instituut(conn, instituut)
                    opleiding_id = db.get_or_create_opleiding(conn, instituut, opleiding)    
                    toets_id = db.insert_toets_with_check(conn, toets, opleiding_id, afnamedatum, aantal_blokken, aantal_vragen)
                    result = process_csv_files(folder, conn, toets_id)
                    if result:
                        logging.info(f"Verwerking van folder {folder} voltooid.")
                    else:
                        logging.warning(f"Fout bij verwerking van folder {folder}.")
                except Exception as e:
                    logging.error(f"Fout bij verwerking van rij in input file: {e}")
                finally:
                    conn.close()
                

if __name__ == "__main__":
    logging.info("Starten van applicatie...")
    # Lees INPUT_FILE uit .env
    input_file = os.getenv("INPUT_FILE")
    if not input_file:
        logging.error("INPUT_FILE niet gevonden in .env bestand.")
        exit(1)

    tests_to_process = os.getenv("TESTS_TO_PROCESS", "all")
    process_input_file(input_file, tests_to_process)
    logging.info("Applicatie gestopt.")