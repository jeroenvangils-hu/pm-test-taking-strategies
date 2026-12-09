import logging
import os
import csv
from pathlib import Path

import helpers

from dotenv import load_dotenv

logging.basicConfig(level=logging.WARNING)



# ======================
# PSEUDONIMISERING MAPPINGS
# ======================

# Mapping-lijsten voor pseudonimisatie
kandidaat_id_map = []  # [{'org': ..., 'pseudo': ...}]
resultaat_id_map = []  # [{'org': ..., 'pseudo': ...}]

# Bestandsnamen voor mapping-export
KANDIDAAT_MAP_CSV = 'kandidaat_id_map.csv'
RESULTAAT_MAP_CSV = 'resultaat_id_map.csv'

# Startwaarden voor alternatieve ID's
KANDIDAAT_ID_START = 1000000
RESULTAAT_ID_START = 9000000

# Laad environment variabelen
load_dotenv()

def write_mapping_csv(mapping, filename):
    """Schrijf een mapping-lijst naar een CSV-bestand met kolommen: origineel, pseudo."""
    with open(filename, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f, delimiter=';')
        writer.writerow(['origineel', 'pseudo'])
        for entry in mapping:
            writer.writerow([entry['org'], entry['pseudo']])

def read_mapping_csv(filename):
    """Lees een mapping-lijst uit een CSV-bestand en retourneer als lijst van dicts."""
    mapping = []
    if not os.path.exists(filename):
        return mapping
    with open(filename, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f, delimiter=';')
        for row in reader:
            mapping.append({'org': row['origineel'], 'pseudo': int(row['pseudo'])})
    return mapping

def get_pseudo_id(orig_id, id_map, start_value):
    """Geef een pseudoniem ID terug voor een origineel ID. Bestaand = hergebruik, anders nieuw genereren."""
    for entry in id_map:
        if entry['org'] == orig_id:
            return entry['pseudo']
    pseudo = start_value + len(id_map)
    id_map.append({'org': orig_id, 'pseudo': pseudo})
    return pseudo

# ======================
# PSEUDONIMISERING HOOFDLOGICA
# ======================
def pseudonimize_csv_files(toets, input_folder=None, archive_folder=None):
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
    except ValueError as e:
        logging.error(f"Kan vereiste kolommen niet vinden in {afname_file.name}: {e}")
        return False

    logging.info(f"\n Processing {'Afnamenaam':<50} voor Toets: {toets}")
    logging.info("-" * 100)
    already_pseudonimized = False

    for row in afname_rows:
        if len(row) <= max(afnamenaam_idx, kandidaatid_idx, resultaatid_idx): # Skip regels die niet genoeg kolommen hebben
            continue
        
        afnamenaam = row[afnamenaam_idx]
        kandidaatid = row[kandidaatid_idx]
        resultaatid = row[resultaatid_idx]

        if all(val.strip() == '' for val in [afnamenaam, kandidaatid, resultaatid]): # Skip regels waar alle waarden leeg zijn
            continue
   
        # controleren of niet al is gepseudonimiseerd (om dubbele pseudonimisatie te voorkomen)
        if (kandidaatid == '0' or resultaatid == '0' or (KANDIDAAT_ID_START <= int(kandidaatid) < KANDIDAAT_ID_START + 1000000)):
            logging.error(f"Bestand overgeslagen: reeds gepseudonimiseerd (kandidaatid={kandidaatid})")
            already_pseudonimized = True
            break

        row_result = pseudonimize_afname_row(afnamenaam, kandidaatid, resultaatid, folder_path)
        if row_result[0]:
            # replace values in original row with pseudonimized values
            row[kandidaatid_idx] = row_result[1]
            row[resultaatid_idx] = row_result[2]
        else:
            row[kandidaatid_idx] = row_result[1]
            row[resultaatid_idx] = row_result[2]

    # schrijf de mapping lijsten terug 
    if not already_pseudonimized:
        with open(afname_file, 'w', encoding='utf-8', newline='') as outf:
            writer = csv.writer(outf, delimiter=';')
            writer.writerow(afname_header)  # Schrijf de header terug
            writer.writerows(afname_rows)

        # Verplaats oude Afnamelog_-bestanden die niet gepseudonimiseerd zijn
        if archive_folder:
            archive_path = Path(archive_folder) / helpers.get_last_folder_name(folder_path)
            helpers.ensure_folder_exists(archive_path)
            for log_file in folder_path.glob('Afnamelog_*.csv'):
                # Extract resultaatid uit bestandsnaam
                try:
                    resultaatid_str = log_file.name.split('_')[1].split('.')[0]
                    if not resultaatid_str.isdigit():
                        logging.warning(f"Oud logbestand {log_file.name} heeft ongeldige resultaatid in naam, wordt niet gearchiveerd.")    
                        continue

                    resultaatid_int = int(resultaatid_str)
                    if not (RESULTAAT_ID_START <= resultaatid_int < RESULTAAT_ID_START + 1000000):
                        log_file.rename(archive_path / log_file.name)
                        logging.info(f"Oud logbestand {log_file.name} verplaatst naar archief: {archive_path}")
                except Exception as e:
                    logging.error(f"Fout bij archiveren van {log_file.name}: {e}")

    return True

