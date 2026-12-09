-- controleer aantal kandidaten/deelnemers per toets 
select o.instituut, t.naam, count(kandidaat_id)
from toets t
left join toetsafname ta on t.id = ta.toets_id
left join opleiding o on t.opleiding_id = o.id
group by o.instituut, t.naam
order by o.instituut, t.naam

-- controleren wat de relatieve score percentages per toets zijn
WITH grenzen AS (
    SELECT
        toets_id,
        percentile_disc(0.20) WITHIN GROUP (ORDER BY score) AS p20,
        percentile_disc(0.40) WITHIN GROUP (ORDER BY score) AS p40,
        percentile_disc(0.60) WITHIN GROUP (ORDER BY score) AS p60,
        percentile_disc(0.80) WITHIN GROUP (ORDER BY score) AS p80
    FROM toetsafname
    WHERE score IS NOT NULL
    GROUP BY toets_id
)
SELECT toets_id, 
	   --t.size, 
	   t.naam, 
	   (select count(1) from toetsafname where toets_id = t.id) as aantal_afnames,
	   p20,
	   p40,
	   p60,
	   p80,
	   p80 - p20 as score_percentile_range,
	   p60 - p40 as mid_range,
	   (select count(1) from toetsafname where toets_id = t.id and score between p40 and p60) as n_mid_range,
	   (select count(1) from toetsafname where toets_id = t.id and score = p40) as n_score_p40,
	   (select count(1) from toetsafname where toets_id = t.id and score = p60) as n_score_p60,
	   (select count(1) from toetsafname where toets_id = t.id and score <= p40) as n_low,
	   (select count(1) from toetsafname where toets_id = t.id and score_group_rel IN ('A', 'B')) as n_scoregroup_low,
	   (select count(1) from toetsafname where toets_id = t.id and score > p60) as n_high,
	   (select count(1) from toetsafname where toets_id = t.id and score_group_rel IN ('D', 'E')) as n_scoregroup_high,
	   ROUND((select count(1)::decimal from toetsafname where toets_id = t.id and score <= p40) / (select count(1)::decimal from toetsafname where toets_id = t.id),2) as percentage_low,
	   ROUND((select count(1)::decimal from toetsafname where toets_id = t.id and score > p60) / (select count(1)::decimal from toetsafname where toets_id = t.id),2) as percentage_high,
	   (select count(distinct(score)) from toetsafname where toets_id = t.id) as distinct_score_count
/*	   ROUND((select count(distinct(score))::decimal from toetsafname where toets_id = t.id) / (select count(1)::decimal from toetsafname where toets_id = t.id),2) as score_resolution,
	   ROUND(((select count(1)::decimal  from toetsafname where toets_id = t.id and score = p40) + (select count(1)::decimal  from toetsafname where toets_id = t.id and score = p60)) /
	    (select count(1)::decimal  from toetsafname where toets_id = t.id), 2) as boundary_tie_rate*/
	   
FROM grenzen g
INNER JOIN toets t on t.id = g.toets_id
order by toets_id
--order by score_percentile_range

-- en updaten in de toetstabel (kolom score_range)
Update toets  
	set score_range = score_percentile_range
From (
	
	WITH grenzen AS (
	    SELECT
	        toets_id,
	        percentile_disc(0.20) WITHIN GROUP (ORDER BY score) AS p20,
	        percentile_disc(0.40) WITHIN GROUP (ORDER BY score) AS p40,
	        percentile_disc(0.60) WITHIN GROUP (ORDER BY score) AS p60,
	        percentile_disc(0.80) WITHIN GROUP (ORDER BY score) AS p80
	    FROM toetsafname
	    WHERE score IS NOT NULL
	    GROUP BY toets_id
	)
	SELECT toets_id, 
		   t.size, 
		   t.naam, 
		   (select count(1) from toetsafname where toets_id = t.id) as aantal_afnames,
		   p20,
		   p40,
		   p60,
		   p80,
		   p80 - p20 as score_percentile_range
	FROM grenzen g
	INNER JOIN toets t on t.id = g.toets_id
) x 
Where id = toets_id;



