-- Optioneel: alles opruimen voor een schone start
DROP TABLE IF EXISTS afnamelogregel CASCADE;
DROP TABLE IF EXISTS toetsafname CASCADE;
DROP TABLE IF EXISTS toets CASCADE;
DROP TABLE IF EXISTS opleiding CASCADE;
DROP TABLE IF EXISTS instituut CASCADE;

-- Instituut
CREATE TABLE instituut (
    naam              VARCHAR(5) NOT NULL PRIMARY KEY 
);

CREATE TABLE opleiding (
    id                SERIAL PRIMARY KEY,
    instituut         VARCHAR(5) NOT NULL,
    naam              VARCHAR(255) NOT NULL,

    CONSTRAINT fk_opleiding_instituut
        FOREIGN KEY (instituut)
        REFERENCES instituut (naam)
        ON DELETE CASCADE
);

-- Toetsen
CREATE TABLE toets (
    id                SERIAL PRIMARY KEY,
    opleiding_id      INTEGER NOT NULL,
    naam              VARCHAR(255) NOT NULL,
    afname_datum      TIMESTAMP NOT NULL,
    aantal_blokken    INTEGER NOT NULL,
    aantal_vragen     INTEGER NOT NULL,
	size			  CHAR(1) NULL,
    toetstijd 		  integer NULL,
    score_range       NUMERIC(4,2),
    cronbach_alpha    NUMERIC(4,2),
    valid_for_score_groups boolean NOT NULL DEFAULT TRUE,
	
    CONSTRAINT fk_toets_opleiding
        FOREIGN KEY (opleiding_id)
        REFERENCES opleiding (id)
        ON DELETE CASCADE
);

-- Toetsafnames (koppelt kandidaat ↔ toets)
CREATE TABLE toetsafname (
    id                SERIAL PRIMARY KEY,
    kandidaat_id      INTEGER NOT NULL,
    toets_id          INTEGER NOT NULL,
    resultaat_id      INTEGER NOT NULL,
    is_geslaagd       BOOLEAN NOT NULL,
    score             NUMERIC(4,2),
    score_group       CHAR(1),
	score_group_rel	  CHAR(1),
    score_points      NUMERIC(6,2),
    score_max         NUMERIC(6,2),

    CONSTRAINT fk_toetsafname_toets
        FOREIGN KEY (toets_id)
        REFERENCES toets (id)
        ON DELETE CASCADE
);

-- Logregels per afname
CREATE TABLE afnamelog (
    id                SERIAL PRIMARY KEY,
    toetsafname_id    INTEGER NOT NULL,
    datumtijd         TIMESTAMP NOT NULL,
    actie             VARCHAR(255) NOT NULL,
    vraagnr           INTEGER,
    bloknr            VARCHAR(10),
    vraag_id          INTEGER,
    resultaat         VARCHAR(255),
    score             INTEGER,
    tekstlengte       INTEGER,
    htmllengte        INTEGER,
    is_valid          BOOLEAN,
    is_open           BOOLEAN,    
	toets_fase		  SMALLINT Null Check (toets_fase Between 1 And 5),
	
    CONSTRAINT fk_log_afname
        FOREIGN KEY (toetsafname_id)
        REFERENCES toetsafname (id)
        ON DELETE CASCADE
);

-- opslaan per vraag_id wat gemiddelde responstijd en rapid guessing nt10 threshold iz
CREATE TABLE vraag_responsetijd(
    vraag_id                  INTEGER PRIMARY KEY,
    avg_responstijd_seconden  NUMERIC(10,2) NOT NULL,
    rg_item_threshold_nt10    NUMERIC(10,2) NOT NULL
);

-- Handige indexen
CREATE INDEX idx_toets_opleiding_id        ON toets (opleiding_id);
CREATE INDEX idx_toetsafname_toets_id      ON toetsafname (toets_id);
CREATE INDEX idx_log_toetsafname_id        ON afnamelog (toetsafname_id);

-- Optioneel: comments
COMMENT ON TABLE instituut IS 'Instituten die opleidingen aanbieden';
COMMENT ON TABLE opleiding IS 'Opleidingen binnen een instituut';
COMMENT ON TABLE toets IS 'Toetsen (tentamens) binnen een opleiding';
COMMENT ON TABLE toetsafname IS 'Concrete afname van een toets door een kandidaat';
COMMENT ON TABLE afnamelog IS 'Gedetailleerde logregels per afname (vragen, acties, scores)';


-- Rechten voor pm_user
GRANT INSERT, UPDATE, DELETE, SELECT ON TABLE instituut TO pm_user;
GRANT INSERT, UPDATE, DELETE, SELECT ON TABLE opleiding TO pm_user;
GRANT INSERT, UPDATE, DELETE, SELECT ON TABLE toets TO pm_user;
GRANT INSERT, UPDATE, DELETE, SELECT ON TABLE toetsafname TO pm_user;
GRANT INSERT, UPDATE, DELETE, SELECT ON TABLE afnamelog TO pm_user;
GRANT INSERT, UPDATE, DELETE, SELECT ON TABLE vraag_responsetijd TO pm_user;

