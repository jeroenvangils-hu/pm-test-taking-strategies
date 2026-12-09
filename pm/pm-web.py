import os
import tempfile
import uuid
from contextlib import suppress
from html import escape as html_escape

import matplotlib
matplotlib.use('Agg')

import pandas as pd
import pandas.io.sql as psql
import pm4py
import plotly.graph_objects as go
from dotenv import load_dotenv
from flask import Flask, abort, jsonify, render_template, request, send_file
from sqlalchemy import create_engine

import helpers
from charts.DottedChartGenerator import DottedChartGenerator
from charts.LineChartGenerator import LineChartGenerator
from charts.PMChartGenerator import PMChartGenerator
from charts.PerformanceSpectrumGenerator import PerformanceSpectrumGenerator
from charts.ProcessCubeGenerator import ProcessCubeGenerator

load_dotenv()

app = Flask(__name__)
DOWNLOAD_CACHE = {}
HEURISTICS_CACHE = {}
PERFORMANCE_DFG_CACHE = {}

# Standaard aggregatie voor performance DFG: "mean" (gemiddeld) of "sum" (som)
DEFAULT_PERFORMANCE_DFG_AGGREGATION = "mean"

FILTER_MODES = {"algemeen", "toets", "student"}
FILTER_ORDER = ["opleiding", "toets", "toetssize", "student", "toetsfase", "test_selection", "score_type", "score_groups"]


def _find_column(df, candidates):
    for column_name in candidates:
        if column_name in df.columns:
            return column_name
    return None


def _build_event_log(df, activity_column, relative_time=False, additional_columns=None):
    if activity_column not in df.columns:
        return None, f"Visual niet gemaakt: kolom '{activity_column}' ontbreekt.", None

    case_column = _find_column(df, ["resultaat_id", "resultaatid", "case:concept:name"])
    time_column = _find_column(df, ["tijdstip", "time:timestamp", "view_tijdstip", "answer_tijdstip"])

    if case_column is None or time_column is None:
        return None, "Visual niet gemaakt: kolommen resultaat_id en/of tijdstip ontbreken.", None

    cols_to_keep = [case_column, activity_column, time_column]
    if additional_columns:
        for c in additional_columns:
            if c in df.columns and c not in cols_to_keep:
                cols_to_keep.append(c)

    event_df = df[cols_to_keep].copy().dropna(subset=[case_column, activity_column, time_column])
    if event_df.empty:
        return None, "Visual niet gemaakt: geen bruikbare events na opschonen.", None

    event_df[activity_column] = event_df[activity_column].astype(str)
    event_df[time_column] = pd.to_datetime(event_df[time_column], errors="coerce")
    event_df = event_df.dropna(subset=[time_column])
    if event_df.empty:
        return None, "Visual niet gemaakt: tijdstip kan niet worden geparsed.", None

    if relative_time:
        elapsed_s = (event_df[time_column] - event_df.groupby(case_column)[time_column].transform("min")).dt.total_seconds()
        event_df[time_column] = pd.to_datetime("1970-01-01 00:00:00", utc=True) + pd.to_timedelta(elapsed_s, unit="s")

    pm_df = pm4py.format_dataframe(
        event_df,
        case_id=case_column,
        activity_key=activity_column,
        timestamp_key=time_column,
    )
    return pm4py.convert_to_event_log(pm_df), None, event_df


def _render_svg_with_writer(writer):
    with tempfile.NamedTemporaryFile(suffix=".svg", delete=False) as tmp:
        output_path = tmp.name

    try:
        writer(output_path)
        with open(output_path, "r", encoding="utf-8") as handle:
            return handle.read(), None
    except Exception as exc:
        return None, f"Visual niet gemaakt: {exc}"
    finally:
        with suppress(FileNotFoundError):
            os.remove(output_path)


def _render_html_with_writer(writer):
    with tempfile.NamedTemporaryFile(suffix=".html", delete=False, mode="w+", encoding="utf-8") as tmp:
        output_path = tmp.name

    try:
        writer(output_path)
        with open(output_path, "r", encoding="utf-8") as handle:
            return handle.read(), None
    except Exception as exc:
        return None, f"Visual niet gemaakt: {exc}"
    finally:
        with suppress(FileNotFoundError):
            os.remove(output_path)


def _normalize_tuple_data(data):
    """
    Converteert een tuple, lijst van tuples of dictionary met tuple keys/values
    naar een lijst van rijen (lijsten).
    """
    if data is None:
        return []

    rows = []
    if isinstance(data, dict):
        for k, v in data.items():
            row = []
            if isinstance(k, (tuple, list)):
                row.extend(list(k))
            else:
                row.append(k)

            if isinstance(v, (tuple, list)):
                row.extend(list(v))
            else:
                row.append(v)
            rows.append(row)
    elif isinstance(data, (list, tuple)):
        if isinstance(data, tuple) and not any(isinstance(x, (tuple, list, dict)) for x in data):
            rows.append(list(data))
        else:
            for item in data:
                if isinstance(item, (tuple, list)):
                    row = []
                    for sub in item:
                        if isinstance(sub, (tuple, list)):
                            row.extend(list(sub))
                        else:
                            row.append(sub)
                    rows.append(row)
                elif isinstance(item, dict):
                    rows.extend(_normalize_tuple_data(item))
                else:
                    rows.append([item])
    return rows


def _format_table_cell(val):
    if val is None or pd.isna(val):
        return ""
    if isinstance(val, float):
        if val.is_integer():
            return str(int(val))
        return f"{val:.2f}"
    return str(val)


def generate_tuple_table_html(tuple_data, headers=None, title=None):
    if not tuple_data:
        return None, "Visual niet gemaakt: geen gegevens voor tabel."

    def _writer(path):
        rows = _normalize_tuple_data(tuple_data)
        if not rows:
            raise ValueError("Geen tabelrijen beschikbaar om weer te geven.")

        col_count = max(len(r) for r in rows)
        actual_headers = list(headers) if headers else [f"Kolom {i + 1}" for i in range(col_count)]
        if len(actual_headers) < col_count:
            actual_headers.extend([f"Kolom {i + 1}" for i in range(len(actual_headers), col_count)])

        html_lines = []
        if title:
            html_lines.append(f"<h4 style='margin: 0 0 10px 0; color: var(--primary);'>{html_escape(str(title))}</h4>")

        html_lines.append("<div style='overflow-x: auto;'>")
        html_lines.append("<table class='data-table'>")
        html_lines.append("<thead><tr>")
        for h in actual_headers:
            html_lines.append(f"<th>{html_escape(str(h))}</th>")
        html_lines.append("</tr></thead>")
        html_lines.append("<tbody>")

        for row in rows:
            html_lines.append("<tr>")
            for val in row:
                formatted_val = _format_table_cell(val)
                html_lines.append(f"<td>{html_escape(str(formatted_val))}</td>")
            for _ in range(len(row), len(actual_headers)):
                html_lines.append("<td></td>")
            html_lines.append("</tr>")

        html_lines.append("</tbody></table></div>")

        table_content = "\n".join(html_lines)
        with open(path, "w", encoding="utf-8") as f:
            f.write(table_content)

    return _render_html_with_writer(_writer)