-- controleren in hoeverre toetstijd benut is
select ta.id as toetsafname_id,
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
			
From toetsafname ta
inner join toets t on ta.toets_id = t.id
inner join (select toetsafname_id, min(datumtijd) as datumtijd 
			from afnamelog 
			where actie = 'Start toets'
			group by toetsafname_id
			) as l_start on l_start.toetsafname_id = ta.id
inner join (select toetsafname_id, max(datumtijd) as datumtijd 
			from afnamelog 
			where actie = 'Beëindigt toets'
			group by toetsafname_id
			) as l_end on l_end.toetsafname_id = ta.id
Where ta.score is not null;

-- alle open vragen geopend, maar niet ingeleverd? (werkt niet omdat er wordt gekeken of er een levert in event 
-- achter staat maar er kunnen meerdere 'open' zijn)
SELECT *
FROM afnamelog_enriched l
WHERE l.actie = 'Opent vraag'
  AND l.is_open = true
  AND EXISTS (
      SELECT 1
      FROM afnamelog l3
      WHERE l3.toetsafname_id = l.toetsafname_id
        AND l3.datumtijd > l.datumtijd
		AND l3.vraagnr = l.vraagnr
        AND l3.actie = 'Antwoord na opslaan'
  )
  AND NOT EXISTS (
      SELECT 1
      FROM afnamelog l2
      WHERE l2.toetsafname_id = l.toetsafname_id
        AND l2.datumtijd > l.datumtijd
		AND l2.vraagnr = l.vraagnr
        AND l2.actie = 'Levert antwoord in'
  );
-- TODO: oplossing in python validator toevoegen 
-- Alle zonder 'Beëindigt toets'
-- Alle opent vraag, waarna een wijziging wordt doorgevoerd, en al dan niet daarna ingeleverd

-- controleer alle logregels voor open vragen met 'antwoord na opslaan', waarbij binnen 1 seconde opvolgende events (optioneel 'open blokintro' &) 'open vraag' zit
-- lijkt een automatisch construct bij opslaan open vragen (uitzondering, tijd verstreken)
/*select * 
from afnamelog l1
where l1.actie = 'Antwoord na opslaan'
and l1.is_open = True
And Exists (
		select 1 from afnamelog l2
		where l2.toetsafname_id = l1.toetsafname_id  -- zelfde toetsafname
		AND l1.datumtijd BETWEEN l2.datumtijd - INTERVAL '1 second'
                    AND l2.datumtijd
		and l2.actie = 'Opent vraag' -- actie openen vraag
		and l2.vraagnr = l1.vraagnr
)*/

WITH open_saves AS (
    SELECT *
    FROM afnamelog
    WHERE actie IN ('Antwoord na opslaan', 'Opent vraag')
      AND is_open = TRUE
)
SELECT
    l2.*,
    l2.id - l1.id as diff
FROM open_saves l2 -- opent vraag
JOIN open_saves l1 -- antwoord na opslaan
  ON l1.toetsafname_id = l2.toetsafname_id
 AND l1.vraagnr = l2.vraagnr
 AND l1.actie = 'Antwoord na opslaan'
 AND l1.datumtijd BETWEEN l2.datumtijd - INTERVAL '1 second' AND l2.datumtijd -- events vinden binnen 1 seconde plaats
 AND l2.id - l1.id <= 3 -- ids zitten max 1 events uit elkaar (ivm. blokintro en foutmarge volgorde events antwoord na opslaan & levert antwoord in)
WHERE l2.actie = 'Opent vraag'
ORDER BY l2.toetsafname_id, l2.datumtijd;

--select count(1) from afnamelog where is_open = false and actie = 'Opent vraag'
-- zelfde als bovenstaande, maar dan met opent blokintro
WITH open_saves AS (
    SELECT *
    FROM afnamelog
    WHERE actie IN ('Antwoord na opslaan', 'Opent blokintro')
     -- AND is_open = TRUE
)
SELECT
    l2.*,
    l2.id - l1.id as diff
FROM open_saves l2 -- opent vraag
JOIN open_saves l1 -- antwoord na opslaan
  ON l1.toetsafname_id = l2.toetsafname_id
