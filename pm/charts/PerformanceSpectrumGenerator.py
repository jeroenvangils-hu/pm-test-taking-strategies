import math
import os
import subprocess
import tempfile
import uuid
from contextlib import suppress
from datetime import datetime
from pathlib import Path

import pandas as pd
import pm4py
from pm4py.algo.discovery.performance_spectrum import algorithm as performance_spectrum_discovery
from pm4py.visualization.performance_spectrum.variants.neato import give_color_to_line

import helpers
from charts.PMChartGenerator import PMChartGenerator

ALIAS_MAP = {
    'tijdstip': 'time:timestamp',
    'time:timestamp': 'time:timestamp',
    'view_tijdstip': 'time:timestamp',
    'answer_tijdstip': 'time:timestamp',
    'resultaat_id': 'case:concept:name',
    'resultaatid': 'case:concept:name',
    'case:concept:name': 'case:concept:name',
    'kandidaat_id': 'case:concept:name',
}


def _format_elapsed_hhmmss(seconds_value):
    if seconds_value is None or pd.isna(seconds_value):
        return ''
    total_seconds = int(round(float(seconds_value)))
    if total_seconds < 0:
        total_seconds = 0
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f'{hours:02d}:{minutes:02d}:{seconds:02d}'


def _format_question_label(val, prefix='V'):
    if val is None or pd.isna(val) or str(val).strip() == '':
        return ''
    val_str = str(val).strip()
    try:
        f_val = float(val_str)
        if f_val.is_integer():
            val_clean = str(int(f_val))
        else:
            val_clean = str(f_val)
    except (ValueError, TypeError):
        val_clean = val_str
    return f'{prefix}{val_clean}' if prefix else val_clean


def _choose_time_step(total_duration):
    """
    Kiest een logische stapgrootte in seconden (bijv. 10s, 30s, 1m, 2m, 5m, 10m, 15m, 20m, 30m, 1u, etc.)
    op basis van de totale benutte tijdsduur, gericht op ongeveer 4 tot 6 tijdintervallen.
    """
    candidate_steps = [
        10,       # 10s
        15,       # 15s
        30,       # 30s
        60,       # 1 min
        120,      # 2 min
        300,      # 5 min
        600,      # 10 min
        900,      # 15 min
        1200,     # 20 min
        1800,     # 30 min
        3600,     # 1 uur
        7200,     # 2 uur
        10800,    # 3 uur
        14400,    # 4 uur
        21600,    # 6 uur
        43200,    # 12 uur
        86400,    # 24 uur
    ]
    if total_duration <= 0:
        return 60

    target_intervals = 5
    best_step = candidate_steps[0]
    best_diff = float('inf')

    for step in candidate_steps:
        num_intervals = total_duration / step
        if 2 <= num_intervals <= 8:
            diff = abs(num_intervals - target_intervals)
            if diff < best_diff:
                best_diff = diff
                best_step = step

    if best_diff == float('inf'):
        for step in candidate_steps:
            if step >= total_duration / target_intervals:
                return step
        return candidate_steps[-1]

    return best_step


def _find_column(df, candidates):
    for col in candidates:
        if col in df.columns:
            return col
    return None