def generate_heuristics_svg(df, activity_column, dependency_threshold=0.8, min_penwidth=1.0, max_penwidth=4.5):
    event_log, warning, _ = _build_event_log(df, activity_column)
    if warning:
        return None, warning

    PMChartGenerator.ensure_graphviz_dot_available()

    def _writer(path):
        heuristics_net = pm4py.discover_heuristics_net(event_log, dependency_threshold=dependency_threshold)

        all_edges = []
        for node in heuristics_net.nodes.values():
            for target_node, edges in node.output_connections.items():
                for edge in edges:
                    all_edges.append(edge)

        if all_edges:
            max_val = max(e.repr_value for e in all_edges)
            min_val = min(e.repr_value for e in all_edges)
            for edge in all_edges:
                if max_val > min_val:
                    ratio = (edge.repr_value - min_val) / (max_val - min_val)
                else:
                    ratio = 1.0

                edge.pen_width = round(min_penwidth + (max_penwidth - min_penwidth) * ratio, 2)

        pm4py.save_vis_heuristics_net(heuristics_net, path, format="svg")

    return _render_svg_with_writer(_writer)


def generate_directly_follows_svg(df, activity_column):
    event_log, warning, _ = _build_event_log(df, activity_column)
    if warning:
        return None, warning

    PMChartGenerator.ensure_graphviz_dot_available()

    def _writer(path):
        dfg, start_activities, end_activities = pm4py.discover_dfg(event_log)
        pm4py.save_vis_dfg(dfg, start_activities, end_activities, path, format="svg")

    return _render_svg_with_writer(_writer)


def generate_performance_dfg_svg(df, activity_column, timestamp_column='time:timestamp', case_id_column='case:concept:name', aggregation_measure=DEFAULT_PERFORMANCE_DFG_AGGREGATION):
    event_log, warning, _ = _build_event_log(df, activity_column)
    if warning:
        return None, warning

    PMChartGenerator.ensure_graphviz_dot_available()

    def _writer(path):
        performance_dfg, start_activities, end_activities = pm4py.discover_performance_dfg(event_log, activity_key=activity_column, timestamp_key=timestamp_column, case_id_key=case_id_column)
        if str(aggregation_measure).lower() in ("sum", "som"):
            total_duration_dfg = { 
                edge: values["sum"]
                for edge, values in performance_dfg.items()
            }
            pm4py.save_vis_performance_dfg(total_duration_dfg, start_activities, end_activities, path)
        else:
            pm4py.save_vis_performance_dfg(performance_dfg, start_activities, end_activities, path, aggregation_measure="mean")

    return _render_svg_with_writer(_writer)

def generate_performance_spectrum_svg(
    df,
    activity_column,
    activities,
    relative_time=True,
    title=None,
    show_question_numbers=False,
    question_column="vraagnr",
    question_prefix="",
):
    generator = PerformanceSpectrumGenerator(report_name="Web Performance Spectrum")
    return generator.generate_svg_string(
        df,
        activity_column=activity_column,
        activities=activities,
        relative_time=relative_time,
        title=title,
        show_question_numbers=show_question_numbers,
        question_column=question_column,
        question_prefix=question_prefix,
    )

#def generate_temporal_profile(df, activity_column, start_timestamp_column=None, end_timestamp_column=None, title="Temporaal profiel"):
#    from pm4py.algo.discovery.temporal_profile import algorithm as temporal_profile_discovery

#    extra_cols = [c for c in [start_timestamp_column, end_timestamp_column] if c and c in df.columns]
#    event_log, warning, _ = _build_event_log(df, activity_column, additional_columns=extra_cols if extra_cols else None)
#    if warning:
#        return None, warning

#   parameters = {}
#    if start_timestamp_column:
#        parameters["start_timestamp_key"] = start_timestamp_column
#    if end_timestamp_column:
#        parameters["timestamp_key"] = end_timestamp_column

#    def _writer(path):
#        profile = temporal_profile_discovery.apply(event_log, parameters=parameters if parameters else None)
#        if not profile:
#            raise ValueError("Geen datapunten gevonden voor temporaal profiel.")

#        generator = ProcessCubeGenerator(report_name=title)
#        generator.generate_temporal_profile_heatmap(
#            profile,
#            output_path=path,
#            title=title,
#            x_label=f"Naar {activity_column}",
#            y_label=f"Van {activity_column}",
#        )
#    return _render_svg_with_writer(_writer)

def generate_event_frequency_heatmap(df, x_col="score_group_rel", y_col=None, x_col_title="Relatieve scoregroep", y_col_title=None, percentage_mode="all", title=None, y_order=None):
    if df is None or df.empty:
        return None, "Visual niet gemaakt: geen data voor event frequency heatmap."

    def _writer(path):
        generator = ProcessCubeGenerator(report_name=title or "Event Frequency Heatmap")
        generator.generate_event_frequency_heatmap(
            dataframe=df,
            x_col=x_col,
            y_col=y_col,
            x_col_title=x_col_title,
            y_col_title=y_col_title,
            percentage_mode=percentage_mode,
            title=title,
            output_path=path,
            y_order=y_order,
        )

    return _render_svg_with_writer(_writer)

#def generate_process_cube_heatmap(df, x_col="score_group_rel", y_col=None, agg_col="@@sojourn_time", title=None, parameters=None):
#    if df is None or df.empty:
#        return None, "Visual niet gemaakt: geen data voor event frequency heatmap."

#    def _writer(path):
#        generator = ProcessCubeGenerator(report_name=title or "Process Cube Heatmap")
#        feature_table = generator.build_feature_table(event_log)
#        generator.generate_process_cube(feature_table, x_col, y_col, agg_col, parameters)

#    return _render_svg_with_writer(_writer)


def generate_timemanagement_dotted_chart_html(df, title=None):
    required = {"tijdstip", "kandidaat_id", "actie"}
    if not required.issubset(df.columns):
        return None, "Visual niet gemaakt: vereiste kolommen ontbreken voor dotted chart."

    if df.empty:
        return None, "Visual niet gemaakt: geen data voor strategy_timemanagement."

    generator = DottedChartGenerator(report_name="Web Tijdmanagement")
    try:
        chart_html = generator.generate_interactive_html(
            df,
            attributes=["tijdstip", "kandidaat_id", "actie"],
            title=title,
            use_relative_time=True,
            div_id=f"timemanagement-dotted-{uuid.uuid4().hex}",
            y_axis_title="Student",
            x_axis_title="Tijdstip",
        )
        return chart_html, None
    except Exception as exc:
        return None, f"Visual niet gemaakt: interactieve dotted chart fout ({exc})."