-- AND l1.vraagnr = l2.vraagnr
 AND l1.actie = 'Antwoord na opslaan'
 AND l1.is_open = True
 AND l1.datumtijd BETWEEN l2.datumtijd - INTERVAL '1 second' AND l2.datumtijd -- events vinden binnen 1 seconde plaats
 AND l2.id - l1.id <= 3 -- ids zitten max 1 events uit elkaar (ivm. blokintro en foutmarge volgorde events antwoord na opslaan & levert antwoord in)
WHERE l2.actie = 'Opent blokintro'
AND EXISTS (
	SELECT 1
	FROM afnamelog l3
	WHERE l1.toetsafname_id = l3.toetsafname_id
	AND l1.vraagnr = l3.vraagnr
	AND l3.actie = 'Opent vraag'
	AND l3.is_valid = False -- omgezet naar invalid hierboven
	--AND l1.datumtijd BETWEEN l3.datumtijd - INTERVAL '1 second' AND l3.datumtijd
 )
ORDER BY l2.toetsafname_id, l2.datumtijd;

-- controle score_points - score_max 
select *, (score_points / score_max) * 100 as score_perc
from toetsafname

-- bereken per toets de gemiddelde score op basis van de punten en de standaard deviatie als percentage
-- stddev geeft de spreiding in de scores van de toets aan, hoe sterk verschillen de behaalde totaalscores van studenten
-- laag percentage geeft aan dat er weinig spreiding is, hoog is veel 
select t.*, (t.avg_score/t.score_max)* 100 as avg_percentage_score, (t.sd_score/t.score_max) * 100 as sd_percentage
from (
	select *, 
		(select min(score_max) from toetsafname where toets_id = t.id) as score_max,
		(select count(1) from toetsafname where toets_id = t.id) as nr_of_participants,
		(select sum(score_points) from toetsafname where toets_id = t.id) as total_score, 
		(select avg(score_points) from toetsafname where toets_id = t.id) as avg_score,
		(select stddev_pop(score_points) from toetsafname where toets_id = t.id) as sd_score

	from toets t
) t
order by t.opleiding_id, t.id

-- controleer de hoeveelheid rapid guesses per toets
With x as (
select toets_id, count(1) as cnt
from public.strategy_timemanagement(null, null)
where is_rapid_nt10 = True
group by toets_id
)
Select t.id, t.naam, t.aantal_vragen, t.toetstijd, coalesce(x.cnt,0) as count
From toets t
left Join x on t.id = x.toets_id
Order by count


-----------------------------------------------------------------------------------------
-- opschoonacties vanaf hier ... 
-----------------------------------------------------------------------------------------


-- inconsistent log, opent vraag voor start toets
--delete from afnamelog where toetsafname_id = 12498 -- BLAV
--delete from toetsafname where id = 12498

-- verwijder alle logs en toetsafnames waar geen 'Start toets' of 'Beëindigt toets' event voor is (toets niet gestart of niet correct afgesloten)
DELETE FROM toetsafname ta
WHERE NOT EXISTS (
    SELECT 1
    FROM afnamelog l
    WHERE l.toetsafname_id = ta.id
      AND l.actie = 'Start toets'
)
OR NOT EXISTS (
    SELECT 1
    FROM afnamelog l
    WHERE l.toetsafname_id = ta.id
      AND l.actie = 'Beëindigt toets'
);
-- 15 rijen verwijderd

/* 
verwijderd: 
10578	154	"2025 TICT-V1SE1 Modelling toets - ochtend"
10441	154	"2025 TICT-V1SE1 Modelling toets - ochtend"
10583	154	"2025 TICT-V1SE1 Modelling toets - ochtend"
10453	154	"2025 TICT-V1SE1 Modelling toets - ochtend"
10621	155	"2025 TICT-V1SE1 Modelling toets - middag"
10732	155	"2025 TICT-V1SE1 Modelling toets - middag"
10647	155	"2025 TICT-V1SE1 Modelling toets - middag"
10795	156	"2025 TICT-V1SE1 Programming toets - ochtend"
11048	157	"2025 TICT-V1SE1 Programming toets - middag"
11230	158	"2025 TICT-V1SE1 Programming toets - 2e kans"
11127	158	"2025 TICT-V1SE1 Programming toets - 2e kans"
11219	158	"2025 TICT-V1SE1 Programming toets - 2e kans"
11153	158	"2025 TICT-V1SE1 Programming toets - 2e kans"
11263	159	"2025 TICT-V1SE1 CSC toets - ochtend"
12431	177	"2025 - TLSC-BLAV1V-24 - aanvangsblok 1 - blok 1 - V - TOETS1 - 1 - Shift 1"
*/ 

