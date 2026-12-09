import os
from datetime import datetime
from pathlib import Path

import pandas
import pandas.io.sql as psql
import pm4py
from pm4py.objects.log.obj import EventLog
from sqlalchemy import create_engine

from charts.DottedChartGenerator import DottedChartGenerator
from charts.LineChartGenerator import LineChartGenerator
from charts.PMChartGenerator import PMChartGenerator
from charts.PerformanceSpectrumGenerator import PerformanceSpectrumGenerator
from charts.ProcessCubeGenerator import ProcessCubeGenerator

import helpers

from dotenv import load_dotenv
load_dotenv()


class PMReportGenerator:

    def __init__(self, report_name, report_folder=None, timestamp_prefix=None, output_root=os.getenv('OUTPUT_ROOT') or 'pm-images'):
        self.report_name = report_name
        self.timestamp_prefix = timestamp_prefix or datetime.now().strftime('%Y%m%d%H%M')

        self.report_slug = helpers.create_file_name(report_name, fallback='report')
        project_root = Path(__file__).resolve().parent
        self.output_root = Path(output_root)
        if not self.output_root.is_absolute():
            self.output_root = project_root / self.output_root

        if report_folder:
            folder_slug = helpers.create_file_name(report_folder, fallback=self.report_slug)
        else:
            folder_slug = self.report_slug

        self.report_folder = self.output_root / folder_slug
        helpers.ensure_folder_exists(str(self.report_folder))

    def get_db_engine(self):
        user = os.getenv('DB_USER')
        password = os.getenv('DB_PASSWORD')
        host = os.getenv('DB_HOST')
        port = os.getenv('DB_PORT')
        dbname = os.getenv('DB_NAME')
        return create_engine(f'postgresql+psycopg2://{user}:{password}@{host}:{port}/{dbname}')

    def get_event_log_from_db(self, query, case_id='resultaat_id', activity_key='actie', timestamp_key='tijdstip'):
        engine = self.get_db_engine()
        dataframe = psql.read_sql_query(query, engine)
        dataframe = pm4py.format_dataframe(
            dataframe,
            case_id=case_id,
            activity_key=activity_key,
            timestamp_key=timestamp_key,
        )
        event_log: EventLog = pm4py.convert_to_event_log(dataframe)
        return event_log, dataframe

    def dump_query_result_to_csv(self, dataframe, report_name=None):
        csv_filename = self.output_file('query_result', extension='csv', report_name=report_name)
        export_df = helpers.format_dataframe_for_csv_export(dataframe)
        try:
            export_df.to_csv(csv_filename, sep=';', decimal=',', index=False, encoding='utf-8')
            return csv_filename
        except PermissionError:
            fallback_name = self.output_file(
                f'query_result_{datetime.now().strftime("%Y%m%d%H%M%S")}',
                extension='csv',
                report_name=report_name,
            )
            export_df.to_csv(fallback_name, sep=';', decimal=',', index=False, encoding='utf-8')
            return fallback_name

    # helper function to generate output file path with timestamp prefix    
    def output_file(self, suffix, extension='svg', report_name=None):
        current_slug = self.report_slug
        if report_name:
            current_slug = helpers.create_file_name(report_name, fallback=self.report_slug)

        file_name = f'{self.timestamp_prefix}_{current_slug}-{suffix}.{extension}'
        return str(self.report_folder / file_name)

    # generates all the pmcharts for the given query and activity key, saves them to the report folder
    def generate_pm_views(self, report_name, query, heuristics_threshold=0.5, activity_key=None, timestamp_key=None):
        if activity_key is None:
            activity_key = 'actie'
        if timestamp_key is None:
            timestamp_key = 'tijdstip'

        PMChartGenerator.ensure_graphviz_dot_available()
        event_log, dataframe = self.get_event_log_from_db(query, activity_key=activity_key, timestamp_key=timestamp_key)
        self.dump_query_result_to_csv(dataframe, report_name=report_name)

        chart_generator = PMChartGenerator(report_name=report_name, report_folder=self.report_folder, timestamp_prefix=self.timestamp_prefix)
        chart_generator.generate_heuristics_net(event_log, threshold=heuristics_threshold)
        chart_generator.generate_directly_follows(event_log)
        #chart_generator.generate_inductive_miner_petri_net(event_log)
        #chart_generator.generate_alpha_miner_petri_net(event_log)
        #chart_generator.generate_bpmn_split_miner(event_log)

    def generate_process_cube(self, report_name, query, x_col, y_col, agg_col="@@sojourn_time", parameters=None, activity_key=None, timestamp_key=None):
        if activity_key is None:
            activity_key = 'actie'
        if timestamp_key is None:
            timestamp_key = 'tijdstip'

        event_log, dataframe = self.get_event_log_from_db(query, activity_key=activity_key, timestamp_key=timestamp_key)
        self.dump_query_result_to_csv(dataframe, report_name=report_name)

        process_cube_generator = ProcessCubeGenerator(report_name=report_name, report_folder=self.report_folder, timestamp_prefix=self.timestamp_prefix)
        feature_table = process_cube_generator.build_feature_table(dataframe)

        process_cube_generator.generate_process_cube(feature_table, x_col, y_col, agg_col, parameters)

    def generate_event_frequency_heatmap(self, report_name, query, x_col='score_group_rel', y_col='vraag_toestand', percentage_mode='all', activity_key=None, timestamp_key=None):
        if activity_key is None:
            activity_key = y_col
        if timestamp_key is None:
            timestamp_key = 'tijdstip'

        event_log, dataframe = self.get_event_log_from_db(query, activity_key=activity_key, timestamp_key=timestamp_key)
        self.dump_query_result_to_csv(dataframe, report_name=report_name)

        process_cube_generator = ProcessCubeGenerator(report_name=report_name, report_folder=self.report_folder, timestamp_prefix=self.timestamp_prefix)
        process_cube_generator.generate_event_frequency_heatmap(
            dataframe,
            x_col=x_col,
            y_col=y_col,
            percentage_mode=percentage_mode,
        )
        

    # generate dotted chart overview for the given query and activity key
    def generate_dotted_chart(
        self,
        report_name,
        query,
        activity_key,
        attribute_keys=["tijdstip", "kandidaat_id"],
        timestamp_key=None,
        use_label_markers=False,
        use_relative_time=True,
    ):
        if timestamp_key is None:
            timestamp_key = 'tijdstip'

        event_log, dataframe = self.get_event_log_from_db(query, activity_key=activity_key, timestamp_key=timestamp_key)
        self.dump_query_result_to_csv(dataframe, report_name=report_name)
        dotted_chart_generator = DottedChartGenerator(report_name=report_name)
        dotted_chart_generator.generate(
            dataframe,
            self.output_file(f'dotted_chart_{helpers.create_file_name(report_name)}', report_name=report_name),
            attributes=attribute_keys,
            time_bucket='raw',
            title=report_name,
            show_overlap_spread=True,
            use_label_markers=use_label_markers,
            use_relative_time=use_relative_time,
        )

    # generate linechart for the given query and activity key, assumes kandidaat_id as color grouping. 
    # attribute keys contain
    def generate_linechart(
        self,
        report_name,
        query,
        activity_key=None,
        attribute_keys=["tijdstip", "vraagnr", "kandidaat_id"],
        linechart_use_sequence_blocks=False,
        linechart_sequence_block_size=1,
        timestamp_key=None,
        use_relative_time=True,
        highlight_kandidaat_id=None,
    ):
        if timestamp_key is None:
            timestamp_key = 'tijdstip'

        event_log, dataframe = self.get_event_log_from_db(query, activity_key=activity_key, timestamp_key=timestamp_key)
        self.dump_query_result_to_csv(dataframe, report_name=report_name)
        linechart_generator = LineChartGenerator(report_name=report_name)

        linechart_generator.generate(
            dataframe,
            self.output_file(f'linechart_{helpers.create_file_name(report_name)}', report_name=report_name),
            attributes=attribute_keys,
            title=report_name,
            use_sequence_blocks=linechart_use_sequence_blocks,
            sequence_block_size=linechart_sequence_block_size,
            use_relative_time=use_relative_time,
            highlight_kandidaat_id=highlight_kandidaat_id,
        )

    def generate_performance_spectrum(
        self,
        report_name,
        query,
        activity_key='vraag_toestand',
        activities=None,
        timestamp_key='tijdstip',
        use_relative_time=True,
        show_question_numbers=False,
        question_column='vraagnr',
        question_prefix='V',
    ):
        if activities is None:
            activities = ['VIEW', 'ANSWER']
        event_log, dataframe = self.get_event_log_from_db(query, activity_key=activity_key, timestamp_key=timestamp_key)
        self.dump_query_result_to_csv(dataframe, report_name=report_name)
        generator = PerformanceSpectrumGenerator(
            report_name=report_name,
            report_folder=self.report_folder,
            timestamp_prefix=self.timestamp_prefix,
        )
        generator.generate(
            dataframe,
            self.output_file(f'performance_spectrum_{helpers.create_file_name(report_name)}', report_name=report_name),
            activity_column=activity_key,
            activities=activities,
            relative_time=use_relative_time,
            title=report_name,
            show_question_numbers=show_question_numbers,
            question_column=question_column,
            question_prefix=question_prefix,
        )