-- Sequence rechten voor pm_user
GRANT USAGE, SELECT ON SEQUENCE opleiding_id_seq TO pm_user;
GRANT USAGE, SELECT ON SEQUENCE toets_id_seq TO pm_user;
GRANT USAGE, SELECT ON SEQUENCE toetsafname_id_seq TO pm_user;
GRANT USAGE, SELECT ON SEQUENCE afnamelog_id_seq TO pm_user;


Drop View if exists strategy_rapid_guessing;
Drop View if exists strategy_review_answer;
Drop View if exists strategy_sequencing_answer;
Drop View if exists strategy_sequencing_view;
Drop View if exists strategy_timemanagement;
DROP FUNCTION IF EXISTS strategy_timemanagement(integer, integer);
Drop View if exists afnamelog_enriched;
Create View afnamelog_enriched As
SELECT
    l.id as afnameregel_id,	
    l.toetsafname_id, 
	ta.toets_id,
	t.naam as toetsnaam,
	t.size as toetssize, 
    t.valid_for_score_groups,
    ta.kandidaat_id,
    ta.resultaat_id,
    l.datumtijd::timestamp AS Tijdstip,
    l.actie,
    l.vraagnr,
    l.vraag_id,
    l.resultaat,
    l.score,
    l.tekstlengte,
	l.htmllengte,
	l.is_open,
	l.toets_fase, 
    ta.score as toets_score,
	ta.score_group,
	ta.score_group_rel,
	
	-- actie van de volgende regel van deze kandidaat/toets in het log
    LEAD(l.actie) OVER ( 
        PARTITION BY ta.kandidaat_id, ta.toets_id
        ORDER BY l.id
    ) AS n_actie,

    -- aantal seconden sinds vorige actie van kandidaat in log
    EXTRACT(EPOCH FROM (
        l.datumtijd::timestamp
        - LAG(l.datumtijd::timestamp) OVER (
            PARTITION BY ta.kandidaat_id, ta.toets_id
            ORDER BY l.id
        )
    ))::int AS seconds_since_last_event,

    -- eventnummer
    ROW_NUMBER() OVER (
        PARTITION BY ta.kandidaat_id
        ORDER BY l.id
    ) AS event_nr

From afnamelog l
Inner Join toetsafname ta On l.toetsafname_id = ta.id
Inner Join toets t On ta.toets_id = t.id
Where l.is_valid = True -- alleen valide events gebruiken
And ta.score Is Not Null -- alleen ta met score gebruiken (fraudegevallen)
;
GRANT SELECT ON afnamelog_enriched TO pm_user;


------------------------------------------------------------------------------------------------------------
-- STRATEGY VIEWS
------------------------------------------------------------------------------------------------------------


------------------------------------------------------------------------------------------------------------
-- View / Answer / Review strategy
------------------------------------------------------------------------------------------------------------
DROP VIEW IF EXISTS strategy_review_answer;
CREATE VIEW strategy_review_answer AS
With l as (
    SELECT
        l.*,
		-- hou bij hoe vaak een vraag is geopend per vraag / kandidaat (resultaat) combinatie, gebruikt om review vast te stellen (view > 1)
        count(*) FILTER (
            WHERE actie = 'Opent vraag'
        ) OVER (
            PARTITION BY resultaat_id, vraag_id -- resultaat_id betreft de combinatie kandidaat / toets
            ORDER BY event_nr
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS open_this_question_amount,

		-- hou bij hoe vaak er antwoord is gegeven voor deze vraag / kandidaat combinatie, kan worden gebruikt voor vaststellen 1e antwoord (nu in resultset)
		count(*) FILTER (
            WHERE  (actie IN ('Opgeslagen door navigeren', 'Klikt [Volgende]', 'Klikt [Vorige]', 'Klikt [Overzicht]', 'Levert antwoord in', 'Autom. opgeslagen') 
					AND is_open = False
					AND n_actie NOT IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]','Klikt [Overzicht]'))
					OR 
				   (actie IN ('Opgeslagen door navigeren', 'Klikt [Volgende]', 'Klikt [Vorige]', 'Klikt [Overzicht]', 'Levert antwoord in') AND is_open = True)
        ) OVER (
            PARTITION BY resultaat_id, vraag_id
            ORDER BY event_nr
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS answer_this_question_amount,
		
		-- het eventnr van de geopende vraag, NULL = er is geen vraag geopend, gebruikt om te controleren of 'answer' bij een vraag hoort
        max(event_nr) FILTER (
            WHERE actie = 'Opent vraag'
        ) OVER (
            PARTITION BY resultaat_id, vraag_id
            ORDER BY event_nr
            ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
        ) AS p_open_event

    FROM afnamelog_enriched as l
),
toestanden AS (
	SELECT l.*,
	CASE
		-- actie openen als er al een antwoord is gegeven op de vraag = review
		WHEN actie = 'Opent vraag'
		AND answer_this_question_amount >= 1 -- beantwoord
		-- antwoord gegeven MC
		AND (( is_open = False
		  AND resultaat IS NOT NULL
		  AND resultaat <> ''
		  AND resultaat <> 'Onbeantwoord')
		OR ( is_open = True -- of open 
		  AND (nullif(tekstlengte,0) > 0 OR nullif(htmllengte,0) > 0) 
		))		  
			THEN 'REVIEW'
			
		-- actie openen voor de 1e keer zonder antwoord
		WHEN actie = 'Opent vraag'
		 --AND open_number = 1
		 AND (coalesce(resultaat, 'Onbeantwoord') = 'Onbeantwoord' OR resultaat = '' )
			THEN 'VIEW'

		-- beantwoorde vraag heeft een 'opslaan' actie gecombineerd met een niet leeg of onbeantwoord resultaat
		WHEN ((
			actie IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]', 'Klikt [Overzicht]', 'Autom. opgeslagen')
			AND is_open = FALSE
			AND n_actie NOT IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]', 'Klikt [Overzicht]') -- elimineren van dubbele events
		)
		OR (
			actie IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]','Klikt [Overzicht]', 'Levert antwoord in')
			AND is_open = TRUE
		))
		AND -- antwoord gegeven 
			 resultaat IS NOT NULL
		AND resultaat <> ''
		AND resultaat <> 'Onbeantwoord'
		-- er is een vraag geopend
		AND p_open_event IS NOT NULL
			THEN 'ANSWER'

		ELSE NULL
	END AS vraag_toestand	
	FROM l
)