-- toetsafnames zonder score (fraudegevallen)
delete from toetsafname 
where score is null;

/* 
verwijderd:
11187	158	"2025 TICT-V1SE1 Programming toets - 2e kans"
11195	158	"2025 TICT-V1SE1 Programming toets - 2e kans"
11212	158	"2025 TICT-V1SE1 Programming toets - 2e kans"
*/
-- datapreparatie hieronder:

-- update is_valid values
UPDATE afnamelog
SET is_valid = true
WHERE actie IN (
    'Antwoord na opslaan',
    'Autom. opgeslagen',
    'Beëindigt toets',
    'Klikt [Overzicht]',
    'Klikt [Volgende]',
    'Klikt [Vorige]',
    'Levert antwoord in',
    'Opent blokintro',
    'Opent vraag',
    'Opgeslagen door navigeren',
    'Opslaan reactie',
    'Selecteert bestand',
    'Start afname',
    'Start toets',
    'Tijd verstreken',
    'Toetstijd verstreken',
    'Verlaat toets, opgeslagen',
    'Verwijdert bestand',
    'Ziet meer tijd (0)',
    'Ziet meer tijd (10)',
    'Ziet meer tijd (20)',
    'Ziet meer tijd (60)',
    'Ziet minder tijd'
);

UPDATE afnamelog
SET is_valid = false
WHERE actie IN (
    'Klikt [Feedback]',
    'Klikt [Instructie]',
    'Klikt [Klaar]',
    'Klikt [Leerstof]',
    'Opent vraaginzage',
    'Start 1e inzage',
    'Start inzage',
    'Verlaat toets',
    'Ververst pagina',
    'Wachtwoord gecontroleerd',
    'Ziet resultaat'
);

-- wijzig alle 'Opent blokintro' regels naar is_valid = false als zij na beëindigen toets voorkomen
UPDATE afnamelog t
SET is_valid = False
WHERE t.actie = 'Opent blokintro'
  AND EXISTS (
      SELECT 1
      FROM afnamelog e
      WHERE e.toetsafname_id = t.toetsafname_id
        AND e.actie = 'Beëindigt toets'
        AND e.id < t.id
  );

-- selecteer alle resultaten per vraag/ 
SELECT
    vraag_id,
    string_agg(DISTINCT resultaat, ', ' ORDER BY resultaat) AS resultaten
FROM afnamelog l
WHERE resultaat IS NOT NULL
  AND resultaat <> ''
  AND is_valid = True
  --AND exists (select 1 from afnamelog l2 where l.vraagid = l2.vraagid and resultaat = 'Nietbeoordeeld')
GROUP BY vraag_id
ORDER BY vraag_id;

-- update is_open voor alle vraagid (open vragen vs mcq of invulvragen)
With x as (
	SELECT
	    vraag_id,
	    string_agg(DISTINCT resultaat, ', ' ORDER BY resultaat) AS resultaten,
		bool_or(resultaat = 'Nietbeoordeeld') AS is_open
	FROM afnamelog l
	WHERE resultaat IS NOT NULL
	  AND resultaat <> ''
	  AND is_valid = True
	--  AND exists (select 1 from afnamelog l2 where l.vraag_id = l2.vraag_id and resultaat = 'Nietbeoordeeld')
	GROUP BY vraag_id
	ORDER BY vraag_id
) 
Update afnamelog l 
	Set is_open = x.is_open
From x
Where l.vraag_id = x.vraag_id;

