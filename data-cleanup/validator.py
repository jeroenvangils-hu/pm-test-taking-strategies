import os
import psycopg2
from dotenv import load_dotenv

# Configuratie: toetsnaam instellen
TOETS_NAAM = '2025 - TLSC-BLAV1V-24 - aanvangsblok 1 - blok 1 - V - TOETS1 - 1 - Shift 1'  # Pas aan

# Laad .env variabelen
load_dotenv()

def get_db_connection():
    return psycopg2.connect(
        host=os.getenv('DB_HOST'),
        port=os.getenv('DB_PORT'),
        dbname=os.getenv('DB_NAME'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD')
    )

def fetch_toetsafnames(conn, toets_naam):
    with conn.cursor() as cur:
        cur.execute('''
            SELECT ta.id, ta.kandidaat_id, ta.resultaat_id
            FROM toetsafname ta
            JOIN toets t ON ta.toets_id = t.id
            WHERE t.naam = %s
        ''', (toets_naam,))
        return cur.fetchall()

def fetch_afnamelogregels(conn, toetsafname_id):
    with conn.cursor() as cur:
        cur.execute('''
            SELECT datumtijd, actie, bloknr, vraagnr
            FROM afnamelog
            WHERE toetsafname_id = %s
            ORDER BY datumtijd, id 
        ''', (toetsafname_id,))
        return cur.fetchall()

def validate_afnamelogregels(logregels, kandidaat_id, resultaat_id):
    fouten = []
    acties = [r[1] for r in logregels]
    tijdstippen = [r[0] for r in logregels]

    def check_eerste_actie():
        if not acties or acties[0] != 'Start afname':
            fouten.append('Eerste actie is niet "Start afname"')

    def check_start_toets_na_start_afname():
        if 'Start toets' in acties:
            idx_start_afname = acties.index('Start afname') if 'Start afname' in acties else -1
            idx_start_toets = acties.index('Start toets')
            if idx_start_toets <= idx_start_afname:
                fouten.append('"Start toets" komt niet na "Start afname"')
        else:
            fouten.append('Geen "Start toets" gevonden')

    def check_blok_vraag_open_acties():
        for i, (tijdstip, actie, bloknr, vraagnr) in enumerate(logregels):
            if actie == 'Opent blokintro' and (not bloknr or str(bloknr).strip() == ''):
                fouten.append(f'Regel {i+1}: "Opent blokintro" zonder bloknr')
            if actie == 'Opent vraag' and (not vraagnr or str(vraagnr).strip() == ''):
                fouten.append(f'Regel {i+1}: "Opent vraag" zonder vraagnr')

    def check_eind_toets_na_start_toets():
        if 'Beëindigt toets' in acties and 'Start toets' in acties:
            idx_start_toets = acties.index('Start toets')
            idx_eind_toets = acties.index('Beëindigt toets')
            if idx_eind_toets <= idx_start_toets:
                fouten.append('"Beëindigt toets" komt niet na "Start toets"')

    def check_levert_in_of_klikt_volgende():
        # Sta toe dat tussen 'Opent vraag' en 'Levert antwoord in'/'Klikt volgende'/'Klikt vorige' alleen 'Autom.opgeslagen' en 'Antwoord na opslaan' staan
        allowed_between = {'Autom. opgeslagen', 'Antwoord na opslaan', 'Opslaan reactie'}
        for i, (tijdstip, actie, bloknr, vraagnr) in enumerate(logregels):
            if actie in ('Levert antwoord in', 'Klikt [Volgende]', 'Klikt [Vorige]', 'Opgeslagen door navigeren'):
                # Zoek terug tot 'Opent vraag', mag alleen allowed_between tussen zitten
                j = i - 1
                while j >= 0 and logregels[j][1] in allowed_between:
                    j -= 1
                if j < 0 or logregels[j][1] != 'Opent vraag':
                    fouten.append(f'Regel {i+1}: "{actie}" niet direct na "Opent vraag" (alleen "Autom. opgeslagen"/"Antwoord na opslaan" toegestaan ertussen)')

    def check_acties_tussen_start_en_eind_toets():
        allowed_acties = {
            'Opent vraag', 'Opent blokintro', 'Autom.opgeslagen', 'Levert antwoord in',
            'Klikt volgende', 'Klikt vorige', 'Antwoord na opslaan', 'Opgeslagen door navigeren', 
            'Opslaan reactie'
        }
        if 'Start toets' in acties and 'Beëindigd toets' in acties:
            idx_start = acties.index('Start toets')
            idx_eind = acties.index('Beëindigd toets')
            if idx_eind > idx_start:
                for i in range(idx_start + 1, idx_eind):
                    actie = acties[i]
                    if actie not in allowed_acties:
                        fouten.append(f'Regel {i+1}: Actie "{actie}" niet toegestaan tussen "Start toets" en "Beëindigd toets"')

    # Voer alle checks uit
    check_eerste_actie()
    check_start_toets_na_start_afname()
    check_blok_vraag_open_acties()
    check_eind_toets_na_start_toets()
    check_levert_in_of_klikt_volgende()
    check_acties_tussen_start_en_eind_toets()
    return fouten

def main():
    conn = get_db_connection()
    try:
        fouten_gevonden = False
        toetsafnames = fetch_toetsafnames(conn, TOETS_NAAM)
        for toetsafname_id, kandidaat_id, resultaat_id in toetsafnames:
            logregels = fetch_afnamelogregels(conn, toetsafname_id)
            fouten = validate_afnamelogregels(logregels, kandidaat_id, resultaat_id)
            if fouten:
                fouten_gevonden = True
                print(f'Resultaat {resultaat_id} - Kandidaat {kandidaat_id}, toetsafname {toetsafname_id}:')
                for fout in fouten:
                    print(f'  - {fout}')
        if not fouten_gevonden:
            print('Geen fouten gevonden.')            
    finally:
        conn.close()

if __name__ == "__main__":
    main()