SELECT
    t.toets_id,
	t.toetsnaam, 
	t.toetssize,
    t.valid_for_score_groups,
	t.kandidaat_id, 
	t.resultaat_id, -- caseid
	t.tijdstip, -- ts
	t.actie, 
	t.vraagnr, 
	t.vraag_id, 
	t.is_open, 
	t.resultaat, 
	t.tekstlengte, 
	t.htmllengte, 
	t.open_this_question_amount,
	t.answer_this_question_amount,
	t.event_nr,
	t.vraag_toestand,
	t.vraag_toestand || ' ' || t.vraagnr::text as vraag_toestand_with_vraagnr,
	t.toets_fase,
    t.toets_score,
	t.score_group,
	t.score_group_rel 
FROM toestanden t
WHERE vraag_toestand is not null
ORDER BY kandidaat_id, t.resultaat_id, event_nr 
;
GRANT SELECT ON strategy_review_answer TO pm_user;


------------------------------------------------------------------------------------------------------------
-- sequencing strategie view, based on answers only
------------------------------------------------------------------------------------------------------------
DROP VIEW IF EXISTS strategy_sequencing_answer;
CREATE VIEW strategy_sequencing_answer AS
With l as (
    SELECT
        l.*,
		-- hou bij hoe vaak een vraag is geopend per vraag / kandidaat (resultaat) combinatie, gebruikt om review vast te stellen (view > 1)
        count(*) FILTER (
            WHERE actie = 'Opent vraag'
        ) OVER (
            PARTITION BY resultaat_id, vraag_id -- resultaat_id betreft de combinatie kandidaat / toets
            ORDER BY event_nr
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS open_this_question_amount,

		-- hou bij hoe vaak er antwoord is gegeven voor deze vraag / kandidaat combinatie, kan worden gebruikt voor vaststellen 1e antwoord (nu in resultset)
		count(*) FILTER (
            WHERE  (actie IN ('Opgeslagen door navigeren', 'Klikt [Volgende]', 'Klikt [Vorige]', 'Klikt [Overzicht]', 'Levert antwoord in', 'Autom. opgeslagen') 
					AND is_open = False
					AND n_actie NOT IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]', 'Klikt [Overzicht]'))
					OR 
				   (actie IN ('Opgeslagen door navigeren', 'Klikt [Volgende]', 'Klikt [Vorige]', 'Klikt [Overzicht]', 'Levert antwoord in') AND is_open = True)
        ) OVER (
            PARTITION BY resultaat_id, vraag_id
            ORDER BY event_nr
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS answer_this_question_amount,
		
		-- het eventnr van de geopende vraag, NULL = er is geen vraag geopend, gebruikt om te controleren of 'answer' bij een vraag hoort
        max(event_nr) FILTER (
            WHERE actie = 'Opent vraag'
        ) OVER (
            PARTITION BY resultaat_id, vraag_id
            ORDER BY event_nr
            ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
        ) AS p_open_event

    FROM afnamelog_enriched as l
),
toestanden AS (
	SELECT l.*,
	CASE
		-- actie openen voor de 1e keer zonder antwoord
		WHEN actie = 'Opent vraag'
			THEN 'VIEW'

		-- beantwoorde vraag heeft een 'opslaan' actie gecombineerd met een niet leeg of onbeantwoord resultaat
		WHEN ((
			actie IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]','Klikt [Overzicht]', 'Autom. opgeslagen')
			AND is_open = FALSE
			AND n_actie NOT IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]', 'Klikt [Overzicht]') -- elimineren van dubbele events
		)
		OR (
			actie IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]', 'Klikt [Overzicht]', 'Levert antwoord in')
			AND is_open = TRUE
		))
		AND -- antwoord gegeven 
		  resultaat IS NOT NULL
		AND resultaat <> ''
		AND resultaat <> 'Onbeantwoord'
		-- er is een vraag geopend
		AND p_open_event IS NOT NULL
			THEN 'ANSWER'

		ELSE NULL
	END AS vraag_toestand
	FROM l
),
-- selecteer delta vraagnr voor antwoorden
a AS (
	SELECT kandidaat_id,
		   resultaat_id,
		   event_nr,
		   vraagnr - LAG(vraagnr) OVER (
				PARTITION BY resultaat_id
				ORDER BY event_nr
		   ) as delta_vraagnr
	FROM toestanden
	WHERE vraag_toestand = 'ANSWER'
)