-- update score_group voor toetsafname (A, B, C, D) op basis van score
UPDATE toetsafname
SET score_group =
    CASE
	    WHEN score IS NULL THEN NULL
        WHEN score < 4 THEN 'A'
        WHEN score < 6 THEN 'B'
        WHEN score < 8 THEN 'C'
        ELSE 'D'
    END;

-- add /update size to toets
--alter table toets
--add column size CHAR(1) NULL;
Update Toets
Set size = Case 
		When aantal_vragen <= 15 then 'S'
		When aantal_vragen <= 30 then 'M'
		Else 'L' End
;

-- add/update toetstijd to toets
--alter table toets add column toetstijd integer; 
UPDATE toets t
SET toetstijd = v.toetstijd
FROM (
    VALUES
    ('2025 TICT-V1SE1 BIM toets - ochtend', 60),
    ('2025 TICT-V1SE1 BIM toets - middag', 60),
    ('2025 TICT-V1SE1 Modelling toets - ochtend', 60),
    ('2025 TICT-V1SE1 Modelling toets - middag', 60),
    ('2025 TICT-V1SE1 Programming toets - ochtend', 80),
    ('2025 TICT-V1SE1 Programming toets - middag', 80),
    ('2025 TICT-V1SE1 Programming toets - 2e kans', 80),
    ('2025 TICT-V1SE1 CSC toets - ochtend', 60),
    ('2025 TICT-V1SE1 CSC toets - middag', 60),
    ('2025 TICT-V1SE1 TI toets - ochtend', 60),
    ('2025 TICT-V1SE1 TI toets - middag', 60),

    ('TMOI-IM-17 blok 1 2025-2026', 180),
    ('TMOI-EA-20 blok 1 2025-2026', 180),
    ('TMOI-BA-20 blok 1 2025-2026', 180),
    ('TMOI-DS-20 blok 1 2025-2026', 180),
    ('TMOI-PMC-17 blok 1 2025-2026', 180),
    ('TMOI-SO-20 blok 2 2025-2026', 180),
    ('TMOI-ML-25 blok 2 2025-2026', 180),
    ('TMOI-HCD-24 blok 2 2025-2026', 180),
    ('TMOI-DE-20 blok 2 2025-2026', 180),
    ('TMOI-BPM-17 blok 2 2025-2026', 180),

    ('2025 - TCHM-ATBO1V-19 - aanvangsblok 1 - blok 1 - V - TOETS1 - 1 - Shift 1', 150),
    ('2025 - TCHM-CBVD1V-19 - aanvangsblok 1 - blok 1 - V - TOETS1 - 1 - Shift 1', 150),
    ('2025 - TCHM-DAN11V-19 - aanvangsblok 1 - blok 1 - V - TOETS1 - 1 - Shift 1', 120),
    ('2025 - TCHY-SPEA3V-19 - aanvangsblok 1 - blok 1 - V - TOETS1 - 1 - Shift 1', 150),
    ('2025 - TCHY-SPEA3V-19 - aanvangsblok 1 - blok 2 - V - TOETS1 - 2 - Shift 1', 150),
    ('2025 - TCHY-TBCH3V-19 - aanvangsblok 2 - blok 2 - V - TOETS1 - 1 - Shift 1', 120),
    ('2025 - TCHY-CBVD1D-24 - aanvangsblok 1 - blok 1 - D - TOETS1 - 1 - Shift 1', 150),
    ('2025 - TCHY-CHAN4V-19 - aanvangsblok 2 - blok 2 - V - TOETS1 - 1 - Shift 1', 120),

    ('2025 - TLSC-MEZI1V-25 - aanvangsblok 1 - blok 1 - V - TOETS1 - 1 - Shift 1', 105),
    ('2025 - TLSC-BLAV1V-24 - aanvangsblok 1 - blok 1 - V - TOETS1 - 1 - Shift 1', 105),
    ('2025 - TLSC-DAVE1V-24 - aanvangsblok 1 - blok 1 - V - TOETS1 - 1 - Shift 1', 105),
    ('2025 - TLSC-MIA1V-24 - aanvangsblok 2 - blok 2 - V - TOETS1 - 1 - Shift 1', 105),
    ('2025 - TLSC-VIA1V-24 - aanvangsblok 2 - blok 2 - V - TOETS1 - 1 - Shift 1', 105),

    ('2025 - TLSC-BITT3V-25 - aanvangsblok 1 - blok 1 - V - TOETS1 - 1 - Shift 1', 105),
    ('2025 - TLSC-BITT3V-25 - aanvangsblok 1 - blok 2 - V - TOETS2 - 1 - Shift 1', 105),
    ('2025 - TLSC-BITT3V-25 - aanvangsblok 1 - blok 2 - V - TOETS3 - 1 - Shift 1', 105),
    ('2025 - TLSC-BITT3V-25 - aanvangsblok 1 - blok 2 - V - TOETS3 - 2 - Shift 1', 105),

    ('2025 - TLSC-MMD5V-18 - aanvangsblok 1 - blok 1 - V - TOETS2 - 1 - Shift 1', 105),
    ('2025 - TLSC-MOLMIC5V-18 - aanvangsblok 1 - blok 1 - V - TOETS1 - 1 - Shift 1', 105),
    ('2025 - TLSC-BTECH5V-13 - aanvangsblok 1 - blok 1 - V - TOETS1 - 1 - Shift 1', 150),
    ('2025 - TLSC-DOFAR4V-21 - aanvangsblok 1 - blok 1 - V - TOETS1 - 1 - Shift 1', 105)

) AS v(naam, toetstijd)
WHERE t.naam = v.naam;

