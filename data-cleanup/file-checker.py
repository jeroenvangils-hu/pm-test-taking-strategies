from pathlib import Path
import re
from collections import Counter

# Pad naar de folder met CSV-bestanden
FOLDER = 'C:\\Projects\\Data\\Processdata-Testvision\\HBO-ICT-S1\\MOD middag'
#FOLDER = 'C:\Projects\Data\Processdata-Testvision\ILC-LifeSciences\MOLMIC5V-18'  # Pas eventueel aan
#FOLDER = 'C:\Projects\Data\Processdata-Testvision\ILC-LifeSciences\VIA1V-24'
#FOLDER='C:\Projects\Data\Processdata-Testvision\ILC-LifeSciences\MMD5V-18'


def extract_number(filename):
    # Zoek een nummer direct na 'Afnamelog_' en vóór een extensie of niet-digitale tekens
    match = re.search(r'Afnamelog_(\d+)', filename)
    if match:
        return match.group(1)
    return None

def main():
    folder = Path(FOLDER)
    if not folder.exists() or not folder.is_dir():
        print(f"Folder niet gevonden: {FOLDER}")
        return
    nummers = []
    for file in folder.glob('*.csv'):
        nummer = extract_number(file.name)
        if nummer:
            nummers.append(nummer)
        else:
            print(f"Waarschuwing: geen nummer gevonden in {file.name}")
    unieke_nummers = set(nummers)
    if len(unieke_nummers) != len(nummers):
        print("Niet-unieke nummers gevonden!")
        c = Counter(nummers)
        for nummer, count in c.items():
            if count > 1:
                print(f"Nummer {nummer} komt {count} keer voor.")
    else:
        print("Alle nummers zijn uniek.")
    print(f"Aantal unieke nummers: {len(unieke_nummers)}")
    print(f"Nummers: {sorted(unieke_nummers)}")

if __name__ == "__main__":
    main()