SELECT
	t.toets_id,
	t.toetsnaam, 
	t.toetssize,
    t.valid_for_score_groups,
	t.kandidaat_id, 
	t.resultaat_id, -- caseid
	t.tijdstip, -- ts
	t.actie, 
	t.vraagnr, 
	t.vraag_id, 
	t.is_open, 
	t.resultaat, 
	t.tekstlengte,
	t.open_this_question_amount,
	t.answer_this_question_amount,
	t.event_nr,
	t.vraag_toestand,
	a.delta_vraagnr,
	case 
		when a.delta_vraagnr is null then 
			case when vraag_toestand = 'ANSWER' then 'FIRST' else null end -- geen delta, wel een antwoord: dat is eerste antwoord in de toets
		when a.delta_vraagnr = 0 then 'SAME' -- meerdere keren hetzelfde antwood (revisie)
		when a.delta_vraagnr = 1 then 'NEXT' 
		when a.delta_vraagnr = -1 then 'PREVIOUS'
		when a.delta_vraagnr < -1 then 'SKIP_BACK' -- overslaan, terug in de toets navigeren
		else 'SKIP_FORWARD' -- >1 overslaan, vooruit in de toets navigeren
	end as skip_toestand,
	t.toets_fase,
    t.toets_score,
	t.score_group,
	t.score_group_rel 
FROM toestanden t
LEFT JOIN a on a.kandidaat_id = t.kandidaat_id and a.resultaat_id = t.resultaat_id and a.event_nr = t.event_nr
WHERE vraag_toestand = 'ANSWER' -- alleen antwoorden meenemen voor deze strategie, betekent dat 'skip_toestand' overal een waarde heeft. 
ORDER BY kandidaat_id, t.resultaat_id, event_nr;
GRANT SELECT ON strategy_sequencing_answer TO pm_user;


------------------------------------------------------------------------------------------------------------
-- sequencing strategie view, based on views only
------------------------------------------------------------------------------------------------------------
DROP VIEW IF EXISTS strategy_sequencing_view;
CREATE VIEW strategy_sequencing_view AS
With l as (
    SELECT
        l.*,
		-- hou bij hoe vaak een vraag is geopend per vraag / kandidaat (resultaat) combinatie, gebruikt om review vast te stellen (view > 1)
        count(*) FILTER (
            WHERE actie = 'Opent vraag'
        ) OVER (
            PARTITION BY resultaat_id, vraag_id -- resultaat_id betreft de combinatie kandidaat / toets
            ORDER BY event_nr
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS open_this_question_amount,

		-- hou bij hoe vaak er antwoord is gegeven voor deze vraag / kandidaat combinatie, kan worden gebruikt voor vaststellen 1e antwoord (nu in resultset)
		count(*) FILTER (
            WHERE  (actie IN ('Opgeslagen door navigeren', 'Klikt [Volgende]', 'Klikt [Vorige]', 'Klikt [Overzicht]', 'Levert antwoord in', 'Autom. opgeslagen') AND is_open = False)
					OR 
				   (actie IN ('Opgeslagen door navigeren', 'Klikt [Volgende]', 'Klikt [Vorige]', 'Klikt [Overzicht]', 'Levert antwoord in') AND is_open = True)
        ) OVER (
            PARTITION BY resultaat_id, vraag_id
            ORDER BY event_nr
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS answer_this_question_amount,
		
		-- het eventnr van de geopende vraag, NULL = er is geen vraag geopend, gebruikt om te controleren of 'answer' bij een vraag hoort
        max(event_nr) FILTER (
            WHERE actie = 'Opent vraag'
        ) OVER (
            PARTITION BY resultaat_id, vraag_id
            ORDER BY event_nr
            ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
        ) AS p_open_event

    FROM afnamelog_enriched as l
),
toestanden AS (
	SELECT l.*,
	CASE
		-- actie openen voor de 1e keer zonder antwoord
		WHEN actie = 'Opent vraag'
			THEN 'VIEW'

		-- beantwoorde vraag heeft een 'opslaan' actie gecombineerd met een niet leeg of onbeantwoord resultaat
		WHEN ((
			actie IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]','Autom. opgeslagen')
			AND is_open = FALSE
			AND n_actie NOT IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]') -- elimineren van dubbele events
		 )
		 OR (
			actie IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]','Levert antwoord in')
			AND is_open = TRUE
		 ))
		 AND -- antwoord gegeven 
			 resultaat IS NOT NULL
		 AND resultaat <> ''
		 AND resultaat <> 'Onbeantwoord'
		 -- er is een vraag geopend
		 AND p_open_event IS NOT NULL
			THEN 'ANSWER'

		ELSE NULL
	END AS vraag_toestand
	FROM l
),
-- selecteer delta vraagnr voor antwoorden
a AS (
	SELECT kandidaat_id,
		   resultaat_id,
		   event_nr,
		   vraagnr - LAG(vraagnr) OVER (
				PARTITION BY resultaat_id
				ORDER BY event_nr
		   ) as delta_vraagnr
	FROM toestanden
	WHERE vraag_toestand = 'VIEW'
)