def raw_log_view(run_timestamp):
    report_generator = PMReportGenerator(report_name='Raw log view', report_folder='raw-log-view', timestamp_prefix=run_timestamp)
    report_name = 'Raw log view MEZI (176)'
    query: str = "SELECT * FROM afnamelog_enriched where toets_id = 176"    
    #report_generator.generate_pm_views(report_name, query, activity_key='actie', heuristics_threshold=0.8)
    #report_generator.generate_linechart(report_name, query, activity_key='actie', attribute_keys=["tijdstip", "vraagnr", "kandidaat_id"]) --> kan niet, bevat (soms) geen vraagnr
    report_generator.generate_dotted_chart(report_name, query, activity_key='actie', attribute_keys=["tijdstip", "kandidaat_id", "actie"])
    return report_name, query

def strategy_view_answer_review(run_timestamp):
    report_generator = PMReportGenerator(report_name='View-anwswer-review', report_folder='view-answer-review-strategy', timestamp_prefix=run_timestamp)
    report_name = 'View-Answer-Review toets student 9000003'
    query: str = "SELECT * FROM strategy_review_answer where resultaat_id = 9000003"
    #report_generator.generate_pm_views(report_name, query, activity_key='vraag_toestand_with_vraagnr')

    report_name = 'Sequencing Answer toets 166 (DS)'
    query: str = "SELECT * FROM strategy_review_answer where toets_id = 166"
    #report_generator.generate_pm_views(report_name, query, activity_key='vraag_toestand', heuristics_threshold=0.8)
    #report_generator.generate_dotted_chart(report_name, query, activity_key='skip_toestand', attribute_keys=["tijdstip", "kandidaat_id", "vraagnr"])

    report_name = 'Sequencing View toets 166 (DS)'
    query: str = "SELECT * FROM strategy_sequencing_view where toets_id = 166"    
    #report_generator.generate_linechart(report_name, query, activity_key='skip_toestand', attribute_keys=["tijdstip", "vraagnr", "kandidaat_id"])
    #report_generator.generate_pm_views(report_name, query, activity_key='skip_toestand', heuristics_threshold=0.8)

    report_name = 'View-Review-Answer student 9001126' #9001136'
    query: str = "SELECT * FROM strategy_review_answer where resultaat_id = 9001126"
    #report_generator.generate_pm_views(report_name, query, activity_key='vraag_toestand_with_vraagnr')
    #report_generator.generate_pm_views(report_name, query, activity_key='vraag_toestand')

    report_name = 'View-Review-Answer toets all ' 
    query: str = "SELECT * FROM strategy_review_answer " #Where toetssize = 'S'
    #parameters = {
    #    "aggregation_function": "sum",
    #    "percentage_mode": "column"
    #}
    # Process-cube (case-level)
    #report_generator.generate_process_cube(report_name, query, x_col='concept:name', y_col='score_group_rel', agg_col="percentage", parameters=parameters, activity_key='vraag_toestand')

    # Event-level heatmap (zonder process cube), totaal = 100%
    #report_generator.generate_event_frequency_heatmap(report_name,query,x_col='score_group',y_col='vraag_toestand',percentage_mode='all',activity_key='vraag_toestand')
    return report_name, query