-- add relative score-group, 
--Alter table toetsafname
--Add column score_group_rel char(1) NULL;

WITH grenzen AS (
    SELECT
        toets_id,
        percentile_disc(0.20) WITHIN GROUP (ORDER BY score) AS p20,
        percentile_disc(0.40) WITHIN GROUP (ORDER BY score) AS p40,
        percentile_disc(0.60) WITHIN GROUP (ORDER BY score) AS p60,
        percentile_disc(0.80) WITHIN GROUP (ORDER BY score) AS p80
    FROM toetsafname
    WHERE score IS NOT NULL
    GROUP BY toets_id
)
UPDATE toetsafname ta
SET score_group_rel =
    CASE
        WHEN ta.score <= g.p20 THEN 'A'  -- laagste 20%
        WHEN ta.score <= g.p40 THEN 'B'  -- 21-40%
        WHEN ta.score <= g.p60 THEN 'C'  -- 41-60%
        WHEN ta.score <= g.p80 THEN 'D'  -- 61-80%
        ELSE 'E'                         -- hoogste 20%
    END
FROM grenzen g
WHERE ta.toets_id = g.toets_id
  AND ta.score IS NOT NULL;
/*
-- get percentile values for tests
With x as (
SELECT
        toets_id,
        percentile_disc(0.20) WITHIN GROUP (ORDER BY score) AS p20,
        percentile_disc(0.40) WITHIN GROUP (ORDER BY score) AS p40,
        percentile_disc(0.60) WITHIN GROUP (ORDER BY score) AS p60,
        percentile_disc(0.80) WITHIN GROUP (ORDER BY score) AS p80
    FROM toetsafname
    WHERE score IS NOT NULL
    GROUP BY toets_id
) 
Select x.toets_id, t.naam, p20, p40, p60, p80
from x
join toets t on t.id = x.toets_id 
*/

-- determine relative progression in test
--alter table afnamelog add column toets_fase Smallint Null Check (toets_fase Between 1 And 5); 

WITH grenzen AS (
    SELECT
        toetsafname_id,
		MIN(datumtijd) as first_action,
		MAX(datumtijd) as last_action,
		 -- aantal seconden sinds vorige actie van kandidaat in log
  		EXTRACT(EPOCH FROM (
        	MAX(datumtijd)::timestamp - MIN(datumtijd)::timestamp
        ))::int AS total_seconds,
	   MIN(datumtijd)
		  + (MAX(datumtijd) - MIN(datumtijd)) * 0.20 AS t20,
	
		MIN(datumtijd)
		  + (MAX(datumtijd) - MIN(datumtijd)) * 0.40 AS t40,
	
		MIN(datumtijd)
		  + (MAX(datumtijd) - MIN(datumtijd)) * 0.60 AS t60,
	
		MIN(datumtijd)
		  + (MAX(datumtijd) - MIN(datumtijd)) * 0.80 AS t80
    FROM afnamelog
    Where is_valid = true 
    GROUP BY toetsafname_id
)
Update afnamelog l
Set toets_fase =
	Case 
		When datumtijd <= g.t20 Then 1 -- beginfase
		When datumtijd <= g.t40 Then 2 
		When datumtijd <= g.t60 Then 3 
		When datumtijd <= g.t80 Then 4 
		Else 5 -- eindfase
	End