SELECT
    t.toets_id,
	t.toetsnaam, 
	t.toetssize,
    t.valid_for_score_groups,	
	t.kandidaat_id, 
	t.resultaat_id, -- caseid
	t.tijdstip, -- ts
	t.actie, 
	t.vraagnr, 
	t.vraag_id, 
	t.is_open, 
	t.resultaat, 
	t.tekstlengte, 
	t.open_this_question_amount,
	t.answer_this_question_amount,
	t.event_nr,
	t.vraag_toestand,
	a.delta_vraagnr,
	case 
		when a.delta_vraagnr is null then 
			case when vraag_toestand = 'VIEW' then 'FIRST' else null end -- geen delta, wel een view: dat is de eerste view in de toets
		when a.delta_vraagnr = 0 then 'SAME' -- meerdere keren dezelfde view (review)
		when a.delta_vraagnr = 1 then 'NEXT' 
		when a.delta_vraagnr = -1 then 'PREVIOUS'
		when a.delta_vraagnr < -1 then 'SKIP_BACK' -- overslaan, terug in de toets navigeren
		else 'SKIP_FORWARD' -- >1 overslaan, vooruit in de toets navigeren
	end as skip_toestand,
	t.toets_fase,
    t.toets_score,
	t.score_group,
	t.score_group_rel 	
FROM toestanden t
LEFT JOIN a on a.kandidaat_id = t.kandidaat_id and a.resultaat_id = t.resultaat_id and a.event_nr = t.event_nr
WHERE vraag_toestand = 'VIEW' -- alleen views meenemen, betekent dat 'skip_toestand' overal een waarde heeft. 
ORDER BY kandidaat_id, t.resultaat_id, event_nr;
GRANT SELECT ON strategy_sequencing_view TO pm_user;

------------------------------------------------------------------------------------------------------------
-- Rapid guessing (RG) strategy
------------------------------------------------------------------------------------------------------------
-- get avg data, RG embedded in timemanagement query
/*
Insert into vraag_responsetijd (vraag_id, avg_responstijd_seconden, rg_item_threshold_nt10)
Select * from (
WITH l AS (
    SELECT
        l.*,

        max(event_nr) FILTER (
            WHERE actie = 'Opent vraag'
        ) OVER (
            PARTITION BY resultaat_id, vraag_id
            ORDER BY event_nr
            ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
        ) AS p_open_event

    FROM afnamelog_enriched l
),

toestanden AS (
    SELECT
        l.*,
        CASE
            WHEN actie = 'Opent vraag'
                THEN 'VIEW'

            WHEN ((
				actie IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]', 'Klikt [Overzicht]''Autom. opgeslagen')
				AND is_open = FALSE
				AND n_actie NOT IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]', 'Klikt [Overzicht]') -- elimineren van dubbele events
             )
             OR (
				actie IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]','Levert antwoord in', 'Klikt [Overzicht]')
				AND is_open = TRUE
			))
            AND resultaat IS NOT NULL
            AND resultaat <> ''
            AND resultaat <> 'Onbeantwoord'
            AND p_open_event IS NOT NULL
                THEN 'ANSWER'

            ELSE NULL
        END AS vraag_toestand
    FROM l
),

events_met_view AS ( -- view events
    SELECT
        t.*,

        -- Tijdstip van de meest recente VIEW = max, tijdstip van de eerste keer gekeken = min
        min(tijdstip) FILTER (
            WHERE vraag_toestand = 'VIEW'
        ) OVER (
            PARTITION BY resultaat_id, vraag_id
            ORDER BY event_nr
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS view_tijdstip

    FROM toestanden t
    WHERE vraag_toestand IS NOT NULL
),

responstijden AS ( -- tijden voor answer events
    SELECT
        e.resultaat_id,
        e.toetsafname_id,
		e.toets_id,
		e.toetsnaam,
		e.toetssize,
		e.score_group,
		e.score_group_rel,
        e.kandidaat_id,
        e.vraag_id,
        e.vraagnr,
        e.event_nr,
		e.is_open,
		e.toets_fase, 
        e.tijdstip AS answer_tijdstip,
        e.view_tijdstip,

        extract(
            epoch FROM (e.tijdstip - e.view_tijdstip)
        ) AS responstijd_seconden

    FROM events_met_view e
    WHERE e.vraag_toestand = 'ANSWER'
      AND e.view_tijdstip IS NOT NULL
) 
select vraag_id, 
	   avg(responstijd_seconden) as avg_responsetijd,
	   LEAST(avg(responstijd_seconden) * 0.10, 10) AS rg_item_threshold_nt10	   
from responstijden
group by vraag_id
);*/