# duration bar chart of responsetime per x-column value
def generate_x_duration_chart_html(df, xcol=None, xcol_title="X-as", title=None):
    if not xcol:
        return None, "Visual niet gemaakt: x-as kolom niet opgegeven."

    required = {xcol, "kandidaat_id","tijd_op_vraag_seconden"}
    if not required.issubset(df.columns):
        return None, "Visual niet gemaakt: vereiste kolommen ontbreken voor fase duration graph."

    if df.empty:
        return None, "Visual niet gemaakt: geen data voor fase duration graph."

    work_df = df[[xcol,  "kandidaat_id", "tijd_op_vraag_seconden"]].copy()

    # Dedupliceer om dubbele rijen te voorkomen
    dedup_subset = [c for c in [xcol, "kandidaat_id"] if c in work_df.columns]
    if len(dedup_subset) == 2:
        work_df = work_df.drop_duplicates(subset=dedup_subset)

    work_df = work_df.dropna(subset=[xcol, "kandidaat_id", "tijd_op_vraag_seconden"])
    if work_df.empty:
        return None, "Visual niet gemaakt: geen geldige duurwaarden beschikbaar."

    # Som van responstijd per toetsfase berekenen
    x_df = (
        work_df.groupby([xcol, "kandidaat_id"])["tijd_op_vraag_seconden"]
        .sum()
        .reset_index()
        .sort_values(xcol)
    )

    if x_df.empty:
        return None, "Visual niet gemaakt: geen geldige duurwaarden per x-column waarde beschikbaar."

    def _format_x_label(val):
        if pd.isna(val):
            return ""
        try:
            f_val = float(val)
            if f_val.is_integer():
                return f"{int(f_val)}"
            return f"{f_val}"
        except (ValueError, TypeError):
            return f"{xcol_title} {val}"

    x_df["x_label"] = x_df[xcol].apply(_format_x_label)
    x_df["duration_minutes"] = x_df["tijd_op_vraag_seconden"] / 60.0
    #x_df["duration_hover"] = x_df["tijd_op_vraag_seconden"].apply(_format_elapsed_hhmmss)

    fig = go.Figure(
        go.Bar(
            x=x_df["x_label"],
            y=x_df["duration_minutes"],
            marker={"color": "#1f77b4"},
            customdata=x_df[["tijd_op_vraag_seconden", "kandidaat_id"]],
            hovertemplate=f"{xcol_title}: %{{x}}<br>Student: %{{customdata[1]}}<br>Totale responstijd: %{{y:.0f}} minuten (%{{customdata[0]}} sec.)<extra></extra>",
        )
    )

    total_duration = x_df.groupby([xcol])["duration_minutes"].sum()
    max_duration = float(total_duration.max()) if not x_df.empty else 0.0
    y_max = max_duration

    fig.update_layout(
        title=title,
        xaxis_title=xcol_title,
        yaxis_title="totale duur (minuten)",
        yaxis={"range": [0, y_max * 1.08] if y_max > 0 else None},
        xaxis={"type": "category", "categoryorder": "array", "categoryarray": x_df["x_label"].tolist()},
        height=480,
        width=920,
        paper_bgcolor="white",
        plot_bgcolor="white",
        margin={"l": 60, "r": 30, "t": 60, "b": 80},
    )

    chart_html = fig.to_html(
        full_html=False,
        include_plotlyjs=False,
        div_id=f"x-duration-{uuid.uuid4().hex}",
        config={"displaylogo": False},
    )
    return chart_html, None

def generate_case_duration_chart_html(df, title=None):
    required = {"resultaat_id", "kandidaat_id", "tijdstip"}
    if not required.issubset(df.columns):
        return None, "Visual niet gemaakt: vereiste kolommen ontbreken voor case duration graph."

    if df.empty:
        return None, "Visual niet gemaakt: geen data voor case duration graph."

    # Bereken de duur per case (resultaat_id + kandidaat_id) in seconden
    work_df = df[["resultaat_id", "kandidaat_id", "tijdstip"]].copy()
    work_df["tijdstip"] = pd.to_datetime(work_df["tijdstip"], errors="coerce")
    work_df = work_df.dropna(subset=["tijdstip"])
    if work_df.empty:
        return None, "Visual niet gemaakt: tijdstip kan niet worden geparsed."
    # Groepeer max en min tijdstip per case en bereken de duur in seconden
    durations = (
        work_df.groupby(["resultaat_id", "kandidaat_id"])["tijdstip"]
        .agg(lambda s: (s.max() - s.min()).total_seconds())
        .reset_index(name="duration_seconds")
        .sort_values("duration_seconds")
    )

    if durations.empty:
        return None, "Visual niet gemaakt: geen case-duraties beschikbaar."

    durations["case_label"] = durations["kandidaat_id"].astype(str)
    durations["duration_hover"] = durations["duration_seconds"].apply(
        lambda seconds: f"{int(seconds // 3600):02d}:{int((seconds % 3600) // 60):02d}:{int(seconds % 60):02d}"
    )
    durations["duration_minutes"] = durations["duration_seconds"] / 60.0

    fig = go.Figure(
        go.Bar(
            x=durations["case_label"],
            y=durations["duration_minutes"],
            marker={"color": "#1f77b4"},
            customdata=durations[["resultaat_id", "duration_hover"]],
            hovertemplate="Student: %{x}<br>Resultaat Id: %{customdata[0]}<br>Duur: %{customdata[1]}<extra></extra>",
        )
    )

    max_duration = float(durations["duration_minutes"].max()) if not durations.empty else 0.0
    y_max = max_duration

    if "toetstijd" in df.columns:
        valid_toetstijden = pd.to_numeric(df["toetstijd"].dropna(), errors="coerce").dropna()
        if not valid_toetstijden.empty:
            toetstijd_val = float(valid_toetstijden.iloc[0])
            if toetstijd_val > 0:
                y_max = max(y_max, toetstijd_val)
                toetstijd_label = int(toetstijd_val) if toetstijd_val.is_integer() else toetstijd_val
                fig.add_hline(
                    y=toetstijd_val,
                    line_width=3,
                    line_color="red",
                    annotation_text=f"Toetstijd ({toetstijd_label} min)",
                    annotation_position="top left",
                    annotation_font_color="red",
                )

    fig.update_layout(
        title=title,
        xaxis_title="Student",
        yaxis_title="Duur (minuten)",
        yaxis={"range": [0, y_max * 1.08] if y_max > 0 else None},
        xaxis={"type": "category", "categoryorder": "array", "categoryarray": durations["case_label"].tolist()},
        height=480,
        width=920,
        paper_bgcolor="white",
        plot_bgcolor="white",
        margin={"l": 60, "r": 30, "t": 60, "b": 80},
    )

    chart_html = fig.to_html(
        full_html=False,
        include_plotlyjs=False,
        div_id=f"case-duration-{uuid.uuid4().hex}",
        config={"displaylogo": False},
    )
    return chart_html, None


def get_engine():
    user = os.getenv("DB_USER")
    password = os.getenv("DB_PASSWORD")
    host = os.getenv("DB_HOST")
    port = os.getenv("DB_PORT")
    dbname = os.getenv("DB_NAME")

    if not all([user, password, host, port, dbname]):
        raise RuntimeError("Database environment variabelen ontbreken (DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD).")

    return create_engine(f"postgresql+psycopg2://{user}:{password}@{host}:{port}/{dbname}")


