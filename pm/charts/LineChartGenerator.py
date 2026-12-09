import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.ticker import MaxNLocator, FuncFormatter, MultipleLocator
import plotly.graph_objects as go
import math


ALIAS_MAP = {
    'tijdstip': 'time:timestamp',
    'resultaatid': 'case:concept:name',
    'resultaat_id': 'case:concept:name',
}


def _resolve_attributes(dataframe, attributes, alias_map=None):
    active_alias_map = alias_map or ALIAS_MAP
    if attributes is None:
        attributes = ['time:timestamp', 'vraagnr', 'kandidaat_id']

    if len(attributes) != 3:
        raise ValueError('attributes moet exact 3 velden bevatten: [x_tijd, y_vraagnr, kandidaat]')

    normalized = []
    available_columns = set(dataframe.columns)

    for attr in attributes:
        mapped_attr = active_alias_map.get(attr, attr)
        if mapped_attr in available_columns:
            normalized.append(mapped_attr)
            continue
        if attr in available_columns:
            normalized.append(attr)
            continue
        raise ValueError(
            f"Attribute '{attr}' niet gevonden in dataframe kolommen. Beschikbaar: {sorted(dataframe.columns)}"
        )

    return normalized


def _to_datetime(series):
    if pd.api.types.is_datetime64_any_dtype(series):
        return series

    parsed = pd.to_datetime(series, errors='coerce')
    if parsed.notna().all():
        return parsed

    raise ValueError('x-as attribuut moet datetime waarden bevatten voor de sequence linechart')


def _to_integer(series):
    numeric = pd.to_numeric(series, errors='coerce')
    if numeric.isna().any():
        raise ValueError('y-as attribuut moet numerieke vraagnummers bevatten')
    return numeric.astype(int)


def _format_elapsed_seconds(seconds_value):
    if pd.isna(seconds_value):
        return ''

    total_seconds = int(round(float(seconds_value)))
    if total_seconds < 0:
        total_seconds = 0

    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)

    if hours > 0:
        return f'{hours:02d}:{minutes:02d}:{seconds:02d}'
    return f'{minutes:02d}:{seconds:02d}'


def _choose_elapsed_tick_seconds(max_elapsed_seconds):
    if pd.isna(max_elapsed_seconds):
        return 600
    if float(max_elapsed_seconds) >= 4 * 3600:
        return 1200
    return 600