-- VIEW for rapid guessing strategy, based on answer events and average response times per question
/*DROP VIEW IF EXISTS strategy_rapid_guessing;
CREATE VIEW strategy_rapid_guessing AS
WITH l AS (
    SELECT
        l.*,

        max(event_nr) FILTER (
            WHERE actie = 'Opent vraag'
        ) OVER (
            PARTITION BY resultaat_id, vraag_id
            ORDER BY event_nr
            ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
        ) AS p_open_event

    FROM afnamelog_enriched l
),

toestanden AS (
    SELECT
        l.*,
        CASE
            WHEN actie = 'Opent vraag'
                THEN 'VIEW'

            WHEN ((
				actie IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]', 'Klikt [Overzicht]''Autom. opgeslagen')
				AND is_open = FALSE
				AND n_actie NOT IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]', 'Klikt [Overzicht]') -- elimineren van dubbele events
             )
             OR (
				actie IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]','Levert antwoord in', 'Klikt [Overzicht]')
				AND is_open = TRUE
			))
            AND resultaat IS NOT NULL
            AND resultaat <> ''
            AND resultaat <> 'Onbeantwoord'
            AND p_open_event IS NOT NULL
                THEN 'ANSWER'

            ELSE NULL
        END AS vraag_toestand
    FROM l
),

events_met_view AS ( -- view events
    SELECT
        t.*,

        -- Tijdstip van de meest recente VIEW = max, tijdstip van de eerste keer gekeken = min
        min(tijdstip) FILTER (
            WHERE vraag_toestand = 'VIEW'
        ) OVER (
            PARTITION BY resultaat_id, vraag_id
            ORDER BY event_nr
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS view_tijdstip

    FROM toestanden t
    WHERE vraag_toestand IS NOT NULL
),

responstijden AS ( -- tijden voor answer events
    SELECT
        e.afnameregel_id,
        e.resultaat_id,
        e.toetsafname_id,
		e.toets_id,
		e.toetsnaam,
		e.toetssize,
		e.score_group,
		e.score_group_rel,
        e.kandidaat_id,
        e.vraag_id,
        e.vraagnr,
        e.event_nr,
		e.is_open,
		e.toets_fase, 
        e.tijdstip AS answer_tijdstip,
        e.view_tijdstip,
        e.vraag_toestand,

        extract(
            epoch FROM (e.tijdstip - e.view_tijdstip)
        ) AS responstijd_seconden

    FROM events_met_view e
    WHERE e.vraag_toestand = 'ANSWER'
      AND e.view_tijdstip IS NOT NULL
),

gemiddelde_per_vraag AS ( -- per vraag gemiddelde responstijd
    SELECT
        vraag_id,
        avg(responstijd_seconden) AS gemiddelde_responstijd_seconden,
		LEAST(avg(responstijd_seconden) * 0.10, 10) AS rg_item_threshold_nt10 -- NT10 met max 10s
    FROM responstijden
    GROUP BY vraag_id
)

SELECT
    r.afnameregel_id,
    r.toets_id,
    r.toetsnaam,
	r.toetssize,
    r.valid_for_score_groups,
    r.kandidaat_id,
    r.resultaat_id,
    r.vraag_id,
    r.vraagnr,
    r.view_tijdstip,
    r.answer_tijdstip,
    r.responstijd_seconden,
    g.gemiddelde_responstijd_seconden,
	g.rg_item_threshold_nt10,
    r.vraag_toestand,
    r.vraag_toestand || ' ' || r.vraagnr::text as vraag_toestand_with_vraagnr,
	r.event_nr,
	CASE 
		WHEN r.responstijd_seconden < g.rg_item_threshold_nt10
			THEN True
		ELSE False
	END as is_rapid_nt10, -- NT10, normative threshold 10% (of AVG responsetijd). Nu binnen toets, probleem hiermee is dat dit eigenlijk historisch gezien moet zijn
	CASE 
		WHEN r.responstijd_seconden < 3 
			THEN True
		ELSE False
	END as is_rapid_3s, -- vaste tijdsdrempel rapid guess, als onder 3s dan waarschijnlijk een gok
    r.responstijd_seconden
        - g.gemiddelde_responstijd_seconden
        AS verschil_met_gemiddelde_seconden,
	r.toets_fase,
	r.score_group,
	r.score_group_rel 		
	
FROM responstijden r

INNER JOIN gemiddelde_per_vraag g ON g.vraag_id = r.vraag_id
WHERE
	r.is_open = False;
GRANT SELECT ON strategy_rapid_guessing TO pm_user; */