def query_df(engine, query, params=None):
    return psql.read_sql_query(query, engine, params=params or {})


def get_filter_options(engine):
    opleiding_rows = query_df(
        engine,
        """
        SELECT o.id::text AS value, o.naam AS label, COUNT(t.id) AS rec_count
        FROM opleiding o
        LEFT JOIN toets t ON t.opleiding_id = o.id
        GROUP BY o.id, o.naam
        ORDER BY o.id
        """,
    ).to_dict("records")

    toets_rows = query_df(
        engine,
        """
        SELECT t.id::text AS value, t.naam AS label, t.opleiding_id::text AS opleiding_id,
               COUNT(DISTINCT a.kandidaat_id) AS rec_count
        FROM toets t
        LEFT JOIN afnamelog_enriched a ON a.toets_id = t.id
        GROUP BY t.id, t.naam, t.opleiding_id
        ORDER BY t.naam, t.id
        """,
    ).to_dict("records")

    size_rows = query_df(
        engine,
        """
        SELECT DISTINCT toetssize AS value
        FROM afnamelog_enriched
        WHERE toetssize IS NOT NULL
        ORDER BY 1
        """,
    )["value"].astype(str).tolist()

    student_rows = query_df(
        engine,
        """
        SELECT a.toets_id::text AS toets_id, a.kandidaat_id::text AS student
        FROM afnamelog_enriched a
        GROUP BY a.toets_id, a.kandidaat_id
        ORDER BY 1, 2
        """,
    ).to_dict("records")

    toetsen_per_opleiding = {}
    for row in toets_rows:
        opleiding_id = row["opleiding_id"]
        formatted_label = f"{row['label']} (id:{row['value']}, #:{row['rec_count']})"
        toetsen_per_opleiding.setdefault(opleiding_id, []).append({
            "value": row["value"],
            "label": formatted_label,
            "raw_label": row["label"],
            "count": row["rec_count"]
        })

    studenten_per_toets = {}
    for row in student_rows:
        toets_id = row["toets_id"]
        formatted_label = row['student']
        studenten_per_toets.setdefault(toets_id, []).append({
            "value": row["student"],
            "label": formatted_label,
            "count": 0
        })

    options = {
        "opleiding": [
            {
                "value": row["value"],
                "label": f"{row['label']} (id:{row['value']}, #:{row['rec_count']})",
                "raw_label": row["label"],
                "count": row["rec_count"]
            }
            for row in opleiding_rows
        ],
        "toets": [
            {
                "value": row["value"],
                "label": f"{row['label']} (id:{row['value']}, #:{row['rec_count']})",
                "raw_label": row["label"],
                "count": row["rec_count"]
            }
            for row in toets_rows
        ],
        "toetssize": size_rows,
        "toetsfase": [1, 2, 3, 4, 5],
        "student": [
            {
                "value": row["student"],
                "label": f"{row['student']} (id:{row['student']})",
                "count": 0
            }
            for row in student_rows
        ],
        "toetsen_per_opleiding": toetsen_per_opleiding,
        "studenten_per_toets": studenten_per_toets,
    }
    return options


def parse_filter_mode(form):
    selected_mode = (form.get("filter_mode") or "algemeen").strip().lower()
    if selected_mode not in FILTER_MODES:
        return "algemeen"
    return selected_mode


def validate_filter_mode(filter_mode, filters):
    errors = []
    if filter_mode == "toets":
        if not filters.get("toets"):
            errors.append("Selecteer een toets voor filtermodus 'toets'.")
    if filter_mode == "student":
        if not filters.get("toets"):
            errors.append("Selecteer een toets voor filtermodus 'student'.")
        if not filters.get("student"):
            errors.append("Selecteer een student voor filtermodus 'student'.")
    return errors


def get_filter_fields_for_mode(filter_mode):
    common = {"test_selection", "score_type", "score_groups"}
    if filter_mode == "algemeen":
        return {"opleiding", "toetssize", "toetsfase"}.union(common)
    if filter_mode == "toets":
        return {"opleiding", "toets", "toetsfase"}.union(common)
    if filter_mode == "student":
        return {"opleiding", "toets", "student", "toetsfase"}.union(common)
    return set()


def apply_mode_to_filters(filter_mode, filters):
    active_fields = get_filter_fields_for_mode(filter_mode)
    normalized = dict(filters)
    for key in FILTER_ORDER:
        if key not in active_fields:
            normalized[key] = None
    return normalized


def parse_filters(form):
    test_selection = (form.get("test_selection") or "all").strip()
    if test_selection not in ("all", "all_valid"):
        test_selection = "all"
    score_type = (form.get("score_type") or "score_group_rel").strip()
    if score_type not in ("score_group_rel", "score_group"):
        score_type = "score_group_rel"

    all_possible = ["A", "B", "C", "D", "E"] if score_type == "score_group_rel" else ["A", "B", "C", "D"]

    if hasattr(form, "getlist"):
        raw_groups = form.getlist("score_groups")
        if not raw_groups and "score_groups" in form:
            val = form.get("score_groups")
            if isinstance(val, list):
                raw_groups = val
            elif isinstance(val, str) and val:
                raw_groups = [s.strip() for s in val.split(",") if s.strip()]
    elif isinstance(form.get("score_groups"), list):
        raw_groups = form.get("score_groups")
    elif isinstance(form.get("score_groups"), str) and form.get("score_groups"):
        raw_groups = [s.strip() for s in form.get("score_groups").split(",") if s.strip()]
    else:
        raw_groups = None

    if raw_groups is None:
        score_groups = list(all_possible)
    else:
        score_groups = [g for g in raw_groups if g in all_possible]

    filters = {
        "opleiding": (form.get("opleiding") or "").strip() if isinstance(form.get("opleiding"), str) else (str(form.get("opleiding")) if form.get("opleiding") is not None else ""),
        "toets": (form.get("toets") or "").strip() if isinstance(form.get("toets"), str) else (str(form.get("toets")) if form.get("toets") is not None else ""),
        "toetssize": (form.get("toetssize") or "").strip() if isinstance(form.get("toetssize"), str) else (str(form.get("toetssize")) if form.get("toetssize") is not None else ""),
        "student": (form.get("student") or "").strip() if isinstance(form.get("student"), str) else (str(form.get("student")) if form.get("student") is not None else ""),
        "toetsfase": (form.get("toetsfase") or "").strip() if isinstance(form.get("toetsfase"), str) else (str(form.get("toetsfase")) if form.get("toetsfase") is not None else ""),
        "test_selection": test_selection,
        "score_type": score_type,
        "score_groups": score_groups,
    }

    for key in ["opleiding", "toets", "toetssize", "student", "toetsfase"]:
        if filters[key] == "":
            filters[key] = None

    return filters