From grenzen g
--join toetsafname ta on g.toets_afname_id = ta.id
Where l.toetsafname_id = g.toetsafname_id -- join grenzen to log
And is_valid = true;
--And ta.score Is Not Null;

-- update incorrect 'Opent vraag' events voor open vragen
-- alle 'Opent vraag' na 'Antwoord na opslaan' op is_valid=False als:
-- zelfde vraag geopend, binnen 1 seconde en id-range max 3
-- 10443 records naar invalid gezet (vs 10469)
Update afnamelog
Set is_valid = False
Where id IN (
	WITH open_saves AS (
	    SELECT *
	    FROM afnamelog
	    WHERE actie IN ('Antwoord na opslaan', 'Opent vraag')
	      AND is_open = TRUE
	)
	SELECT
	    l2.id
	FROM open_saves l2 -- opent vraag
	JOIN open_saves l1 -- antwoord na opslaan
	  ON l1.toetsafname_id = l2.toetsafname_id
	 AND l1.vraagnr = l2.vraagnr
	 AND l1.actie = 'Antwoord na opslaan'
	 AND l1.datumtijd BETWEEN l2.datumtijd - INTERVAL '1 second' AND l2.datumtijd -- events vinden binnen 1 seconde plaats
	 AND l2.id - l1.id <= 3 -- ids zitten max 1 events uit elkaar (ivm. blokintro en foutmarge volgorde events antwoord na opslaan & levert antwoord in)
	WHERE l2.actie = 'Opent vraag'
	)
;

-- zo ook alle "Opent blokintro" die in dezelfde set zit
-- controle op of de 'Opent vraag' is omgezet
-- 9275 records naar invalid gezet (vs 9385 met dubbelen)
Update afnamelog
Set is_valid = False
Where id in (
	WITH open_saves AS (
	    SELECT *
	    FROM afnamelog
	    WHERE actie IN ('Antwoord na opslaan', 'Opent blokintro')
	     -- AND is_open = TRUE
	)
	SELECT
	    l2.id
	FROM open_saves l2 -- opent blokintro
	JOIN open_saves l1 -- antwoord na opslaan
	  ON l1.toetsafname_id = l2.toetsafname_id
	 AND l1.actie = 'Antwoord na opslaan'
	 AND l1.is_open = True
	 AND l1.datumtijd BETWEEN l2.datumtijd - INTERVAL '1 second' AND l2.datumtijd -- events vinden binnen 1 seconde plaats
	 AND l2.id - l1.id <= 3 -- ids zitten max 1 events uit elkaar (ivm. blokintro en foutmarge volgorde events antwoord na opslaan & levert antwoord in)
	WHERE l2.actie = 'Opent blokintro'
	AND EXISTS ( -- er is een 'Opent vraag' event zojuist naar False gezet
		SELECT 1
		FROM afnamelog l3
		WHERE l1.toetsafname_id = l3.toetsafname_id
		AND l1.vraagnr = l3.vraagnr
		AND l3.actie = 'Opent vraag'
		AND l3.is_valid = False -- omgezet naar invalid hierboven
	 )
);