def strategy_sequencing(run_timestamp):
    report_generator = PMReportGenerator(report_name='Sequencing answer', report_folder='sequencing-answer', timestamp_prefix=run_timestamp)
    # ---------------------------
    # sequencing by answer
    # ---------------------------

    report_name = 'Sequencing Answer toets 155 (MOD-0) scoregroup D'
    query: str = "SELECT * FROM strategy_sequencing_answer where toets_id = 155 and score_group_rel = 'D'"
    #report_generator.generate_dotted_chart(report_name, query, activity_key='skip_toestand', attribute_keys=["tijdstip", "kandidaat_id", "vraagnr"])    
    #report_generator.generate_linechart(report_name, query, activity_key='skip_toestand', attribute_keys=["tijdstip", "vraagnr", "kandidaat_id"], linechart_use_sequence_blocks=False, linechart_sequence_block_size=1)
    
    report_name = 'Sequencing Answer toets 155 (MOD-0) scoregroup A'
    query: str = "SELECT * FROM strategy_sequencing_answer where toets_id = 155 and score_group_rel = 'A'"
    #report_generator.generate_dotted_chart(report_name, query, activity_key='skip_toestand', attribute_keys=["tijdstip", "kandidaat_id", "vraagnr"])
    #report_generator.generate_linechart(report_name, query, activity_key='skip_toestand', attribute_keys=["tijdstip", "vraagnr", "kandidaat_id"], linechart_use_sequence_blocks=False, linechart_sequence_block_size=1)

    report_name = 'Sequencing-answer toets small'  
    query: str = "SELECT * FROM strategy_sequencing_answer where toetssize = 'S' " #Where toetssize = 'S'
    #report_generator.generate_pm_views(report_name, query, activity_key='skip_toestand', heuristics_threshold=0.8)

    report_name = 'Sequencing-answer toets BITT3V (large)'  
    query: str = "SELECT * FROM strategy_sequencing_answer where toets_id = 184" # 
    #report_generator.generate_linechart(report_name, query, activity_key='skip_toestand', attribute_keys=["tijdstip", "vraagnr", "kandidaat_id"])
    #report_generator.generate_dotted_chart(report_name, query, activity_key='skip_toestand', attribute_keys=["tijdstip", "kandidaat_id", "vraagnr"])
    #report_generator.generate_pm_views(report_name, query, activity_key='skip_toestand', heuristics_threshold=0.8)

    #report_name = 'Sequencing-answer toets DS (166)'  
    #query: str = "SELECT * FROM strategy_sequencing_answer where toets_id = 166" #
    
    report_name = 'Sequencing Answer toets 161 (CSC-o)'
    query: str = "SELECT * FROM strategy_sequencing_answer where toets_id = 161"

    #report_name = 'Sequencing-answer toets Prog-o (156)'  
    #query: str = "SELECT * FROM strategy_sequencing_answer where toets_id = 156" #programming
    report_generator.generate_linechart(report_name, query, activity_key='skip_toestand', attribute_keys=["tijdstip", "vraagnr", "kandidaat_id"],highlight_kandidaat_id=1000161)
    #report_generator.generate_dotted_chart(report_name, query, activity_key='vraagnr', attribute_keys=["tijdstip", "kandidaat_id", "vraagnr"], use_label_markers=True)
    #report_generator.generate_pm_views(report_name, query, activity_key='skip_toestand', heuristics_threshold=0.8)

    # ---------------------------
    # sequencing by view
    # ---------------------------
    report_name = 'Sequencing View toets 166 (DS) scoregroup A'
    query: str = "SELECT * FROM strategy_sequencing_view where toets_id = 166 AND score_group_rel = 'A'"    
    #report_generator.generate_linechart(report_name, query, activity_key='skip_toestand', attribute_keys=["tijdstip", "vraagnr", "kandidaat_id"])
    #report_generator.generate_pm_views(report_name, query, activity_key='skip_toestand', heuristics_threshold=0.8)

    report_name = 'Sequencing View toets 166 (DS) scoregroup D'
    query: str = "SELECT * FROM strategy_sequencing_view where toets_id = 166 AND score_group_rel = 'D'"    
    #report_generator.generate_linechart(report_name, query, activity_key='skip_toestand', attribute_keys=["tijdstip", "vraagnr", "kandidaat_id"])
    #report_generator.generate_pm_views(report_name, query, activity_key='skip_toestand', heuristics_threshold=0.8)

    return report_name, query