def _apply_score_group_filter(where_parts, params, filters, table_alias=None):
    test_selection = filters.get("test_selection") or "all"
    if test_selection not in ("all", "all_valid"):
        test_selection = "all"

    if test_selection == "all_valid":
        where_parts.append(f"{table_alias}.valid_for_score_groups = True" if table_alias else f"valid_for_score_groups = True")

    score_type = filters.get("score_type") or "score_group_rel"
    if score_type not in ("score_group_rel", "score_group"):
        score_type = "score_group_rel"

    all_possible = ["A", "B", "C", "D", "E"] if score_type == "score_group_rel" else ["A", "B", "C", "D"]
    score_groups = filters.get("score_groups")

    if score_groups is None:
        return

    selected_valid = [g for g in score_groups if g in all_possible]
    # Als alle checkboxen aan staan, de selectie overslaan
    if len(selected_valid) >= len(all_possible):
        return

    col_name = f"{table_alias}.{score_type}" if table_alias else score_type
    if len(selected_valid) == 0:
        where_parts.append("1 = 0")
    elif len(selected_valid) == 1:
        where_parts.append(f"{col_name} = %(score_group_val)s")
        params["score_group_val"] = selected_valid[0]
    else:
        where_parts.append(f"{col_name} IN %(score_groups_vals)s")
        params["score_groups_vals"] = tuple(selected_valid)


def build_strategy_query(source_table, filters, filter_mode="algemeen"):
    filters = apply_mode_to_filters(filter_mode, filters)

    joins = []
    where_parts = []
    params = {}

    if filters.get("opleiding"):
        joins.append("INNER JOIN toets t ON t.id = s.toets_id")
        where_parts.append("t.opleiding_id = %(opleiding_id)s")
        params["opleiding_id"] = int(filters["opleiding"])

    if filters.get("toets"):
        where_parts.append("s.toets_id = %(toets_id)s")
        params["toets_id"] = int(filters["toets"])

    if filters.get("toetssize"):
        where_parts.append("s.toetssize = %(toetssize)s")
        params["toetssize"] = filters["toetssize"]

    if filters.get("student"):
        where_parts.append("s.kandidaat_id = %(kandidaat_id)s")
        params["kandidaat_id"] = int(filters["student"])

    if filters.get("toetsfase"):
        where_parts.append("s.toets_fase = %(toetsfase)s")
        params["toetsfase"] = int(filters["toetsfase"])

    _apply_score_group_filter(where_parts, params, filters, table_alias="s")

    sql = f"SELECT s.* FROM {source_table} s"
    if joins:
        sql += "\n" + "\n".join(joins)
    if where_parts:
        sql += "\nWHERE " + " AND ".join(where_parts)
    sql += "\nORDER BY s.resultaat_id, s.event_nr"

    return sql, params


def build_timemanagement_query(filters, filter_mode="algemeen"):
    filters = apply_mode_to_filters(filter_mode, filters)

    params = {
        "toets_id": int(filters["toets"]) if filters.get("toets") else None,
        "kandidaat_id": int(filters["student"]) if filters.get("student") else None,
    }
    where_parts = []
    if filters.get("toetsfase"):
        where_parts.append("toets_fase = %(toetsfase)s")
        params["toetsfase"] = int(filters["toetsfase"])

    _apply_score_group_filter(where_parts, params, filters, table_alias=None)

    where_sql = f"\nWHERE {' AND '.join(where_parts)}" if where_parts else ""
    # strategy_timemanagement is een SQL-functie (i.p.v. view) zodat toets_id/kandidaat_id
    # al vroeg gefilterd worden, voordat de venster-/aggregatieberekeningen draaien.
    sql = f"SELECT * FROM strategy_timemanagement(%(toets_id)s, %(kandidaat_id)s){where_sql}\nORDER BY kandidaat_id, resultaat_id, event_nr"
    return sql, params


def _build_filter_filename_suffix(filters):
    if not filters:
        return ""
    parts = []
    for key in ["opleiding", "toets", "toetssize", "student", "toetsfase"]:
        val = filters.get(key)
        if val is not None and str(val).strip() != "":
            parts.append(str(val).strip())

    test_selection = filters.get("test_selection") or "all"
    score_type = filters.get("score_type") or "score_group_rel"
    score_groups = filters.get("score_groups")
    all_possible = ["A", "B", "C", "D", "E"] if score_type == "score_group_rel" else ["A", "B", "C", "D"]
    if score_groups is not None and set(score_groups) != set(all_possible):
        parts.append(f"{test_selection}_{score_type}_{''.join(sorted(score_groups))}")

    if not parts:
        return ""
    return "-" + "-".join(parts)


def register_csv_download(dataframe, strategy_key, filters=None):
    token = uuid.uuid4().hex
    suffix = _build_filter_filename_suffix(filters)
    filename = f"{strategy_key}{suffix}_result.csv"

    with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tmp:
        csv_path = tmp.name

    export_df = helpers.format_dataframe_for_csv_export(dataframe)
    export_df.to_csv(csv_path, sep=";", decimal=",", index=False, encoding="utf-8")
    DOWNLOAD_CACHE[token] = {"path": csv_path, "filename": filename}
    return token, filename


def register_heuristics_source(dataframe, activity_column, title, threshold=0.8):
    token = uuid.uuid4().hex
    HEURISTICS_CACHE[token] = {
        "dataframe": dataframe.copy(),
        "activity_column": activity_column,
        "title": title,
        "threshold": float(threshold),
    }
    return {
        "title": title,
        "type": "heuristics",
        "token": token,
        "threshold": float(threshold),
    }


def register_performance_dfg_source(
    dataframe,
    activity_column,
    title,
    timestamp_column="time:timestamp",
    case_id_column="case:concept:name",
    aggregation=DEFAULT_PERFORMANCE_DFG_AGGREGATION,
    rapid_nt10=None,
    rapid_3s=None,
):
    token = uuid.uuid4().hex
    norm_agg = "sum" if str(aggregation).lower() in ("sum", "som") else "mean"
    PERFORMANCE_DFG_CACHE[token] = {
        "dataframe": dataframe.copy(),
        "activity_column": activity_column,
        "title": title,
        "timestamp_column": timestamp_column,
        "case_id_column": case_id_column,
        "aggregation": norm_agg,
    }

    svg, warning = generate_performance_dfg_svg(
        dataframe,
        activity_column,
        timestamp_column=timestamp_column,
        case_id_column=case_id_column,
        aggregation_measure=norm_agg,
    )

    visual = {
        "title": title,
        "type": "performance_dfg",
        "token": token,
        "aggregation": norm_agg,
        "content": svg,
    }
    if rapid_nt10 is not None:
        visual["rapid_nt10"] = rapid_nt10
    if rapid_3s is not None:
        visual["rapid_3s"] = rapid_3s

    return visual, warning