-- add cronbach alpha values to db
UPDATE toets AS t
SET cronbach_alpha = v.cronbach_alpha
FROM (
    VALUES
        ('2025 TICT-V1SE1 BIM   toets - ochtend', 0.62),
        ('2025 TICT-V1SE1 BIM toets - middag', 0.60),
        ('2025 TICT-V1SE1 Modelling toets - ochtend', 0.41),
        ('2025 TICT-V1SE1 Modelling toets - middag', 0.46),
        ('2025 TICT-V1SE1 Programming toets -   ochtend', 0.88),
        ('2025 TICT-V1SE1 Programming toets -   middag', 0.80),
        ('2025 TICT-V1SE1 Programming toets - 2e   kans', 0.84),
        ('2025 TICT-V1SE1 CSC toets - ochtend', 0.66),
        ('2025 TICT-V1SE1 CSC toets - middag', 0.59),
        ('2025 TICT-V1SE1 TI toets - ochtend', 0.54),
        ('2025 TICT-V1SE1 TI toets - middag', 0.43),

        ('2025 - TCHM-ATBO1V-19 - aanvangsblok 1 -   blok 1 - V - TOETS1 - 1 - Shift 1', 0.74),
        ('2025 - TCHM-CBVD1V-19 - aanvangsblok 1 -   blok 1 - V - TOETS1 - 1 - Shift 1', 0.83),
        ('2025 - TCHM-DAN11V-19 - aanvangsblok 1 -   blok 1 - V - TOETS1 - 1 - Shift 1', 0.78),
        ('2025 - TCHY-SPEA3V-19 - aanvangsblok 1 -   blok 1 - V - TOETS1 - 1 - Shift 1', 0.74),
        ('2025 - TCHY-SPEA3V-19 - aanvangsblok 1 -   blok 2 - V - TOETS1 - 2 - Shift 1', 0.84),
        ('2025 - TCHY-TBCH3V-19 - aanvangsblok 2 -   blok 2 - V - TOETS1 - 1 - Shift 1', 0.80),
        ('2025 - TCHY-CBVD1D-24 - aanvangsblok 1 -   blok 1 - D - TOETS1 - 1 - Shift 1', 0.90),
        ('2025 - TCHY-CHAN4V-19 - aanvangsblok 2 -   blok 2 - V - TOETS1 - 1 - Shift 1', 0.28),

        ('2025 - TLSC-MEZI1V-25 - aanvangsblok 1 -   blok 1 - V - TOETS1 - 1 - Shift 1', 0.85),
        ('2025 - TLSC-BLAV1V-24 - aanvangsblok 1 -   blok 1 - V - TOETS1 - 1 - Shift 1', 0.71),
        ('2025 - TLSC-DAVE1V-24 - aanvangsblok 1 -   blok 1 - V - TOETS1 - 1 - Shift 1', 0.73),
        ('2025 - TLSC-MIA1V-24 - aanvangsblok 2 -   blok 2 - V - TOETS1 - 1 - Shift 1', 0.82),
        ('2025 - TLSC-VIA1V-24 - aanvangsblok 2 -   blok 2 - V - TOETS1 - 1 - Shift 1', 0.58),
        ('2025 - TLSC-BITT3V-25 - aanvangsblok 1 -   blok 1 - V - TOETS1 - 1 - Shift 1', 0.77),
        ('2025 - TLSC-BITT3V-25 - aanvangsblok 1 -   blok 2 - V - TOETS2 - 1 - Shift 1', 0.70),
        ('2025 - TLSC-BITT3V-25 - aanvangsblok 1 -   blok 2 - V - TOETS3 - 1 - Shift 1', 0.81),
        ('2025 - TLSC-BITT3V-25 - aanvangsblok 1 -   blok 2 - V - TOETS3 - 2 - Shift 1', 0.81),
        ('2025 - TLSC-MMD5V-18 - aanvangsblok 1 -   blok 1 - V - TOETS2 - 1 - Shift 1', 0.72),
        ('2025 - TLSC-MOLMIC5V-18 - aanvangsblok 1   - blok 1 - V - TOETS1 - 1 - Shift 1', 0.63),
        ('2025 - TLSC-BTECH5V-13 - aanvangsblok 1 -   blok 1 - V - TOETS1 - 1 - Shift 1', 0.83),
        ('2025 - TLSC-DOFAR4V-21 - aanvangsblok 1 -   blok 1 - V - TOETS1 - 1 - Shift 1', 0.65)
) AS v(naam, cronbach_alpha)
WHERE regexp_replace(trim(t.naam), '\s+', ' ', 'g')
    = regexp_replace(trim(v.naam), '\s+', ' ', 'g');