# een rij pseudonimiseren: afnamenaam, kandidaatid, resultaatid
def pseudonimize_afname_row(afnamenaam, kandidaatid, resultaatid, folder_path):
    # Sla regels zonder ResultaatID over
    if resultaatid.strip() == '':
        return (False, 0, resultaatid)

    # Pseudonimiseer kandidaatId en resultaatid
    pseudo_kandidaatid = get_pseudo_id(kandidaatid, kandidaat_id_map, KANDIDAAT_ID_START)
    pseudo_resultaatid = get_pseudo_id(resultaatid, resultaat_id_map, RESULTAAT_ID_START)

    log_file_path = helpers.find_afnamelog_file(folder_path, resultaatid)
    result_file_name = Path(folder_path) / f"Afnamelog_{pseudo_resultaatid}.csv"
    if log_file_path:
        try:
            with open(log_file_path, 'r', encoding='utf-8') as logf:
                log_reader = list(csv.reader(logf, delimiter=';'))
                log_header = log_reader[0] if log_reader else None
                if log_header and (log_header[0].startswith('Tijdstip') or log_header[0].startswith('\ufeffTijdstip')):
                    try:
                        kandidaatid_idx_log = log_header.index('KandidaatID')
                        resultaatid_idx_log = log_header.index('ResultaatID')
                    except ValueError as e:
                        logging.error(f'Kolom niet gevonden in logbestand: {e}')
                        return (False, 0, resultaatid)

                    for log_row in log_reader[1:]:  # Skip header row
                        if len(log_row) > max(kandidaatid_idx_log, resultaatid_idx_log):
                            # Vervang in log_row de KandidaatId en ResultaatId door de pseudoniemen
                            log_row[kandidaatid_idx_log] = str(pseudo_kandidaatid)
                            log_row[resultaatid_idx_log] = str(pseudo_resultaatid)
                    # schrijf alles naar nieuw bestand
                    with open(result_file_name, 'w', encoding='utf-8', newline='') as outf:
                        writer = csv.writer(outf, delimiter=';')
                        writer.writerows(log_reader)
                    logging.info(f"Logbestand {log_file_path.name} gepseudonimiseerd en opgeslagen als {result_file_name}")
                    return (True, pseudo_kandidaatid, pseudo_resultaatid)
                else:
                    logging.error(f"Bestand {log_file_path.name} bestaat maar is geen tijdstipbestand.")
                    return (False, 0, resultaatid)
        except Exception as e:
            logging.error(f"Fout bij openen van {log_file_path.name}: {e}")
            return (False, 0, resultaatid)
    else:
        logging.warning(f"Afnamelog-bestand niet gevonden: Afnamelog_{resultaatid}.csv - kandidaatID: {kandidaatid}")
        return (False, 0, resultaatid)



# ======================
# HOOFDPROCESSING
# ======================
def process_input_file(input_file, tests_to_process, archive_folder):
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

    global kandidaat_id_map, resultaat_id_map
    # Probeer bestaande mapping-bestanden te laden (indien aanwezig)
    kandidaat_id_map = read_mapping_csv(KANDIDAAT_MAP_CSV)
    resultaat_id_map = read_mapping_csv(RESULTAAT_MAP_CSV)

    with open(input_path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f, delimiter=';')
        for row in reader:
            toets = row.get('Toets')
            folder = row.get('Folder')

            # Filter op toetsnaam indien nodig
            if filter_tests is not None and (not toets or toets not in filter_tests):
                logging.warning(f"Toets '{toets}' wordt overgeslagen (niet in TESTS_TO_PROCESS)")
                continue

            if toets and folder:
                logging.info(f"Verwerken Toets: {toets}, Folder: {folder}")
                try:
                    result = pseudonimize_csv_files(toets, folder, archive_folder)
                    if result:
                        logging.warning(f"Verwerking van folder {folder} voltooid.")
                    else:
                        logging.warning(f"Fout bij verwerking van folder {folder}.")
                except Exception as e:
                    logging.error(f"Fout bij verwerking van rij in input file: {e}")

    # Schrijf mapping-lijsten na verwerking
    write_mapping_csv(kandidaat_id_map, KANDIDAAT_MAP_CSV)
    write_mapping_csv(resultaat_id_map, RESULTAAT_MAP_CSV)
    
if __name__ == "__main__":
    logging.info("Starten van applicatie...")
    # Lees INPUT_FILE uit .env
    input_file = os.getenv("INPUT_FILE")
    if not input_file:
        logging.error("INPUT_FILE niet gevonden in .env bestand.")
        exit(1)

    tests_to_process = os.getenv("TESTS_TO_PROCESS", "all")
    archive_folder = os.getenv("ARCHIVE_FOLDER", "c:/temp/pm-archive")
    process_input_file(input_file, tests_to_process, archive_folder)
    logging.info("Applicatie gestopt.")