def generate_sequencing_answer_linechart_html(df, title=None):
    required = {"tijdstip", "vraagnr", "kandidaat_id"}
    if not required.issubset(df.columns):
        return None, "Visual niet gemaakt: vereiste kolommen ontbreken voor linechart."

    if df.empty:
        return None, "Visual niet gemaakt: geen data voor strategy_sequencing_answer."

    generator = LineChartGenerator(report_name="Web Sequencing Answer")
    try:
        chart_html = generator.generate_interactive_html(
            df,
            attributes=["tijdstip", "vraagnr", "kandidaat_id"],
            title=title,
            use_sequence_blocks=False,
            sequence_block_size=1,
            use_relative_time=True,
            div_id=f"sequencing-line-{uuid.uuid4().hex}",
        )
        return chart_html, None
    except Exception as exc:
        return None, f"Visual niet gemaakt: interactieve linechart fout ({exc})."


@app.route("/download/<token>", methods=["GET"])
def download_result(token):
    item = DOWNLOAD_CACHE.get(token)
    if item is None:
        abort(404)

    return send_file(
        item["path"],
        as_attachment=True,
        download_name=item["filename"],
        mimetype="text/csv",
    )


@app.route("/heuristics-svg/<token>", methods=["POST"])
def refresh_heuristics_svg(token):
    item = HEURISTICS_CACHE.get(token)
    if item is None:
        abort(404)

    payload = request.get_json(silent=True) or {}
    threshold = payload.get("dependency_threshold", item.get("threshold", 0.8))

    try:
        threshold = float(threshold)
    except (TypeError, ValueError):
        threshold = float(item.get("threshold", 0.8))

    threshold = max(0.0, min(1.0, threshold))

    svg, warning = generate_heuristics_svg(
        item["dataframe"],
        item["activity_column"],
        dependency_threshold=threshold,
    )
    return jsonify(
        {
            "svg": svg,
            "warning": warning,
            "dependency_threshold": threshold,
            "title": item.get("title"),
        }
    )


@app.route("/performance-dfg-svg/<token>", methods=["POST"])
def refresh_performance_dfg_svg(token):
    item = PERFORMANCE_DFG_CACHE.get(token)
    if item is None:
        abort(404)

    payload = request.get_json(silent=True) or {}
    aggregation = payload.get("aggregation", item.get("aggregation", DEFAULT_PERFORMANCE_DFG_AGGREGATION))
    norm_agg = "sum" if str(aggregation).lower() in ("sum", "som") else "mean"
    item["aggregation"] = norm_agg

    svg, warning = generate_performance_dfg_svg(
        item["dataframe"],
        item["activity_column"],
        timestamp_column=item.get("timestamp_column", "time:timestamp"),
        case_id_column=item.get("case_id_column", "case:concept:name"),
        aggregation_measure=norm_agg,
    )
    return jsonify(
        {
            "svg": svg,
            "warning": warning,
            "aggregation": norm_agg,
            "title": item.get("title"),
        }
    )


