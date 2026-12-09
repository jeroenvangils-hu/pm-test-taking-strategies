import os
import psycopg2
from psycopg2 import sql
from dotenv import load_dotenv
from pathlib import Path

load_dotenv()

def get_db_connection():
    conn = psycopg2.connect(
        host=os.getenv('DB_HOST'),
        port=os.getenv('DB_PORT'),
        dbname=os.getenv('DB_NAME'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD')
    )
    return conn

# Controleer of instituut bestaat, zo niet: voeg toe
def get_or_create_instituut(conn, naam):
    with conn.cursor() as cur:
        cur.execute('SELECT naam FROM instituut WHERE naam = %s', (naam,))
        result = cur.fetchone()
        if result:
            return result[0]
        cur.execute('INSERT INTO instituut (naam) VALUES (%s)', (naam,))
        conn.commit()
        return naam

# Controleer of opleiding bestaat, zo niet: voeg toe
def get_or_create_opleiding(conn, instituut, naam):
    with conn.cursor() as cur:
        cur.execute('SELECT id FROM opleiding WHERE naam = %s', (naam,))
        result = cur.fetchone()
        if result:
            return result[0]
        cur.execute('INSERT INTO opleiding (naam, instituut) VALUES (%s, %s) RETURNING id', (naam, instituut))
        opleiding_id = cur.fetchone()[0]
        conn.commit()
        return opleiding_id

# Haalt het id van een toets op basis van de naam
def get_toetsìd_by_name(conn, naam):
    with conn.cursor() as cur:
        cur.execute('SELECT id FROM toets WHERE naam = %s', (naam,))
        result = cur.fetchone()
        if result:
            return result[0]
        return None

# Voeg een nieuwe toets toe en retourneer het id
def insert_toets(conn, naam, opleiding_id, afname_datum, aantal_blokken, aantal_vragen):
    with conn.cursor() as cur:
        cur.execute('INSERT INTO toets (naam, opleiding_id, afname_datum, aantal_blokken, aantal_vragen) VALUES (%s, %s, %s, %s, %s) RETURNING id', (naam, opleiding_id, afname_datum, aantal_blokken, aantal_vragen))
        toets_id = cur.fetchone()[0]
        conn.commit()
        return toets_id

# toevoegen van een toets van een kandidaat (toetsafname) met score en geslaagd status
def insert_toetsafname(conn, kandidaat_id, toetsid, resultaatid, score, is_geslaagd):
    with conn.cursor() as cur:
        cur.execute('INSERT INTO toetsafname (kandidaat_id, toets_id, resultaat_id, score, is_geslaagd) VALUES (%s, %s, %s, %s, %s) RETURNING id',
                    (kandidaat_id, toetsid, resultaatid, score, is_geslaagd))
        afname_id = cur.fetchone()[0]
        conn.commit()
        return afname_id

# Toevoegen van een reguliere regel
def insert_afnamelogregel(conn, toetsafname_id, datumtijd, actie, vraagnr, vraagid, resultaat, score, tekstlengte, htmllengte):
    with conn.cursor() as cur:
        cur.execute('INSERT INTO afnamelog (toetsafname_id, datumtijd, actie, vraagnr, vraag_id, resultaat, score, tekstlengte, htmllengte) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)',
                    (toetsafname_id, datumtijd, actie, vraagnr, vraagid, resultaat, score, tekstlengte, htmllengte))
        conn.commit()

# Toevoegen block introduction 
def insert_afnamelogregel_blokintro(conn, toetsafname_id, datumtijd, actie, bloknr):
    with conn.cursor() as cur:
        cur.execute('INSERT INTO afnamelog (toetsafname_id, datumtijd, actie, bloknr) VALUES (%s, %s, %s, %s)',
                    (toetsafname_id, datumtijd, actie, bloknr))
        conn.commit()

# Verwijdert een toets (en afhankelijke data via CASCADE) op basis van naam.
def delete_toets_by_name(conn, naam):
    with conn.cursor() as cur:
        cur.execute('DELETE FROM toets WHERE naam = %s', (naam,))
        conn.commit()

# verwijdert toets als deze bestaat (obv naam) en voegt weer toe
def insert_toets_with_check(conn, naam, opleiding_id, afname_datum, aantal_blokken, aantal_vragen):
    delete_toets_by_name(conn, naam)
    return insert_toets(conn, naam, opleiding_id, afname_datum, aantal_blokken, aantal_vragen)

# update score en maxscore van toetsafname op basis van resultaat_id
def update_toetsafname_score_by_resultaat_id(conn, resultaat_id, score_points, score_max):
    with conn.cursor() as cur:
        cur.execute('UPDATE toetsafname SET score_points = %s, score_max = %s WHERE resultaat_id = %s',
                    (score_points, score_max, resultaat_id))
        conn.commit()