------------------------------------------------------------------------------------------------------------
-- timemanagement strategy, based on view and answer with time spent percentage
--
-- Als plain VIEW berekenen toestanden/vraagbezoeken/vraagbenutting over ALLE toetsen (~500k+ rijen) voordat
-- er gefilterd wordt, omdat Postgres een WHERE niet door de window-functies heen kan duwen. Daarom als
-- functie met p_toets_id (optioneel) en p_kandidaat_id (optioneel): het filter wordt zo vroeg mogelijk
-- toegepast, waardoor vraagbezoeken/vraagbenutting alleen nog
-- over de rijen van de gekozen toets (en evt. kandidaat) hoeven te rekenen.
------------------------------------------------------------------------------------------------------------
--DROP VIEW IF EXISTS strategy_timemanagement;
DROP FUNCTION IF EXISTS strategy_timemanagement(integer, integer);
CREATE FUNCTION strategy_timemanagement(p_toets_id integer, p_kandidaat_id integer DEFAULT NULL)
RETURNS TABLE (
    toets_id integer,
    toetsnaam varchar,
    toetssize char(1),
    valid_for_score_groups boolean, 
	toetstijd integer,
    kandidaat_id integer,
    resultaat_id integer,
    tijdstip timestamp,
    actie varchar,
    vraagnr integer,
    vraag_id integer,
    is_open boolean,
    resultaat varchar,
    tekstlengte integer,
    event_nr bigint,
    vraag_toestand text,
    vraag_toestand_with_vraagnr text,
    vraag_toestand_with_rapid text,
    percentage_benutte_tijd numeric,
    percentage_benutte_tijd_categorie char(1),
    tijd_op_vraag_seconden double precision,
    is_rapid_3s boolean,
    is_rapid_nt10 boolean,
    percentage_tijd_op_vraag_vs_avg numeric,
    aantal_bezoeken_met_antwoord bigint,
    toets_fase smallint,
    toets_score numeric(4,2),
    score_group char(1),
    score_group_rel char(1)
)
LANGUAGE sql STABLE AS $$
WITH l AS (
    SELECT
        l.*,
		-- aantal bezoeken aan een vraag
		count(*) FILTER (
            WHERE actie = 'Opent vraag'
        ) OVER (
            PARTITION BY resultaat_id, vraag_id
            ORDER BY event_nr
        ) AS vraagbezoek_nr,
		-- laatste eventnummer van geopende vraag
        max(event_nr) FILTER (
            WHERE actie = 'Opent vraag'
        ) OVER (
            PARTITION BY resultaat_id, vraag_id
            ORDER BY event_nr
            ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
        ) AS p_open_event

    FROM afnamelog_enriched l
    WHERE (p_toets_id IS NULL OR l.toets_id = p_toets_id)-- vroeg filteren: beperkt toestanden/vraagbezoeken/vraagbenutting tot deze toets
      AND (p_kandidaat_id IS NULL OR l.kandidaat_id = p_kandidaat_id)
),

toestanden AS ( -- VIEW & ANSWER
    SELECT
        l.*,
        CASE
            WHEN actie = 'Opent vraag'
                THEN 'VIEW'

            WHEN ((
				actie IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]','Klikt [Overzicht]', 'Autom. opgeslagen')
				AND is_open = FALSE
				AND n_actie NOT IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]', 'Klikt [Overzicht]') -- elimineren van dubbele events
             )
             OR (
				actie IN ('Opgeslagen door navigeren','Klikt [Volgende]','Klikt [Vorige]','Klikt [Overzicht]', 'Levert antwoord in')
				AND is_open = TRUE
			))
            AND resultaat IS NOT NULL
            AND resultaat <> ''
            AND resultaat <> 'Onbeantwoord'
            AND p_open_event IS NOT NULL
                THEN 'ANSWER'

            ELSE NULL
        END AS vraag_toestand
    FROM l
),

