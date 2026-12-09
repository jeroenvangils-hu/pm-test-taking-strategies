import os
import shutil
from datetime import datetime
from pathlib import Path

import pm4py
from pm4py.objects.heuristics_net.obj import HeuristicsNet

import helpers

# generates multiple charts using pm4py and saves them to the report folder
class PMChartGenerator:
    def __init__(self, report_name='default', report_folder='pm-images/default', timestamp_prefix=None):
        self.report_name = report_name
        self.report_slug = helpers.create_file_name(report_name, fallback='report')
        self.report_folder = Path(report_folder)
        self.timestamp_prefix = timestamp_prefix or datetime.now().strftime('%Y%m%d%H%M')

    def output_file(self, suffix, extension='svg'):
        file_name = f'{self.timestamp_prefix}_{self.report_slug}-{suffix}.{extension}'
        return str(self.report_folder / file_name)

    @staticmethod
    def ensure_graphviz_dot_available():
        if shutil.which('dot'):
            return

        candidate_bins = [
            r'C:\Program Files\Graphviz\bin',
            r'C:\Program Files (x86)\Graphviz\bin',
        ]

        for bin_dir in candidate_bins:
            dot_path = os.path.join(bin_dir, 'dot.exe')
            if os.path.exists(dot_path):
                os.environ['PATH'] = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"
                os.environ.setdefault('GRAPHVIZ_DOT', dot_path)
                return

        raise RuntimeError('Graphviz dot.exe not found. Install Graphviz and ensure dot.exe is on PATH.')

    def generate_heuristics_net(self, event_log, threshold=0.5):
        heu_net: HeuristicsNet = pm4py.discover_heuristics_net(event_log, dependency_threshold=threshold)
        pm4py.save_vis_heuristics_net(heu_net, self.output_file('heuristics_net'), format='svg')

    def generate_directly_follows(self, event_log):
        dfg, start_activities, end_activities = pm4py.discover_dfg(event_log)
        pm4py.save_vis_dfg(dfg, start_activities, end_activities, self.output_file('directly_follows'), format='svg')

    def generate_alpha_miner_petri_net(self, event_log):
        net, initial_marking, final_marking = pm4py.discover_petri_net_alpha(event_log)
        pm4py.save_vis_petri_net(net, initial_marking, final_marking, self.output_file('alpha_miner_petri_net'), format='svg')

    def generate_bpmn_split_miner(self, event_log):
        bpmn_graph = pm4py.discover_bpmn_split_miner(
            event_log,
            epsilon=0.1,
            eta=0.4,
            variant='classic',
        )
        pm4py.save_vis_bpmn(bpmn_graph, self.output_file('bpmn_split_miner'), format='svg')

    def generate_inductive_miner_petri_net(self, event_log):
        net, initial_marking, final_marking = pm4py.discover_petri_net_inductive(event_log)
        pm4py.save_vis_petri_net(net, initial_marking, final_marking, self.output_file('inductive_miner_petri_net'), format='svg')
