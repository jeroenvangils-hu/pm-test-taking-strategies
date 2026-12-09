# Proces minin Test-Taking Strategies
Process Mining TestVision data voor toetsstrategieën. Deze code is gebruikt als onderdeel van mijn afstudeeropdracht over het inzetten van EPM om deze strategieën te identificeren in procesdata van het toetsplatform. Het project bestaat uit drie onderdelen die samen de pipeline vormen van dataverzameling tot process mining en analyse:

## 1. `data-collect`
Automatiseert het verzamelen en downloaden van ruwe TestVision-toetsdata vanuit de browser.

* **Gebruikte packages:** `selenium`, `webdriver-manager`, `python-dotenv`
* **Bestanden:**
  * `main.py` & `connectExisting.py` – Hoofdscript voor browserautomatisering en het verbinden met een bestaande Chrome-sessie om toets- en logbestanden te downloaden.
  * `.env` / `.env-template` – Configuratie voor inloggegevens, URL's en doelpaden.

## 2. `data-cleanup`
Schoont de gedownloade CSV-bestanden op, valideert de inhoud en importeert de gegevens in een PostgreSQL-database.

* **Gebruikte packages:** `psycopg2`, `python-dotenv`, `chardet`
* **Bestanden:**
  * `datacleaner.py` & `file-checker.py` – Controleert op ontbrekende of afwijkende bestanden en schoont de ruwe CSV-exports op.
  * `data-inserter.py` & `add-toetsafname-score-values.py` – Leest de toets- en afnamelogs in en vult de database (inclusief het achteraf bijwerken van scorewaarden).
  * `db.py` & `validator.py` – Databaseconnectie, SQL-hulpfuncties en validatie van de ingeladen data.
  * `helpers.py` – Algemene hulpfuncties voor o.a. encoding-detectie (`chardet`), datum-/getalconversies en CSV-verwerking.
  * `.env` / `.env-template` – Database- en padconfiguratie.

## 3. `pm`
Voert process mining, statistische analyses en visualisaties uit op basis van de opgeschoonde data in PostgreSQL.

* **Gebruikte packages:** `pm4py`, `pandas`, `numpy`, `sqlalchemy`, `matplotlib`, `plotly`, `seaborn`, `scipy`, `statsmodels`, `flask`, `python-dotenv`, `chardet`
* **Bestanden:**
  * `pm-web.py`, `templates/` (`pm_web.html`, `strategy_panel.html`) & `static/style.css` – Flask-webapplicatie voor verkennen van procesmodellen en visualisaties op niveau van student, toets of overkoepelend
  * `pm-experiments.py` – Draait process mining-experimenten en genereert procesmodellen en grafieken naar bestanden.
  * `pm-bootstrap.py` – Voert statistische analyses uit (o.a. chi-kwadraat, bootstrapping en multiple-testing correcties) op strategiegegevens en slaat de resultaten en plots op in `results/`.
  * `charts/` (`PMChartGenerator.py`, `DottedChartGenerator.py`, `LineChartGenerator.py`, `PerformanceSpectrumGenerator.py`, `ProcessCubeGenerator.py`) – Modulaire generatoren voor o.a. Petri-nets, Heuristics Nets, Dotted Charts, Line Charts, Performance Spectra en Process Cubes/Heatmaps.
  * `helpers.py` – Gedeelde hulpfuncties voor dataverwerking en bestandsbeheer.
  * `data/` - Inputbestanden gedownloade full-data per toetsstrategie
  * `results/` – gegenereerde analyseresultaten/grafieken (CSV, SVG).
  * `.env` / `.env-template` – Database- en applicatieconfiguratie.