toetstijden AS (
	SELECT ta.id as toetsafname_id,
		   t.id as toets_id,
		   t.naam as toets,	   
		   t.toetstijd,
		   l_start.datumtijd as starttijd,
		   l_end.datumtijd as eindtijd,
	       l_start.datumtijd + (t.toetstijd || ' minutes')::interval as max_eindtijd,
		   l_end.datumtijd >= 
	        	(l_start.datumtijd + t.toetstijd * interval '1 minute' - interval '5 minutes') As eindtijd_binnen_5_minuten,
			-- verschil tussen daadwerkelijke begin- en eindtijd, gedeeld door de toetstijd
		   round(
		   		100.0 * extract(epoch FROM (l_end.datumtijd - l_start.datumtijd))
			    / nullif(t.toetstijd * 60, 0), 2) AS percentage_benutte_tijd 
				
	FROM toetsafname ta
	INNER JOIN toets t on ta.toets_id = t.id
	INNER JOIN (select al.toetsafname_id, min(al.datumtijd) as datumtijd
				from afnamelog al
				INNER JOIN toetsafname ta2 ON ta2.id = al.toetsafname_id
				where al.actie = 'Start toets'
				  and (p_toets_id IS NULL OR ta2.toets_id = p_toets_id) -- vroeg filteren: voorkomt full-table scan van afnamelog
				  and (p_kandidaat_id IS NULL OR ta2.kandidaat_id = p_kandidaat_id)
				group by al.toetsafname_id
				) as l_start on l_start.toetsafname_id = ta.id
	INNER JOIN (select al.toetsafname_id, max(al.datumtijd) as datumtijd
				from afnamelog al
				INNER JOIN toetsafname ta2 ON ta2.id = al.toetsafname_id
				where al.actie = 'Beëindigt toets'
				  and (p_toets_id IS NULL OR ta2.toets_id = p_toets_id)
				  and (p_kandidaat_id IS NULL OR ta2.kandidaat_id = p_kandidaat_id)
				group by al.toetsafname_id
				) as l_end on l_end.toetsafname_id = ta.id
	WHERE ta.score is not null
	  AND (p_toets_id IS NULL OR ta.toets_id = p_toets_id)
	  AND (p_kandidaat_id IS NULL OR ta.kandidaat_id = p_kandidaat_id)
),
vraagbezoeken AS ( -- maakt koppeltjes vraag-antwoord
 -- TODO: toevoegen toetsfase zodat groepering op toetsfase mogelijk is
    SELECT
        x.*,
        CASE 
            WHEN answer_tijdstip IS NOT NULL THEN answer_tijdstip
            ELSE 
                LEAD(view_tijdstip) OVER (
                    PARTITION BY resultaat_id, toetsafname_id
                    ORDER BY view_tijdstip
                ) 
            END AS answer_inc_view_tijdstip
    FROM (
        SELECT resultaat_id,
            toetsafname_id,        
            vraag_id,
            vraagnr,
            vraagbezoek_nr,

            min(t.tijdstip) FILTER (
                WHERE vraag_toestand = 'VIEW'
            ) AS view_tijdstip,

            min(t.tijdstip) FILTER (
                WHERE vraag_toestand = 'ANSWER'
            ) AS answer_tijdstip
            
        FROM toestanden t

        GROUP BY resultaat_id, toetsafname_id, vraag_id, vraagnr, vraagbezoek_nr
        ) x
),
vraagbenutting AS ( -- berekent verschil in view-answer tijd, als een antwoord beschikbaar is: slaat VIEW - VIEW over
    SELECT
        v.resultaat_id,
        v.toetsafname_id,
        v.vraag_id,
        v.vraagnr,

        count(*) FILTER (
            WHERE answer_tijdstip IS NOT NULL
        ) AS aantal_bezoeken_met_antwoord,

        sum(
            extract(epoch FROM (answer_inc_view_tijdstip - view_tijdstip))
        ) FILTER (
            WHERE answer_inc_view_tijdstip IS NOT NULL
              AND view_tijdstip IS NOT NULL
        ) AS tijd_op_vraag_seconden

    FROM vraagbezoeken v
    GROUP BY v.resultaat_id, v.toetsafname_id, v.vraag_id, v.vraagnr
)

SELECT 
    t.toets_id,
	t.toetsnaam,
	t.toetssize,
    t.valid_for_score_groups,
	tt.toetstijd,
	t.kandidaat_id, 
	t.resultaat_id, -- caseid
	t.tijdstip, -- ts
	t.actie, 
	t.vraagnr, 
	t.vraag_id, 
	t.is_open, 
	t.resultaat, 
	t.tekstlengte, 
	t.event_nr,
	t.vraag_toestand, -- view & answer
    t.vraag_toestand || ' ' || t.vraagnr::text as vraag_toestand_with_vraagnr,
    CASE 
        WHEN vraag_toestand = 'ANSWER' AND vb.tijd_op_vraag_seconden < g.rg_item_threshold_nt10
            THEN 'ANSWER_RAPID'
        ELSE vraag_toestand
    END as vraag_toestand_with_rapid,
	tt.percentage_benutte_tijd,
    CASE 
        WHEN tt.percentage_benutte_tijd > 95 THEN 'A'
		WHEN tt.percentage_benutte_tijd > 80 THEN 'B'
		WHEN tt.percentage_benutte_tijd > 50 THEN 'C'
        ELSE 'D'
	END as percentage_benutte_tijd_categorie, -- TODO: use relative usage? 
	vb.tijd_op_vraag_seconden,
    CASE 
		WHEN vraag_toestand = 'ANSWER' AND vb.tijd_op_vraag_seconden < 3 
			THEN True
		ELSE False
	END as is_rapid_3s, -- vaste tijdsdrempel rapid guess, als onder 3s dan waarschijnlijk een gok
    CASE 
		WHEN vraag_toestand = 'ANSWER' AND vb.tijd_op_vraag_seconden < g.rg_item_threshold_nt10
			THEN True
		ELSE False
	END as is_rapid_nt10, -- NT10, normative threshold 10% (of AVG responsetijd). Nu binnen toets, probleem hiermee is dat dit eigenlijk historisch gezien moet zijn
    CASE WHEN Coalesce(g.avg_responstijd_seconden, 0) > 0 THEN vb.tijd_op_vraag_seconden / g.avg_responstijd_seconden
         ELSE NULL
    END as percentage_tijd_op_vraag_vs_avg,
    vb.aantal_bezoeken_met_antwoord,
	t.toets_fase,
    t.toets_score,
	t.score_group,
	t.score_group_rel 
FROM toestanden t
INNER JOIN toetstijden tt on tt.toetsafname_id = t.toetsafname_id 
INNER JOIN vraag_responsetijd g on g.vraag_id = t.vraag_id
LEFT JOIN vraagbenutting vb ON vb.resultaat_id = t.resultaat_id AND vb.vraag_id = t.vraag_id
WHERE vraag_toestand IS NOT NULL
ORDER BY kandidaat_id, t.resultaat_id, event_nr;
$$;
GRANT EXECUTE ON FUNCTION strategy_timemanagement(integer, integer) TO pm_user;