def _apply_elapsed_time_axis(ax, max_elapsed_seconds):
    tick_seconds = _choose_elapsed_tick_seconds(max_elapsed_seconds)
    ax.xaxis.set_major_locator(MultipleLocator(base=tick_seconds))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda value, _: _format_elapsed_seconds(value)))

    left_margin_seconds = tick_seconds * 0.08

    upper_bound = float(max_elapsed_seconds) if not pd.isna(max_elapsed_seconds) else 0.0
    if upper_bound > 0:
        rounded_upper = ((int(upper_bound) + tick_seconds - 1) // tick_seconds) * tick_seconds
        ax.set_xlim(-left_margin_seconds, rounded_upper)
    else:
        ax.set_xlim(left=-left_margin_seconds)


def _format_datetime_for_hover(series):
    return pd.to_datetime(series).dt.strftime('%Y-%m-%d %H:%M:%S').tolist()


def _format_elapsed_time_full(seconds_value):
    if pd.isna(seconds_value):
        return '00:00:00'

    total_seconds = int(round(float(seconds_value)))
    if total_seconds < 0:
        total_seconds = 0

    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f'{hours:02d}:{minutes:02d}:{seconds:02d}'


class LineChartGenerator:
    def __init__(self, report_name='default', alias_map=None):
        self.alias_map = dict(ALIAS_MAP)
        self.report_name = report_name
        if alias_map:
            self.alias_map.update(alias_map)

    def generate(
        self,
        dataframe,
        output_file,
        attributes=None,
        title='Question Sequence Per Kandidaat',
        max_legend_entries=None,
        use_sequence_blocks=False,
        sequence_block_size=1,
        use_relative_time=True,
        highlight_kandidaat_id=None,
    ):
        x_attr, y_attr, kandidaat_attr = _resolve_attributes(dataframe, attributes, alias_map=self.alias_map)

        chart_df = pd.DataFrame(
            {
                'x': _to_datetime(dataframe[x_attr]),
                'y': _to_integer(dataframe[y_attr]),
                'kandidaat': dataframe[kandidaat_attr].astype(str),
            }
        ).dropna(subset=['x', 'y', 'kandidaat'])

        if sequence_block_size < 1:
            raise ValueError('sequence_block_size moet minimaal 1 zijn')

        if use_sequence_blocks:
            chart_df = chart_df.sort_values(['kandidaat', 'x']).copy()
            chart_df['sequence_index'] = chart_df.groupby('kandidaat').cumcount() + 1
            chart_df['x_plot'] = ((chart_df['sequence_index'] - 1) // sequence_block_size) + 1
        else:
            if use_relative_time:
                start_time = chart_df['x'].min()
                chart_df['x_plot'] = (chart_df['x'] - start_time).dt.total_seconds()
            else:
                chart_df['x_plot'] = chart_df['x']

        fig, ax = plt.subplots(figsize=(14, 7))
        kandidaten = sorted(chart_df['kandidaat'].unique())
        cmap = plt.get_cmap('tab20')
        highlight_value = None if highlight_kandidaat_id is None else str(highlight_kandidaat_id)

        if highlight_value is not None and highlight_value not in kandidaten:
            raise ValueError(f"highlight_kandidaat_id '{highlight_value}' komt niet voor in de dataset")

        for index, kandidaat in enumerate(kandidaten):
            subset = chart_df[chart_df['kandidaat'] == kandidaat].sort_values('x')
            if subset.empty:
                continue

            is_highlighted = highlight_value is not None and kandidaat == highlight_value
            if highlight_value is None:
                color = cmap(index % 20)
                line_alpha = 0.85
                line_width = 1.2
                marker_alpha = 0.85
                marker_size = 3
                label_value = kandidaat
                zorder_value = 3
            else:
                color = '#B0B0B0'
                line_alpha = 0.6
                line_width = 1.0
                marker_alpha = 0.6
                marker_size = 3
                label_value = '_nolegend_'
                zorder_value = 2

                if is_highlighted:
                    color = '#D62728'
                    line_alpha = 0.98
                    line_width = 2.2
                    marker_alpha = 0.98
                    marker_size = 5
                    label_value = kandidaat
                    zorder_value = 5

            ax.plot(
                subset['x_plot'],
                subset['y'],
                color=color,
                linewidth=line_width,
                alpha=line_alpha,
                marker='o',
                marker_alpha=marker_alpha,
                markersize=marker_size,
                markerfacecolor=color,
                markeredgecolor=color,
                label=label_value,
                zorder=zorder_value,
            )

        ax.set_title(title)
        if use_sequence_blocks:
            if sequence_block_size == 1:
                ax.set_xlabel('sequentie-index')
            else:
                ax.set_xlabel(f'sequentie-blok (grootte {sequence_block_size})')
        else:
            if use_relative_time:
                ax.set_xlabel(f'{x_attr}')
            else:
                ax.set_xlabel(x_attr)
        ax.set_ylabel(y_attr)
        ax.grid(True, linestyle='--', linewidth=0.5, alpha=0.5)

        ax.yaxis.set_major_locator(MaxNLocator(integer=True))

        if use_sequence_blocks:
            ax.xaxis.set_major_locator(MaxNLocator(integer=True))
        else:
            if use_relative_time:
                _apply_elapsed_time_axis(ax, chart_df['x_plot'].max())
            else:
                locator = mdates.AutoDateLocator()
                formatter = mdates.ConciseDateFormatter(locator)
                ax.xaxis.set_major_locator(locator)
                ax.xaxis.set_major_formatter(formatter)
                fig.autofmt_xdate(rotation=30, ha='right')

        if len(kandidaten) > 0:
            if highlight_value is not None:
                handles, labels = ax.get_legend_handles_labels()
                visible_entries = [(h, l) for h, l in zip(handles, labels) if l and l != '_nolegend_']
                if visible_entries:
                    legend_handles = [item[0] for item in visible_entries]
                    legend_labels = [item[1] for item in visible_entries]
                    ax.legend(
                        legend_handles,
                        legend_labels,
                        title=f'{kandidaat_attr} (highlight)',
                        bbox_to_anchor=(1.02, 1),
                        loc='upper left',
                        borderaxespad=0,
                    )
                fig.tight_layout()
                fig.savefig(output_file, format='svg')
                plt.close(fig)
                return

            if max_legend_entries is not None:
                shown_entries = min(max_legend_entries, len(kandidaten))
                handles, labels = ax.get_legend_handles_labels()
                ax.legend(
                    handles[:shown_entries],
                    labels[:shown_entries],
                    title=kandidaat_attr,
                    bbox_to_anchor=(1.02, 1),
                    loc='upper left',
                    borderaxespad=0,
                )
            else:
                ax.legend(title=kandidaat_attr, bbox_to_anchor=(1.02, 1), loc='upper left', borderaxespad=0)

        fig.tight_layout()
        fig.savefig(output_file, format='svg')
        plt.close(fig)

    def generate_interactive_html(
        self,
        dataframe,
        attributes=None,
        title='Question Sequence Per Kandidaat',
        use_sequence_blocks=False,
        sequence_block_size=1,
        use_relative_time=True,
        div_id='sequencing-linechart',
        max_points_per_kandidaat=250,
        marker_threshold=300,
    ):
        x_attr, y_attr, kandidaat_attr = _resolve_attributes(dataframe, attributes, alias_map=self.alias_map)

        chart_df = pd.DataFrame(
            {
                'x': _to_datetime(dataframe[x_attr]),
                'y': _to_integer(dataframe[y_attr]),
                'kandidaat': dataframe[kandidaat_attr].astype(str),
            }
        ).dropna(subset=['x', 'y', 'kandidaat'])

        if chart_df.empty:
            raise ValueError('Geen data beschikbaar voor interactieve linechart')

        if sequence_block_size < 1:
            raise ValueError('sequence_block_size moet minimaal 1 zijn')

        if use_sequence_blocks:
            chart_df = chart_df.sort_values(['kandidaat', 'x']).copy()
            chart_df['sequence_index'] = chart_df.groupby('kandidaat').cumcount() + 1
            chart_df['x_plot'] = ((chart_df['sequence_index'] - 1) // sequence_block_size) + 1
            chart_df['x_hover'] = chart_df['x_plot'].astype(str)
            x_axis_title = 'sequentie-index' if sequence_block_size == 1 else f'sequentie-blok (grootte {sequence_block_size})'
            x_axis_config = {'showgrid': True, 'gridcolor': 'rgba(0, 0, 0, 0.08)'}
        else:
            if use_relative_time:
                start_time = chart_df['x'].min()
                chart_df['x_plot'] = (chart_df['x'] - start_time).dt.total_seconds()
                chart_df['x_hover'] = chart_df['x_plot'].apply(_format_elapsed_time_full)

                origin = pd.Timestamp('1970-01-01 00:00:00')
                chart_df['x_plot'] = origin + pd.to_timedelta(chart_df['x_plot'], unit='s')

                max_elapsed = (chart_df['x_plot'].max() - origin).total_seconds()
                tick_seconds = _choose_elapsed_tick_seconds(max_elapsed)
                rounded_upper = ((int(max_elapsed) + tick_seconds - 1) // tick_seconds) * tick_seconds if max_elapsed > 0 else tick_seconds
                left_margin_seconds = tick_seconds * 0.08

                x_axis_title = 'tijdstip'
                x_axis_config = {
                    'showgrid': True,
                    'gridcolor': 'rgba(0, 0, 0, 0.08)',
                    'tickformat': '%H:%M:%S',
                    'dtick': tick_seconds * 1000,
                    'range': [
                        origin - pd.to_timedelta(left_margin_seconds, unit='s'),
                        origin + pd.to_timedelta(rounded_upper, unit='s'),
                    ],
                }
            else:
                chart_df['x_plot'] = chart_df['x']
                chart_df['x_hover'] = _format_datetime_for_hover(chart_df['x'])
                x_axis_title = x_attr
                x_axis_config = {'showgrid': True, 'gridcolor': 'rgba(0, 0, 0, 0.08)'}

        fig = go.Figure()
        kandidaten = sorted(chart_df['kandidaat'].unique())

        for kandidaat in kandidaten:
            subset = chart_df[chart_df['kandidaat'] == kandidaat].sort_values('x')
            if subset.empty:
                continue

            if max_points_per_kandidaat and len(subset) > max_points_per_kandidaat:
                step = int(math.ceil(len(subset) / float(max_points_per_kandidaat)))
                subset = subset.iloc[::step].copy()

            custom_data = [[kandidaat, x_hover_value] for x_hover_value in subset['x_hover'].tolist()]
            use_markers = len(subset) <= marker_threshold
            fig.add_trace(
                go.Scattergl(
                    x=subset['x_plot'],
                    y=subset['y'],
                    mode='lines+markers' if use_markers else 'lines',
                    name=kandidaat,
                    showlegend=False,
                    line={'color': '#B0B0B0', 'width': 1},
                    marker={'color': '#B0B0B0', 'size': 3} if use_markers else None,
                    hoverinfo='skip' if len(subset) < 2 else 'all',
                    opacity=0.75,
                    customdata=custom_data,
                    hovertemplate='Student: %{customdata[0]}<br>Tijd: %{customdata[1]}<br>Vraag: %{y}<extra></extra>',
                )
            )

        y_min = int(chart_df['y'].min())
        y_max = int(chart_df['y'].max())
        y_span = max(1, y_max - y_min)
        y_padding_top = max(1.2, y_span * 0.06)
        y_padding_bottom = 0.5

        fig.update_layout(
            title=title,
            xaxis_title=x_axis_title,
            yaxis_title=y_attr,
            yaxis={
                'dtick': 1,
                'tick0': y_min,
                'range': [y_min - y_padding_bottom, y_max + y_padding_top],
                'automargin': True,
            },
            hovermode='closest',
            hoverdistance=10,
            autosize=False,
            width=920,
            margin={'l': 64, 'r': 30, 't': 60, 'b': 50},
            paper_bgcolor='white',
            plot_bgcolor='white',
        )
        fig.update_xaxes(**x_axis_config)
        fig.update_yaxes(showgrid=True, gridcolor='rgba(0, 0, 0, 0.08)')

        chart_html = fig.to_html(
            full_html=False,
            include_plotlyjs=False,
            div_id=div_id,
            config={'displaylogo': False},
        )

        interaction_script = f"""
<script>
(function() {{
  const chart = document.getElementById('{div_id}');
  if (!chart || !window.Plotly) return;
    let lockedCurveIndex = null;
    let hoveredCurveIndex = null;

    function setTraceStyle(traceIndex, isActive) {{
        if (!chart || !chart.data || traceIndex < 0 || traceIndex >= chart.data.length) return traceIndex;
        let targetIndex = traceIndex;
        if (isActive && traceIndex !== chart.data.length - 1) {{
            Plotly.moveTraces(chart, traceIndex, chart.data.length - 1);
            targetIndex = chart.data.length - 1;
        }}
        const trace = chart.data[targetIndex];
        const initialHasMarkers = trace && trace._hadMarkers !== undefined ? trace._hadMarkers : (trace && typeof trace.mode === 'string' && trace.mode.indexOf('markers') !== -1);
        if (trace && trace._hadMarkers === undefined) {{
            trace._hadMarkers = initialHasMarkers;
        }}

        Plotly.restyle(chart, {{
            'mode': isActive ? 'lines+markers' : (initialHasMarkers ? 'lines+markers' : 'lines'),
            'line.color': isActive ? '#D62728' : '#B0B0B0',
            'line.width': isActive ? 3 : 1,
            'marker.color': isActive ? '#D62728' : '#B0B0B0',
            'marker.size': isActive ? 8 : (initialHasMarkers ? 3 : undefined),
            'opacity': isActive ? 1 : 0.75
        }}, [targetIndex]);
        return targetIndex;
  }}

  chart.on('plotly_hover', function(evt) {{
        if (lockedCurveIndex !== null) return;
    if (!evt || !evt.points || evt.points.length === 0) return;
        const idx = evt.points[0].curveNumber;
        if (hoveredCurveIndex === idx) return;
        if (hoveredCurveIndex !== null) setTraceStyle(hoveredCurveIndex, false);
        hoveredCurveIndex = setTraceStyle(idx, true);
  }});

  chart.on('plotly_unhover', function() {{
        if (lockedCurveIndex !== null) return;
        if (hoveredCurveIndex !== null) {{
            setTraceStyle(hoveredCurveIndex, false);
            hoveredCurveIndex = null;
        }}
  }});

    chart.on('plotly_click', function(evt) {{
        if (!evt || !evt.points || evt.points.length === 0) return;
        const clickedIndex = evt.points[0].curveNumber;

        if (lockedCurveIndex === clickedIndex) {{
            setTraceStyle(lockedCurveIndex, false);
            lockedCurveIndex = null;
            return;
        }}

        if (lockedCurveIndex !== null) setTraceStyle(lockedCurveIndex, false);
        if (hoveredCurveIndex !== null && hoveredCurveIndex !== clickedIndex) {{
            setTraceStyle(hoveredCurveIndex, false);
            hoveredCurveIndex = null;
        }}

        lockedCurveIndex = setTraceStyle(clickedIndex, true);
    }});
}})();
</script>
"""

        return chart_html + interaction_script


_DEFAULT_GENERATOR = LineChartGenerator()


def generate_question_sequence_linechart(
    dataframe,
    output_file,
    attributes=None,
    title='Question Sequence Per Kandidaat',
    max_legend_entries=None,
    use_sequence_blocks=False,
    sequence_block_size=1,
    use_relative_time=True,
    highlight_kandidaat_id=None,
):
    _DEFAULT_GENERATOR.generate(
        dataframe=dataframe,
        output_file=output_file,
        attributes=attributes,
        title=title,
        max_legend_entries=max_legend_entries,
        use_sequence_blocks=use_sequence_blocks,
        sequence_block_size=sequence_block_size,
        use_relative_time=use_relative_time,
        highlight_kandidaat_id=highlight_kandidaat_id,
    )
