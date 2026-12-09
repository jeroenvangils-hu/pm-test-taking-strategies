import csv
import logging
import os
import re
import chardet
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP

# Converteert een waarde naar een Decimal met 1 cijfer achter de komma (afronden). Geeft None terug als conversie niet lukt.
def to_decimal_1(value):
    try:
        d = Decimal(str(value).replace(',', '.'))
        return d.quantize(Decimal('0.0'), rounding=ROUND_HALF_UP)
    except Exception:
        return None

# Converteert een waarde naar een Decimal met 2 cijfers achter de komma (afronden). Geeft None terug als conversie niet lukt.
def to_decimal_2(value):
    try:
        d = Decimal(str(value).replace(',', '.'))
        return d.quantize(Decimal('0.00'), rounding=ROUND_HALF_UP)
    except Exception:
        return None


# Converteert een string naar een integer. Geeft None terug als conversie niet lukt.
def to_int_or_null(value):
    try:
        return int(value)
    except Exception:
        return None

# controleert of een waarde overeenkomt met een bepaalde tekst en geeft boolean terug    
def to_bool_with_identifier(value, identifier=['yes', 'true', '1']):
    if isinstance(value, str):
        return value.strip().lower() in identifier
    return bool(value)


# Controleer of encoding een van de gangbare utf-8 varianten is
def is_utf8_encoding(encoding):
    if not encoding:
        return False
    utf8_aliases = {'utf-8', 'utf_8', 'utf8', 'utf-8-sig'}
    return encoding.replace('_', '-').lower() in utf8_aliases

# Detecteer encoding van een bestand
def detect_encoding(file_path):
    with open(file_path, 'rb') as f:
        rawdata = f.read(4096)
        result = chardet.detect(rawdata)
        return result['encoding']

# Converteer bestand naar utf-8 indien nodig
def ensure_utf8(file_path):
    encoding = detect_encoding(file_path)
    if not is_utf8_encoding(encoding):
        # Lees in originele encoding, schrijf opnieuw weg als utf-8
        with open(file_path, 'r', encoding=encoding, errors="replace") as f:
            content = f.read()
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(content)
        return True
    return False

# Zoek het afnamebestand en retourneer pad, header, en alle rijen.
def find_afname_file(folder_path):
    for file in folder_path.glob('*.csv'):
        try:
            # Check and convert to utf-8 if needed
            ensure_utf8(file)
            with open(file, 'r', encoding='utf-8') as f:
                reader = list(csv.reader(f, delimiter=';'))
                first_row = reader[0] if reader else None
                if first_row and first_row[0].startswith('#afnamenaam'):
                    return file, first_row, reader[1:]  # Skip header row
        except Exception as e:
            logging.error(f"Fout bij openen van {file.name}: {e}")
    return None, None, None

# Zoek het Afnamelog-bestand bij een resultaatid, waarbij de bestandsnaam begint met 'Afnamelog_{resultaatid}'.
def find_afnamelog_file(folder_path, resultaatid):
    pattern = f"Afnamelog_{resultaatid}*.csv"
    matches = list(folder_path.glob(pattern))
    return matches[0] if matches else None

# Controleer of een folder bestaat, en maak deze aan indien nodig.
def ensure_folder_exists(folder_path):
    path = Path(folder_path)
    if not path.exists():
        path.mkdir(parents=True, exist_ok=True)
    return folder_path

# Geeft de naam van de laatste folder (diepste niveau) uit een pad.
def get_last_folder_name(folder_path):
    path = Path(folder_path)
    return path.name

# Converteer een bestandsnaam naar een geldige bestandsnaam door ongeldige tekens te verwijderen en spaties te vervangen door underscores.
def create_file_name(name, fallback='bestand'):
    """
    Maak een valide bestandsnaam:
    - alles in kleine letters
    - spaties worden underscores
    - ongeldige bestandsnaamtekens worden verwijderd
    """
    if name is None:
        return fallback

    clean_name = str(name).strip().lower()
    clean_name = re.sub(r'\s+', '_', clean_name)
    clean_name = re.sub(r'[<>:"/\\|?*\x00-\x1F]', '', clean_name)
    clean_name = re.sub(r'_+', '_', clean_name).strip('._')

    return clean_name or fallback

# formateer een dataframe voor export
def format_dataframe_for_csv_export(dataframe):
    """
    Formatteert een pandas DataFrame voor CSV-export zodat:
    - integer-kolommen (zoals vraagnr, vraagid/vraag_id, score, actie_nr, kandidaat_id, resultaat_id etc.)
      als geheel getal (integer) zonder .0 worden geëxporteerd.
    - decimale/float kolommen (inclusief Decimal objecten uit PostgreSQL zoals gemiddelde_responstijd_seconden)
      worden geconverteerd naar float zodat ze met een decimale komma (,) kunnen worden weggeschreven.
    """
    if dataframe is None or dataframe.empty:
        return dataframe

    import pandas as pd

    export_df = dataframe.copy()
    target_int_columns = {
        "vraagnr",
        "vraag_nr",
        "p_vraagnr",
        "n_vraagnr",
        "delta_vraagnr",
        "vraagid",
        "vraag_id",
        "score",
        "kandidaat_id",
        "kandidaatid",
        "resultaat_id",
        "resultaatid",
        "toets_id",
        "toetsafname_id",
        "opleiding_id",
        "actie_nr",
        "actienr",
        "event_nr",
        "vraagbezoek_nr",
        "aantal_bezoeken_met_antwoord",
        "tekstlengte",
        "htmllengte",
        "toetstijd",
        "toets_fase",
    }

    for col in export_df.columns:
        col_name_lower = str(col).strip().lower()
        if col_name_lower in target_int_columns:
            try:
                numeric_s = pd.to_numeric(export_df[col], errors="coerce")
                if export_df[col].notna().sum() == numeric_s.notna().sum():
                    export_df[col] = numeric_s.round().astype("Int64")
            except Exception:
                pass
        elif pd.api.types.is_bool_dtype(export_df[col]) or pd.api.types.is_datetime64_any_dtype(export_df[col]):
            continue
        else:
            first_valid = export_df[col].dropna().iloc[0] if export_df[col].notna().any() else None
            if isinstance(first_valid, bool):
                continue
            try:
                if export_df[col].dtype == object or pd.api.types.is_float_dtype(export_df[col]):
                    numeric_s = pd.to_numeric(export_df[col], errors="coerce")
                    if export_df[col].notna().any() and export_df[col].notna().sum() == numeric_s.notna().sum():
                        export_df[col] = numeric_s
            except Exception:
                pass

    return export_df

# haal een lijst van vraagnr op waarbij een bepaalde kolom True of vergelijkbare waarde heeft (bijv. 'true', '1', 'yes')
# wordt gebruikt om een lijst van vraagnummers te krijgen die bijvoorbeeld als 'rapid' zijn gemarkeerd in een DataFrame
def extract_rapid_vraagnrs(df, column_name):
    if df is None or df.empty or column_name not in df.columns or "vraagnr" not in df.columns:
        return []

    import pandas as pd
    mask = df[column_name].astype(str).str.lower().isin(['true', '1', 't', 'yes']) | (df[column_name] == True)
    valid_vr = df.loc[mask, 'vraagnr'].dropna()
    results = []
    for v in valid_vr:
        try:
            val_int = int(round(float(v)))
            results.append(str(val_int))
        except (ValueError, TypeError):
            results.append(str(v).strip())

    return sorted(list(set(results)), key=lambda x: int(x) if x.isdigit() else str(x))

