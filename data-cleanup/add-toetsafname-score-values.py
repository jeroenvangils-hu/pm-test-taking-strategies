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
        score_idx = afname_header.index('score')
        maxscore_idx = afname_header.index('maxscore')
        resultaatid_idx = afname_header.index('resultaatid')
        #cijfer_idx = afname_header.index('cijfer')
    except ValueError as e:
        logging.error(f"Kan vereiste kolommen niet vinden in {afname_file.name}: {e}")
        return False

    for row in afname_rows:
        handle_afname_row(row, afnamenaam_idx, resultaatid_idx, score_idx, maxscore_idx, folder_path, conn, toets_id)
    return True

# handle afname 
def handle_afname_row(row, afnamenaam_idx, resultaatid_idx, score_idx, maxscore_idx, folder_path, conn, toets_id):
    """
    Verwerk één regel uit het afnamebestand en zoek bijbehorend logbestand.
    """
    if len(row) <= max(afnamenaam_idx, score_idx, maxscore_idx):
        return
    afnamenaam = row[afnamenaam_idx]
    resultaatid = row[resultaatid_idx]
    score = row[score_idx]
    maxscore = row[maxscore_idx]
    # Sla regels zonder ResultaatID over
    if resultaatid.strip() == '':
        return
    # Skip regels waar alle waarden leeg zijn
    if all(val.strip() == '' for val in [afnamenaam, resultaatid, score, maxscore]):
        return
    logging.info(f"{afnamenaam:<50} {resultaatid:<15} {score:<10} {maxscore:<10}")
    # Voeg toetsafname toe aan db
    try:
        db.update_toetsafname_score_by_resultaat_id(conn, resultaatid, helpers.to_decimal_2(score), helpers.to_decimal_2(maxscore))
    except Exception as e:
        logging.error(f"Fout bij updaten van toetsafname: {e}")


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
                    toets_id = db.get_toetsìd_by_name(conn, toets)
                    if not toets_id:
                        logging.error(f"Toets '{toets}' niet gevonden in de database.")
                        continue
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