def get_strategy_result(engine, strategy_key, filters, filter_mode):
    # in student mode, no threshold in heuristics
    heuristics_default_threshold = 0.0 if filter_mode == "student" else 0.8

    if strategy_key == "algemeen":
        return {
            "key": "algemeen",
            "title": "Algemeen",
            "source": "nog in te vullen",
            "count": 0,
            "download_token": None,
            "queries": [],
            "visuals": [],
            "visual_warnings": ["nog in te vullen"],
        }

    if strategy_key == "raw_log":
        raw_sql, raw_params = build_strategy_query("afnamelog_enriched", filters, filter_mode=filter_mode)
        raw_df = query_df(engine, raw_sql, raw_params)

        raw_token, _ = register_csv_download(raw_df, "raw_log", filters=filters)
        raw_visuals = []
        raw_warnings = []

        if filter_mode == "student":
            raw_svg, raw_warning = generate_directly_follows_svg(raw_df, "actie")
            raw_title = "Afnamelog student"
        else:
            raw_svg, raw_warning = None, None
            raw_title = "Afnamelog"

        if raw_svg:
            raw_visuals.append({"title": raw_title, "type": "svg", "content": raw_svg})
        if filter_mode == "toets" or filter_mode == "algemeen":
            raw_visuals.append(
                register_heuristics_source(
                    raw_df,
                    "actie",
                    raw_title,
                    threshold=heuristics_default_threshold,
                )
            )
        if raw_warning:
            raw_warnings.append(raw_warning)

        #if filter_mode == "student":
        #    table_data, table_data_warning = generate_tuple_table_html(list(raw_df.itertuples(index=False, name=None)), headers=raw_df.columns.tolist())
        #    if table_data:
        #        raw_visuals.append({"title": "Toetsstatistieken", "type": "html", "content": table_data})
        #    if table_data_warning:
        #         raw_visuals.append(table_data_warning)

        return {
            "key": "raw_log",
            "title": "Raw log",
            "source": "afnamelog_enriched",
            "count": len(raw_df),
            "download_token": raw_token,
            "queries": [{"source": "afnamelog_enriched", "sql": raw_sql, "params": raw_params}],
            "visuals": raw_visuals,
            "visual_warnings": raw_warnings,
        }

    if strategy_key == "review":
        review_sql, review_params = build_strategy_query("strategy_review_answer", filters, filter_mode=filter_mode)
        review_df = query_df(engine, review_sql, review_params)

        review_token, _ = register_csv_download(review_df, "strategy_review_answer", filters=filters)
        review_visuals = []
        review_warnings = []

        if filter_mode == "student":
            dfg_vraagnr_svg, dfg_vraagnr_warning = generate_directly_follows_svg(review_df, "vraag_toestand_with_vraagnr")
            if dfg_vraagnr_svg:
                review_visuals.append({"title": "Reviewstrategie per student met vraagnummer", "type": "svg", "content": dfg_vraagnr_svg})
            if dfg_vraagnr_warning:
                review_warnings.append(dfg_vraagnr_warning)

            dfg_algemeen_svg, dfg_algemeen_warning = generate_directly_follows_svg(review_df, "vraag_toestand")
            if dfg_algemeen_svg:
                review_visuals.append({"title": "Reviewstrategie per student", "type": "svg", "content": dfg_algemeen_svg})
            if dfg_algemeen_warning:
                review_warnings.append(dfg_algemeen_warning)
        else:
            if filter_mode == "toets":
                title = "Reviewstrategie per toets"
            else:
                title = "Reviewstrategie"
            review_visuals.append(
                register_heuristics_source(review_df, "vraag_toestand",title,threshold=heuristics_default_threshold,)
            )

            score_type = filters.get("score_type") or "score_group_rel"
            score_title = "Relatieve scoregroep" if score_type == "score_group_rel" else "Absolute scoregroep"
            heatmap_svg, heatmap_warning = generate_event_frequency_heatmap(
                df=review_df,
                x_col=score_type,
                y_col="vraag_toestand",
                x_col_title=score_title,
                y_col_title="Event in reviewstrategie",
                percentage_mode="all",
                y_order=["VIEW", "ANSWER", "REVIEW"],
            )
            if heatmap_svg:
                review_visuals.append({"title": "Event Frequentie Heatmap", "type": "svg", "content": heatmap_svg})
            if heatmap_warning:
                review_warnings.append(heatmap_warning)

        return {
            "key": "review",
            "title": "Reviewstrategie",
            "source": "strategy_review_answer",
            "count": len(review_df),
            "download_token": review_token,
            "queries": [{"source": "strategy_review_answer", "sql": review_sql, "params": review_params}],
            "visuals": review_visuals,
            "visual_warnings": review_warnings,
        }

    if strategy_key == "sequencing":
        sequencing_variants = []
        variant_specs = [
            ("answer", "Answer", "strategy_sequencing_answer"),
            ("view", "View", "strategy_sequencing_view"),
        ]

        for variant_key, variant_label, source_table in variant_specs:
            variant_sql, variant_params = build_strategy_query(source_table, filters, filter_mode=filter_mode)
            variant_df = query_df(engine, variant_sql, variant_params)

            variant_token, _ = register_csv_download(variant_df, source_table, filters=filters)
            variant_visuals = []
            variant_warnings = []

            if filter_mode == "student":
                variant_dfg_svg, variant_dfg_warning = generate_directly_follows_svg(variant_df, "vraagnr")
                if variant_dfg_svg:
                    variant_visuals.append({"title": "Aanpassen vraagvolgorde met vraagnummer", "type": "svg", "content": variant_dfg_svg})
                if variant_dfg_warning:
                    variant_warnings.append(variant_dfg_warning)

                variant_algemeen_svg, variant_algemeen_warning = generate_directly_follows_svg(variant_df, "skip_toestand")
                if variant_algemeen_svg:
                    variant_visuals.append({"title": "Aanpassen vraagvolgorde", "type": "svg", "content": variant_algemeen_svg})
                if variant_algemeen_warning:
                    variant_warnings.append(variant_algemeen_warning)

            if filter_mode == "toets" or filter_mode == "student":
                variant_line_html, variant_line_warning = generate_sequencing_answer_linechart_html(variant_df)

                if variant_line_html:
                    variant_visuals.append({"title": f"Aanpassen vraagvolgorde {variant_label} (vraagnr)", "type": "html", "content": variant_line_html})
                if variant_line_warning:
                    variant_warnings.append(variant_line_warning)

            if filter_mode == "toets" or filter_mode == "algemeen":
                if filter_mode == "toets":
                    title = "Aanpassen vraagvolgorde per toets"
                else:
                    title = "Aanpassen vraagvolgorde"
                variant_visuals.append(
                    register_heuristics_source(
                        variant_df,
                        "skip_toestand",
                        title,
                        threshold=heuristics_default_threshold,
                    )
                )

                score_type = filters.get("score_type") or "score_group_rel"
                score_title = "Relatieve scoregroep" if score_type == "score_group_rel" else "Absolute scoregroep"
                heatmap_svg, heatmap_warning = generate_event_frequency_heatmap(
                    df=variant_df,
                    x_col=score_type,
                    y_col="skip_toestand",
                    x_col_title=score_title,
                    y_col_title="Event in aanpassen vraagvolgorde",
                    percentage_mode="all",
                    y_order=["FIRST", "NEXT", "SAME", "SKIP_FORWARD","SKIP_BACK"]
                )
                if heatmap_svg:
                    variant_visuals.append({"title": "Event Frequentie Heatmap per scoregroep", "type": "svg", "content": heatmap_svg})
                if heatmap_warning:
                    variant_visuals.append(heatmap_warning)


            sequencing_variants.append(
                {
                    "key": variant_key,
                    "label": variant_label,
                    "source": source_table,
                    "count": len(variant_df),
                    "download_token": variant_token,
                    "queries": [{"source": source_table, "sql": variant_sql, "params": variant_params}],
                    "visuals": variant_visuals,
                    "visual_warnings": variant_warnings,
                }
            )

        total_records = sum(variant["count"] for variant in sequencing_variants)
        return {
            "key": "sequencing",
            "title": "Sequencing",
            "source": "strategy_sequencing_answer / strategy_sequencing_view",
            "count": total_records,
            "download_token": None,
            "queries": [],
            "visuals": [],
            "visual_warnings": [],
            "sequence_variants": sequencing_variants,
        }

    if strategy_key == "timemanagement":
        tm_sql, tm_params = build_timemanagement_query(filters, filter_mode=filter_mode)
        tm_df = query_df(engine, tm_sql, tm_params)

        tm_token, _ = register_csv_download(tm_df, "strategy_timemanagement", filters=filters)
        tm_visuals = []
        tm_warnings = []

        if filter_mode == "student" or filter_mode == "toets":
            dotted_html, dotted_warning = generate_timemanagement_dotted_chart_html(
                tm_df,
            )
            if dotted_html:
                tm_visuals.append({"title": "Tijdmanagement (relatieve tijd per student)", "type": "html", "content": dotted_html})
            if dotted_warning:
                tm_warnings.append(dotted_warning)

        if filter_mode == "student" or filter_mode == "toets":
            # statistics table
            perc_used = tm_df['percentage_benutte_tijd'].mean() if 'percentage_benutte_tijd' in tm_df.columns else None
            if perc_used is not None:
                data = [('Benutting toetstijd (tijd tussen starten en beëindigen toets in % gemiddeld)', f'{perc_used:.2f}%')]
                table_data, table_data_warning = generate_tuple_table_html(data, headers=["Statistiek", "Waarde"])
                if table_data:
                    tm_visuals.append({"title": "Toetsstatistieken", "type": "html", "content": table_data})
                if table_data_warning:
                    tm_warnings.append(table_data_warning)

            # case duration bar chart
            duration_html, duration_warning = generate_case_duration_chart_html(tm_df)
            if duration_html:
                tm_visuals.append({"title": "Doorlooptijd per student", "type": "html", "content": duration_html})
            if duration_warning:
                tm_warnings.append(duration_warning)
            # vraagnummer duration bar chart
            phase_html, phase_warning = generate_x_duration_chart_html(tm_df, xcol="vraagnr", xcol_title="Vraagnummer")
            if phase_html:
                tm_visuals.append({"title": "Responstijd per vraag", "type": "html", "content": phase_html})
            if phase_warning:
                tm_warnings.append(phase_warning)

        if filter_mode == "student":
            # performance dfg with vraagnr
            performance_visual, performance_warning = register_performance_dfg_source(
                tm_df,
                "vraag_toestand_with_vraagnr",
                "Doorlooptijd per vraag",
                aggregation="mean",  # default instelling: "mean" ('gemiddeld') of "sum" ('som')
                rapid_nt10=helpers.extract_rapid_vraagnrs(tm_df, "is_rapid_nt10"),
                rapid_3s=helpers.extract_rapid_vraagnrs(tm_df, "is_rapid_3s"),
            )
            if performance_visual.get("content"):
                tm_visuals.append(performance_visual)
            if performance_warning:
                tm_warnings.append(performance_warning)

            # performance dfg only answers 
            performance_answers_visual, performance_answers_warning = register_performance_dfg_source(
                tm_df[tm_df["vraag_toestand"] == "ANSWER"], # filter only ANSWER events
                "vraagnr",
                "Doorlooptijd antwoorden per vraag",
                aggregation="mean",  # default instelling: "mean" ('gemiddeld') of "sum" ('som')
                rapid_nt10=helpers.extract_rapid_vraagnrs(tm_df, "is_rapid_nt10"),
                rapid_3s=helpers.extract_rapid_vraagnrs(tm_df, "is_rapid_3s"),
            )
            if performance_answers_visual.get("content"):
                tm_visuals.append(performance_answers_visual)
            if performance_answers_warning:
                tm_warnings.append(performance_answers_warning)

            # performance spectrum met vraagnummers
            perf_spectrum_svg, perf_spectrum_warning = generate_performance_spectrum_svg(
                tm_df,
                "vraag_toestand",
                activities=["VIEW", "ANSWER"],
                show_question_numbers=True,
            )
            if perf_spectrum_svg:
                tm_visuals.append({"title": "Performance Spectrum", "type": "svg", "content": perf_spectrum_svg})
            if perf_spectrum_warning:
                tm_warnings.append(perf_spectrum_warning)

        # generic performance dfg
        performance_visual, performance_warning = register_performance_dfg_source(
            tm_df,
            "vraag_toestand_with_rapid",
            title="Doorlooptijd",
            aggregation="mean",  # default instelling: "mean" ('gemiddeld') of "sum" ('som')
        )
        if performance_visual.get("content"):
            tm_visuals.append(performance_visual)
        if performance_warning:
            tm_warnings.append(performance_warning)

        dfg_rapid_svg, dfg_rapid_warning = generate_directly_follows_svg(tm_df, "vraag_toestand_with_rapid")
        if dfg_rapid_svg:
            tm_visuals.append({"title": "Bekijken en beantwoorden", "type": "svg", "content": dfg_rapid_svg})
        if dfg_rapid_warning:
            tm_warnings.append(dfg_rapid_warning)
           
        return {
            "key": "timemanagement",
            "title": "Tijdmanagement",
            "source": "strategy_timemanagement",
            "count": len(tm_df),
            "download_token": tm_token,
            "queries": [{"source": "strategy_timemanagement", "sql": tm_sql, "params": tm_params}],
            "visuals": tm_visuals,
            "visual_warnings": tm_warnings,
        }

    #if strategy_key == "rapid_guessing": #only for student mode
        
    #    rg_sql, rg_params = build_timemanagement_query(filters, filter_mode=filter_mode)
    #    rg_df = query_df(engine, rg_sql, rg_params)
  
    #   rg_token, _ = register_csv_download(rg_df, "strategy_rapid_guessing")
    #    rg_visuals = []
    #    rg_warnings = []
        
    #    performance_visual, performance_warning = register_performance_dfg_source(
    #        rg_df,
    #        "vraag_toestand_with_vraagnr",
    #        "Doorlooptijd per vraag",
    #        timestamp_column="view_tijdstip",
    #        case_id_column="kandidaat_id",
    #        aggregation="mean",
    #        rapid_nt10=helpers.extract_rapid_vraagnrs(rg_df, "is_rapid_nt10"),
    #        rapid_3s=helpers.extract_rapid_vraagnrs(rg_df, "is_rapid_3s"),
    #    )
    #    if performance_visual.get("content"):
    #        rg_visuals.append(performance_visual)
    #    if performance_warning:
    #        rg_warnings.append(performance_warning)

    #    return {
    #        "key": "rapid_guessing",
    #        "title": "Rapid Guessing",
    #        "source": "strategy_rapid_guessing",
    #        "count": len(rg_df),
    #        "download_token": rg_token,
    #        "queries": [{"source": "strategy_rapid_guessing", "sql": rg_sql, "params": rg_params}],
    #        "visuals": rg_visuals,
    #    }

    raise ValueError(f"Onbekende strategie: {strategy_key}")