def strategy_rapid_guessing(run_timestamp):
    """
    Rapid guessing strategy - zet de vraagnr af tegen tijdstip van antwoorden. Controle op nt10- of 3s-norm
    Observaties: RG komt nauwelijks in de resultaatset voor volgens nt10 en 3s-norm. Hits zijn vaak een revisie van een eerder antwoord. 
    Gedurende de hele toets komt niet voor, max 6 RG-antwoorden voor een kandidaat. 
    """
    report_generator = PMReportGenerator(report_name='Rapid guessing strategy', report_folder='rapid-guessing', timestamp_prefix=run_timestamp)
    report_name = 'Rapid guessing toets CSC(m) 160'
    query: str = "SELECT * FROM strategy_rapid_guessing where toets_id = 160"
    report_generator.generate_pm_views(report_name, query, activity_key='vraagnr', timestamp_key='answer_tijdstip', heuristics_threshold=0.8)
    report_generator.generate_event_frequency_heatmap(report_name, query, x_col='score_group_rel', y_col='is_rapid_nt10', percentage_mode='all', activity_key='vraagnr', timestamp_key='answer_tijdstip')
    return report_name, query

if __name__ == "__main__":
    run_timestamp = datetime.now().strftime('%Y%m%d%H%M')
    #raw_log_view(run_timestamp)
    strategy_sequencing(run_timestamp)
    #report_generator = PMReportGenerator(report_name='Rapid guessing strategy', report_folder='rapid-guessing', timestamp_prefix=run_timestamp)
    