class PerformanceSpectrumGenerator:
    """
    Genereert Performance Spectrum visualisaties (SVG) met behulp van pm4py en Neato.
    """

    def __init__(self, report_name='default', report_folder='pm-images/default', timestamp_prefix=None, alias_map=None):
        self.report_name = report_name
        self.report_slug = helpers.create_file_name(report_name, fallback='report')
        self.report_folder = Path(report_folder)
        self.timestamp_prefix = timestamp_prefix or datetime.now().strftime('%Y%m%d%H%M')
        self.alias_map = dict(ALIAS_MAP)
        if alias_map:
            self.alias_map.update(alias_map)

    def output_file(self, suffix, extension='svg'):
        file_name = f'{self.timestamp_prefix}_{self.report_slug}-{suffix}.{extension}'
        return str(self.report_folder / file_name)

    def _prepare_event_log(self, df, activity_column, relative_time=True, question_column=None):
        if activity_column not in df.columns:
            return None, f"Visual niet gemaakt: kolom '{activity_column}' ontbreekt.", None

        case_column = _find_column(df, ['resultaat_id', 'resultaatid', 'case:concept:name', 'kandidaat_id'])
        time_column = _find_column(df, ['tijdstip', 'time:timestamp', 'view_tijdstip', 'answer_tijdstip'])

        if case_column is None or time_column is None:
            return None, 'Visual niet gemaakt: kolommen resultaat_id en/of tijdstip ontbreken.', None

        cols_to_keep = [case_column, activity_column, time_column]
        q_col = None
        if question_column and question_column in df.columns:
            q_col = question_column
            if q_col not in cols_to_keep:
                cols_to_keep.append(q_col)
        else:
            cand_q = _find_column(df, ['vraagnr', 'question_nr', 'vraag_nr', 'question'])
            if cand_q and cand_q not in cols_to_keep:
                q_col = cand_q
                cols_to_keep.append(cand_q)

        event_df = df[cols_to_keep].copy().dropna(subset=[case_column, activity_column, time_column])
        if event_df.empty:
            return None, 'Visual niet gemaakt: geen bruikbare events na opschonen.', None

        event_df[activity_column] = event_df[activity_column].astype(str)
        event_df[time_column] = pd.to_datetime(event_df[time_column], errors='coerce')
        event_df = event_df.dropna(subset=[time_column])
        if event_df.empty:
            return None, 'Visual niet gemaakt: tijdstip kan niet worden geparsed.', None

        if relative_time:
            elapsed_s = (event_df[time_column] - event_df.groupby(case_column)[time_column].transform('min')).dt.total_seconds()
            event_df[time_column] = pd.to_datetime('1970-01-01 00:00:00', utc=True) + pd.to_timedelta(elapsed_s, unit='s')

        pm_df = pm4py.format_dataframe(
            event_df,
            case_id=case_column,
            activity_key=activity_column,
            timestamp_key=time_column,
        )
        return pm4py.convert_to_event_log(pm_df), None, q_col

    def _extract_spectrum_data(self, event_log, activities, question_column=None):
        items = []
        for trace in event_log:
            filtered_events = [e for e in trace if e.get('concept:name') in activities]
            for i in range(len(filtered_events) - len(activities) + 1):
                sub_events = filtered_events[i : i + len(activities)]
                if [e.get('concept:name') for e in sub_events] == activities:
                    timestamps = [e['time:timestamp'].timestamp() for e in sub_events]
                    q_val = None
                    if question_column:
                        for ev in sub_events:
                            if question_column in ev and pd.notna(ev[question_column]):
                                q_val = ev[question_column]
                                break
                    items.append({
                        'points': timestamps,
                        'label': q_val
                    })
        return items

    def render_neato(
        self,
        perf_spectrum,
        output_path,
        n_div=None,
        title=None,
        show_question_numbers=False,
        question_prefix='V',
    ):
        """
        Rendert de performance spectrum datastructuur naar SVG via Neato met een compacte layout.
        Ondersteunt optioneel vraagnummer-labels bovenin bij de start van de lijn op de bovenste as.
        """
        PMChartGenerator.ensure_graphviz_dot_available()

        list_activities = perf_spectrum.get('list_activities', [])
        if not list_activities:
            raise ValueError('Geen activiteiten opgegeven voor performance spectrum.')

        items = perf_spectrum.get('items')
        if not items:
            raw_points = perf_spectrum.get('points', [])
            if not raw_points:
                raise ValueError('Geen datapunten gevonden voor de opgegeven reeks activiteiten.')
            items = [{'points': p, 'label': None} for p in raw_points]

        points = [it['points'] for it in items if it.get('points')]
        if not points:
            raise ValueError('Geen geldige datapunten gevonden voor de opgegeven reeks activiteiten.')

        # Layout parameters (in inches / Graphviz units, 72 pt per inch)
        act_divider = 1.8
        date_divider = 0.35
        top_label_offset = 0.16
        overall_length = 9.0
        layout_ext_multiplier = 72.0
        label_offset = 0.25

        min_x = min(x[0] for x in points)
        max_x = max(x[-1] for x in points)
        total_duration = max(max_x - min_x, 1.0)

        if n_div is not None and n_div > 0:
            step = total_duration / float(n_div)
            axis_min = min_x
            axis_max = max_x
        else:
            step = _choose_time_step(total_duration)
            if 0 <= min_x < step:
                axis_min = 0.0
            else:
                axis_min = math.floor(min_x / step) * step

            axis_max = math.ceil(max_x / step) * step
            if axis_max <= axis_min:
                axis_max = axis_min + step

        axis_span = axis_max - axis_min if axis_max > axis_min else 1.0

        all_diffs = [
            x[i + 1] - x[i]
            for x in points
            for i in range(len(x) - 1)
        ]
        min_diff = min(all_diffs) if all_diffs else 0.0
        max_diff = max(all_diffs) if all_diffs else 1.0
        diff_span = max_diff - min_diff if max_diff > min_diff else 1.0

        sorted_items = sorted(items, key=lambda it: it['points'][-1] - it['points'][0], reverse=True)

        # Bereken posities voor vraagnummer-labels met overlap-correctie (naar rechts schuiven bij te dicht op elkaar)
        adjusted_label_x = {}
        if show_question_numbers:
            label_entries = []
            for idx, item in enumerate(sorted_items):
                q_label = _format_question_label(item.get('label'), prefix=question_prefix)
                if q_label and item.get('points'):
                    p0 = item['points'][0]
                    orig_x_pt = ((p0 - axis_min) / axis_span * overall_length) * layout_ext_multiplier
                    label_entries.append({
                        'idx': idx,
                        'orig_x': orig_x_pt,
                        'label': q_label,
                        'p0': p0,
                    })

            label_entries.sort(key=lambda e: (e['orig_x'], e['p0']))
            last_x = -float('inf')
            last_label = ''
            for entry in label_entries:
                orig_x = entry['orig_x']
                lbl = entry['label']
                # Compacte tussenruimte om overlap te voorkomen zonder te veel witruimte
                min_gap = max(4.5, (len(last_label) + len(lbl)) * 1.6 + 1.2) if last_label else 0.0
                adj_x = max(orig_x, last_x + min_gap)
                last_x = adj_x
                last_label = lbl
                adjusted_label_x[entry['idx']] = adj_x

        lines = [
            'graph G {',
            'graph [bgcolor="transparent", margin="0.05", pad="0.05"];',
            'node [fontname="Segoe UI, Arial, sans-serif"];',
            'edge [penwidth="1.0"];',
        ]
        if title:
            lines.append(f'label=<<FONT POINT-SIZE="14" FACE="Segoe UI, Arial, sans-serif"><B>{title}</B></FONT>>;\nlabelloc="top";\n')

        # Datalijnen en optionele vraagnummers
        for idx, item in enumerate(sorted_items):
            polyline = item['points']
            q_label = _format_question_label(item.get('label'), prefix=question_prefix) if show_question_numbers else ''
            this_pts = []
            for i, p in enumerate(polyline):
                p_id = 'n' + uuid.uuid4().hex + 'e'
                first_coord = (p - axis_min) / axis_span * overall_length
                second_coord = act_divider * (len(list_activities) - i - 1)
                lines.append(
                    f'{p_id} [label="", pos="{first_coord * layout_ext_multiplier:.3f},{second_coord * layout_ext_multiplier:.3f}!", shape=none, width="0px", height="0px"];'
                )
                this_pts.append(p_id)

                # Vraagnummer bovenin bij de start van de lijn op de bovenste as (i == 0)
                if i == 0 and q_label:
                    lbl_id = 'n' + uuid.uuid4().hex + 'e'
                    lbl_x = adjusted_label_x.get(idx, first_coord * layout_ext_multiplier)
                    lines.append(
                        f'{lbl_id} [label="{q_label}", pos="{lbl_x:.3f},{(second_coord + top_label_offset) * layout_ext_multiplier:.3f}!", shape=none, width="0px", height="0px", fontsize="7", fontcolor="#4b5563"];'
                    )

            for i in range(len(this_pts) - 1):
                diff = polyline[i + 1] - polyline[i]
                color = give_color_to_line((diff - min_diff) / diff_span)
                lines.append(f'{this_pts[i]} -- {this_pts[i + 1]} [ color="{color}", penwidth="1.2" ];')

        # Activiteitsassen en labels
        for i, act in enumerate(list_activities):
            second_coord = act_divider * (len(list_activities) - i - 1)
            s_id = 'n' + uuid.uuid4().hex + 'e'
            e_id = 'n' + uuid.uuid4().hex + 'e'
            a_id = 'n' + uuid.uuid4().hex + 'e'

            lines.append(
                f'{s_id} [label="", pos="0,{second_coord * layout_ext_multiplier:.3f}!", shape=none, width="0px", height="0px"];'
            )
            lines.append(
                f'{e_id} [label="", pos="{overall_length * layout_ext_multiplier:.3f},{second_coord * layout_ext_multiplier:.3f}!", shape=none, width="0px", height="0px"];'
            )
            lines.append(f'{s_id} -- {e_id} [ color="#444444", penwidth="1.5" ];')

            act_x = (overall_length + label_offset) * layout_ext_multiplier
            lines.append(
                f'{a_id} [label="  {act}", pos="{act_x:.3f},{second_coord * layout_ext_multiplier:.3f}!", shape=none, width="0px", height="0px", fontsize="12", fontcolor="#111827"];'
            )

        # Tijdstappen onderaan
        bottom_coord = 0.0
        if n_div is not None and n_div > 0:
            for j in range(n_div + 1):
                pos = float(j * overall_length) / float(n_div)
                tst_seconds = axis_min + (float(j) / float(n_div)) * (axis_max - axis_min)
                time_label = _format_elapsed_hhmmss(tst_seconds)
                n_id = 'n' + uuid.uuid4().hex + 'e'
                lines.append(
                    f'{n_id} [label="{time_label}", pos="{pos * layout_ext_multiplier:.3f},{(bottom_coord - date_divider) * layout_ext_multiplier:.3f}!", shape=none, width="0px", height="0px", fontsize="10", fontcolor="#4b5563"];'
                )
        else:
            num_ticks = int(round((axis_max - axis_min) / step)) + 1
            for j in range(num_ticks):
                tst_seconds = axis_min + j * step
                pos = (tst_seconds - axis_min) / axis_span * overall_length
                time_label = _format_elapsed_hhmmss(tst_seconds)
                n_id = 'n' + uuid.uuid4().hex + 'e'
                lines.append(
                    f'{n_id} [label="{time_label}", pos="{pos * layout_ext_multiplier:.3f},{(bottom_coord - date_divider) * layout_ext_multiplier:.3f}!", shape=none, width="0px", height="0px", fontsize="10", fontcolor="#4b5563"];'
                )

        lines.append('}')
        dot_content = '\n'.join(lines)

        with tempfile.NamedTemporaryFile(suffix='.gv', delete=False, mode='w', encoding='utf-8') as gv_f:
            gv_path = gv_f.name
            gv_f.write(dot_content)

        try:
            subprocess.run(['neato', '-n1', '-Tsvg', gv_path, '-o', output_path], check=True, capture_output=True)
        finally:
            with suppress(FileNotFoundError):
                os.remove(gv_path)

    def generate(
        self,
        dataframe,
        output_file,
        activity_column,
        activities,
        relative_time=True,
        title=None,
        n_div=None,
        show_question_numbers=False,
        question_column=None,
        question_prefix='V',
    ):
        """
        Berekent en schrijft het performance spectrum direct weg naar een SVG bestand.
        """
        event_log, warning, detected_q_col = self._prepare_event_log(
            dataframe,
            activity_column,
            relative_time=relative_time,
            question_column=question_column,
        )
        if warning:
            raise ValueError(warning)

        items = self._extract_spectrum_data(
            event_log,
            activities,
            question_column=detected_q_col,
        )
        if not items:
            raise ValueError('Geen datapunten gevonden voor deze sequentie van activiteiten.')

        perf_spectrum = {
            'list_activities': activities,
            'items': items,
            'points': [it['points'] for it in items],
        }

        self.render_neato(
            perf_spectrum,
            output_file,
            n_div=n_div,
            title=title,
            show_question_numbers=show_question_numbers,
            question_prefix=question_prefix,
        )
        return output_file

    def generate_svg_string(
        self,
        dataframe,
        activity_column,
        activities,
        relative_time=True,
        title=None,
        n_div=None,
        show_question_numbers=False,
        question_column=None,
        question_prefix='V',
    ):
        """
        Genereert het performance spectrum en retourneert de SVG string (svg_content, warning).
        """
        event_log, warning, detected_q_col = self._prepare_event_log(
            dataframe,
            activity_column,
            relative_time=relative_time,
            question_column=question_column,
        )
        if warning:
            return None, warning

        with tempfile.NamedTemporaryFile(suffix='.svg', delete=False) as tmp:
            output_path = tmp.name

        try:
            items = self._extract_spectrum_data(
                event_log,
                activities,
                question_column=detected_q_col,
            )
            if not items:
                return None, 'Visual niet gemaakt: geen datapunten gevonden voor deze sequentie van activiteiten.'

            perf_spectrum = {
                'list_activities': activities,
                'items': items,
                'points': [it['points'] for it in items],
            }

            self.render_neato(
                perf_spectrum,
                output_path,
                n_div=n_div,
                title=title,
                show_question_numbers=show_question_numbers,
                question_prefix=question_prefix,
            )
            with open(output_path, 'r', encoding='utf-8') as handle:
                return handle.read(), None
        except Exception as exc:
            return None, f'Visual niet gemaakt: {exc}'
        finally:
            with suppress(FileNotFoundError):
                os.remove(output_path)