@app.route("/api/strategy-data", methods=["POST"])
def api_strategy_data():
    payload = request.get_json(silent=True) or {}
    filter_mode = payload.get("filter_mode", "algemeen")
    raw_filters = payload.get("filters", {})
    strategy_key = payload.get("strategy_key")

    if not strategy_key:
        return jsonify({"error": "Geen strategy_key opgegeven"}), 400

    try:
        engine = get_engine()
        filters = parse_filters(raw_filters)
        filters = apply_mode_to_filters(filter_mode, filters)
        validation_errors = validate_filter_mode(filter_mode, filters)
        if validation_errors:
            return jsonify({"error": " ".join(validation_errors)}), 400

        item = get_strategy_result(engine, strategy_key, filters, filter_mode)
        html = render_template("strategy_panel.html", item=item)
        return jsonify({"success": True, "html": html})
    except Exception as exc:
        return jsonify({"error": f"Fout bij laden van strategie '{strategy_key}': {exc}"}), 500


@app.route("/", methods=["GET", "POST"])
def index():
    filter_options = {
        "opleiding": [],
        "toets": [],
        "toetssize": [],
        "student": [],
        "toetsfase": [1, 2, 3, 4, 5],
        "toetsen_per_opleiding": {},
        "studenten_per_toets": {},
    }
    filter_mode = "algemeen"
    filters = {k: None for k in FILTER_ORDER}
    filters["score_type"] = "score_group_rel"
    filters["score_groups"] = ["A", "B", "C", "D", "E"]
    strategy_tabs = []
    initial_strategy_result = None
    active_strategy_tab = None
    errors = []

    try:
        engine = get_engine()
        filter_options = get_filter_options(engine)
    except Exception as exc:
        engine = None
        errors.append(f"Databasefout: {exc}")

    if request.method == "POST" and engine is not None:
        filter_mode = parse_filter_mode(request.form)
        filters = parse_filters(request.form)
        filters = apply_mode_to_filters(filter_mode, filters)

        errors.extend(validate_filter_mode(filter_mode, filters))

        if not errors:
            #if filter_mode == "algemeen": # or "toets" or "student"
            strategy_tabs = [
                {"key": "raw_log", "label": "Raw log"},
                {"key": "timemanagement", "label": "Tijdmanagement"},
                {"key": "review", "label": "Reviewstrategie"},
                {"key": "sequencing", "label": "Organiseren vraagvolgorde"},
            ]
            

            valid_keys = [t["key"] for t in strategy_tabs]
            requested_tab = (request.form.get("active_strategy_tab") or "").strip()
            active_strategy_tab = requested_tab if requested_tab in valid_keys else (valid_keys[0] if valid_keys else None)

            if active_strategy_tab:
                try:
                    initial_strategy_result = get_strategy_result(engine, active_strategy_tab, filters, filter_mode)
                except Exception as exc:
                    errors.append(f"Fout bij laden van {active_strategy_tab}: {exc}")

    return render_template(
        "pm_web.html",
        filter_mode=filter_mode,
        filter_options=filter_options,
        filters=filters,
        strategy_tabs=strategy_tabs,
        initial_strategy_result=initial_strategy_result,
        active_strategy_tab=active_strategy_tab,
        errors=errors,
    )


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
