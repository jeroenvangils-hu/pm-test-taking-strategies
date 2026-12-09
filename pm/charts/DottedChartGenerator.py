import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.ticker import MaxNLocator, FuncFormatter, MultipleLocator
import plotly.graph_objects as go
import plotly.express as px
from math import ceil


ALIAS_MAP = {
    'tijdstip': 'time:timestamp',
    'actie': 'concept:name',
    'resultaatid': 'case:concept:name',
    'resultaat_id': 'case:concept:name',
}


def _resolve_attributes(dataframe, attributes):
    return _resolve_attributes_with_aliases(dataframe, attributes, ALIAS_MAP)


def _resolve_attributes_with_aliases(dataframe, attributes, alias_map):
    if attributes is None:
        attributes = ['time:timestamp', 'case:concept:name', 'concept:name']

    normalized = []
    available_columns = set(dataframe.columns)

    for attr in attributes:
        mapped_attr = alias_map.get(attr, attr)
        if mapped_attr in available_columns:
            normalized.append(mapped_attr)
            continue
        if attr in available_columns:
            normalized.append(attr)
            continue
        raise ValueError(
            f"Attribute '{attr}' niet gevonden in dataframe kolommen. Beschikbaar: {sorted(dataframe.columns)}"
        )

    if len(normalized) < 2 or len(normalized) > 3:
        raise ValueError('attributes moet 2 of 3 elementen bevatten: [x, y, color]')

    return normalized


def _coerce_datetime(series):
    if pd.api.types.is_datetime64_any_dtype(series):
        return series

    if pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series):
        parsed = pd.to_datetime(series, errors='coerce')
        if parsed.notna().all():
            return parsed

    return None


def _choose_time_bucket(datetime_series):
    clean_series = datetime_series.dropna()
    if clean_series.empty:
        return '1min'

    span = clean_series.max() - clean_series.min()

    if span <= pd.Timedelta(minutes=10):
        return '1s'
    if span <= pd.Timedelta(hours=1):
        return '5s'
    if span <= pd.Timedelta(hours=4):
        return '15s'
    if span <= pd.Timedelta(hours=8):
        return '1min'
    if span <= pd.Timedelta(hours=24):
        return '5min'
    if span <= pd.Timedelta(days=3):
        return '1H'
    if span <= pd.Timedelta(days=14):
        return '6H'
    return '1D'


def _prepare_axis_series(series, time_bucket='auto'):
    datetime_series = _coerce_datetime(series)
    if datetime_series is not None:
        if time_bucket in ('raw', 'none', None):
            return datetime_series, 'datetime'
        bucket = _choose_time_bucket(datetime_series) if time_bucket in (None, 'auto') else time_bucket
        return datetime_series.dt.floor(bucket), 'datetime'

    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors='coerce'), 'numeric'

    return series.astype(str), 'categorical'


def _apply_datetime_axis(ax, fig):
    locator = mdates.AutoDateLocator()
    formatter = mdates.ConciseDateFormatter(locator)
    ax.xaxis.set_major_locator(locator)
    ax.xaxis.set_major_formatter(formatter)
    fig.autofmt_xdate(rotation=30, ha='right')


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


def _to_relative_seconds(datetime_series):
    start_time = datetime_series.min()
    if pd.isna(start_time):
        return pd.Series([0.0] * len(datetime_series), index=datetime_series.index)
    return (datetime_series - start_time).dt.total_seconds()


def _apply_integer_axis(ax, axis='x'):
    locator = MaxNLocator(integer=True)
    formatter = FuncFormatter(lambda value, _: f'{int(round(value))}')

    if axis == 'x':
        ax.xaxis.set_major_locator(locator)
        ax.xaxis.set_major_formatter(formatter)
    else:
        ax.yaxis.set_major_locator(locator)
        ax.yaxis.set_major_formatter(formatter)


def _is_candidate_axis(attribute_name):
    if attribute_name is None:
        return False
    lowered = attribute_name.lower()
    return 'kandidaat' in lowered or 'resultaat_id' in lowered


def _set_discrete_y_labels(ax, ordered_labels, explicit_limit=20, max_range_ticks=10):
    label_count = len(ordered_labels)
    if label_count <= explicit_limit:
        ax.set_yticks(range(label_count))
        ax.set_yticklabels(ordered_labels)
        return

    group_size = ceil(label_count / max_range_ticks)
    tick_positions = []
    tick_labels = []

    for start in range(0, label_count, group_size):
        end = min(start + group_size, label_count)
        mid_position = (start + (end - 1)) / 2
        tick_positions.append(mid_position)
        tick_labels.append(f"{ordered_labels[start]} - {ordered_labels[end - 1]}")

    ax.set_yticks(tick_positions)
    ax.set_yticklabels(tick_labels)


def _apply_numeric_y_axis(ax, y_values):
    y_non_null = y_values.dropna()
    if y_non_null.empty:
        return

    if (y_non_null % 1 == 0).all():
        unique_values = sorted(y_non_null.unique())
        if len(unique_values) <= 20:
            ax.set_yticks(unique_values)
            ax.set_yticklabels([str(int(v)) for v in unique_values])
            return
        _apply_integer_axis(ax, axis='y')


def _spread_overlapping_points(
    df,
    y_col='y_pos',
    x_col='x',
    x_type='numeric',
    y_spread=0.32,
    x_spread_numeric=0.18,
    x_spread_seconds=0.5,
):
    adjusted_df = df.copy()
    adjusted_df['x_plot'] = adjusted_df[x_col].astype('object')
    adjusted_df['y_plot'] = adjusted_df[y_col].astype('object')

    group_cols = [x_col, y_col]
    duplicate_index = adjusted_df.groupby(group_cols, dropna=False).cumcount()
    duplicate_count = adjusted_df.groupby(group_cols, dropna=False)[x_col].transform('size')

    has_duplicates = duplicate_count > 1
    half_span = ((duplicate_count - 1) / 2).where(duplicate_count > 1, 1)
    centered_offset = (duplicate_index - (duplicate_count - 1) / 2) / half_span

    adjusted_df.loc[has_duplicates, 'y_plot'] = (
        adjusted_df.loc[has_duplicates, y_col] + centered_offset[has_duplicates] * y_spread
    )

    if x_type in ('numeric', 'elapsed_seconds'):
        adjusted_df.loc[has_duplicates, 'x_plot'] = (
            adjusted_df.loc[has_duplicates, x_col] + centered_offset[has_duplicates] * x_spread_numeric
        )
    elif x_type == 'datetime':
        adjusted_df.loc[has_duplicates, 'x_plot'] = (
            adjusted_df.loc[has_duplicates, x_col]
            + pd.to_timedelta(centered_offset[has_duplicates] * x_spread_seconds, unit='s')
        )

    return adjusted_df


def _plot_labeled_points(
    ax,
    x_values,
    y_values,
    labels,
    fontsize=7,
    text_color='black',
    edge_color='black',
    face_color='white',
):
    for x_value, y_value, label in zip(x_values, y_values, labels):
        ax.text(
            x_value,
            y_value,
            str(label),
            ha='center',
            va='center',
            fontsize=fontsize,
            color=text_color,
            bbox={
                'boxstyle': 'circle,pad=0.22',
                'facecolor': face_color,
                'edgecolor': edge_color,
                'linewidth': 0.9,
                'alpha': 0.95,
            },
            zorder=4,
        )


def _plot_candidate_lanes(
    ax,
    fig,
    working_df,
    x_type,
    x_attr,
    y_attr,
    color_attr,
    title,
    show_overlap_spread=True,
    use_label_markers=False,
):
    lane_df = working_df.copy()
    lane_df['candidate'] = lane_df['y'].astype(str)

    if x_type in ('datetime', 'numeric', 'elapsed_seconds'):
        end_times = lane_df.groupby('candidate')['x'].max()
        durations = lane_df.groupby('candidate')['x'].agg(lambda s: s.max() - s.min())
        sort_df = pd.DataFrame({'end_time': end_times, 'duration': durations})
        ordered_candidates = sort_df.sort_values(by=['end_time', 'duration'], ascending=[True, True]).index.tolist()
    else:
        end_times = lane_df.groupby('candidate')['x'].max()
        durations = lane_df.groupby('candidate')['x'].nunique()
        sort_df = pd.DataFrame({'end_time': end_times, 'duration': durations})
        ordered_candidates = sort_df.sort_values(by=['end_time', 'duration'], ascending=[True, True]).index.tolist()

    y_position_map = {
        candidate: (len(ordered_candidates) - 1 - idx)
        for idx, candidate in enumerate(ordered_candidates)
    }
    lane_df['y_pos'] = lane_df['candidate'].map(y_position_map)
    if show_overlap_spread:
        lane_df = _spread_overlapping_points(lane_df, y_col='y_pos', x_col='x', x_type=x_type)
    else:
        lane_df['x_plot'] = lane_df['x']
        lane_df['y_plot'] = lane_df['y_pos']

    cmap = plt.get_cmap('tab20')
    color_attr_values = sorted(lane_df['c'].astype(str).unique())
    color_map = {value: cmap(idx % 20) for idx, value in enumerate(color_attr_values)}

    for candidate in ordered_candidates:
        subset = lane_df[lane_df['candidate'] == candidate].sort_values('x')
        if subset.empty:
            continue

        y_pos = y_position_map[candidate]
        x_min = subset['x'].min()
        x_max = subset['x'].max()

        ax.plot([x_min, x_max], [y_pos, y_pos], color='lightgray', linewidth=1.2, alpha=0.9)

    if use_label_markers:
        _plot_labeled_points(
            ax,
            lane_df['x_plot'],
            lane_df['y_plot'],
            lane_df['c'],
        )
    else:
        for color_value in color_attr_values:
            subset = lane_df[lane_df['c'].astype(str) == color_value]
            ax.scatter(
                subset['x_plot'],
                subset['y_plot'],
                s=18,
                alpha=0.85,
                color=color_map[color_value],
                label=color_value,
            )

    ax.set_title(title)
    ax.set_xlabel(x_attr)
    ax.set_ylabel(y_attr)
    y_labels_bottom_to_top = list(reversed(ordered_candidates))
    _set_discrete_y_labels(ax, y_labels_bottom_to_top)
    ax.grid(True, linestyle='--', linewidth=0.5, alpha=0.5, axis='x')

    if x_type == 'datetime':
        _apply_datetime_axis(ax, fig)
    elif x_type == 'elapsed_seconds':
        _apply_elapsed_time_axis(ax, lane_df['x'].max())
    elif x_type == 'numeric':
        x_non_null = lane_df['x'].dropna()
        if not x_non_null.empty and (x_non_null % 1 == 0).all():
            _apply_integer_axis(ax, axis='x')

    if color_attr and not use_label_markers:
        ax.legend(title=color_attr, bbox_to_anchor=(1.02, 1), loc='upper left', borderaxespad=0)


class DottedChartGenerator:
    def __init__(self, report_name='default',alias_map=None):
        self.alias_map = dict(ALIAS_MAP)
        self.report_name = report_name
        if alias_map:
            self.alias_map.update(alias_map)

    def generate(
        self,
        dataframe,
        output_file,
        attributes=None,
        time_bucket='auto',
        title=None,
        show_overlap_spread=True,
        use_label_markers=False,
        use_relative_time=True,
    ):
        attrs = _resolve_attributes_with_aliases(dataframe, attributes, self.alias_map)
        x_attr = attrs[0]
        y_attr = attrs[1]
        color_attr = attrs[2] if len(attrs) == 3 else None

        x_series, x_type = _prepare_axis_series(dataframe[x_attr], time_bucket=time_bucket)
        y_series, y_type = _prepare_axis_series(dataframe[y_attr], time_bucket=time_bucket)

        working_df = pd.DataFrame({'x': x_series, 'y': y_series})

        if color_attr:
            working_df['c'] = dataframe[color_attr].astype(str)
        else:
            working_df['c'] = 'default'

        working_df = working_df.dropna(subset=['x', 'y'])

        x_axis_label = x_attr
        if use_relative_time and x_type == 'datetime':
            working_df['x'] = _to_relative_seconds(working_df['x'])
            x_type = 'elapsed_seconds'
            x_axis_label = x_attr

        if show_overlap_spread:
            working_df = _spread_overlapping_points(working_df, y_col='y', x_col='x', x_type=x_type)
        else:
            working_df['x_plot'] = working_df['x']
            working_df['y_plot'] = working_df['y']

        if use_label_markers and not color_attr:
            raise ValueError('use_label_markers=True vereist een derde attribute als labelbron, bijvoorbeeld vraagnummer.')

        fig, ax = plt.subplots(figsize=(14, 7))

        if _is_candidate_axis(y_attr):
            _plot_candidate_lanes(
                ax,
                fig,
                working_df,
                x_type,
                x_axis_label,
                y_attr,
                color_attr,
                title,
                show_overlap_spread=show_overlap_spread,
                use_label_markers=use_label_markers,
            )
            fig.tight_layout()
            fig.savefig(output_file, format='svg')
            plt.close(fig)
            return

        categories = sorted(working_df['c'].unique())
        cmap = plt.get_cmap('tab20')
        category_to_color = {cat: cmap(i % 20) for i, cat in enumerate(categories)}

        if use_label_markers:
            _plot_labeled_points(
                ax,
                working_df['x_plot'],
                working_df['y_plot'],
                working_df['c'],
            )
        else:
            for cat in categories:
                subset = working_df[working_df['c'] == cat]
                ax.scatter(subset['x_plot'], subset['y_plot'], s=20, alpha=0.75, color=category_to_color[cat], label=cat)

        ax.set_title(title)
        ax.set_xlabel(x_axis_label)
        ax.set_ylabel(y_attr)
        ax.grid(True, linestyle='--', linewidth=0.5, alpha=0.5)

        if x_type == 'datetime':
            _apply_datetime_axis(ax, fig)
        elif x_type == 'elapsed_seconds':
            _apply_elapsed_time_axis(ax, working_df['x'].max())

        if x_type == 'numeric':
            x_non_null = working_df['x'].dropna()
            if not x_non_null.empty and (x_non_null % 1 == 0).all():
                _apply_integer_axis(ax, axis='x')

        if y_type == 'numeric':
            _apply_numeric_y_axis(ax, working_df['y'])

        if y_type == 'categorical':
            ordered_labels = sorted(working_df['y'].unique())
            y_map = {label: idx for idx, label in enumerate(ordered_labels)}
            working_df['y_pos'] = working_df['y'].map(y_map)
            if show_overlap_spread:
                working_df = _spread_overlapping_points(working_df, y_col='y_pos', x_col='x', x_type=x_type)
            else:
                working_df['x_plot'] = working_df['x']
                working_df['y_plot'] = working_df['y_pos']
            ax.clear()

            if use_label_markers:
                _plot_labeled_points(
                    ax,
                    working_df['x_plot'],
                    working_df['y_plot'],
                    working_df['c'],
                )
            else:
                for cat in categories:
                    subset = working_df[working_df['c'] == cat]
                    ax.scatter(subset['x_plot'], subset['y_plot'], s=20, alpha=0.75, color=category_to_color[cat], label=cat)

            _set_discrete_y_labels(ax, ordered_labels)
            ax.set_title(title)
            ax.set_xlabel(x_axis_label)
            ax.set_ylabel(y_attr)
            ax.grid(True, linestyle='--', linewidth=0.5, alpha=0.5)

            if x_type == 'datetime':
                _apply_datetime_axis(ax, fig)
            elif x_type == 'elapsed_seconds':
                _apply_elapsed_time_axis(ax, working_df['x'].max())
            elif x_type == 'numeric':
                x_non_null = working_df['x'].dropna()
                if not x_non_null.empty and (x_non_null % 1 == 0).all():
                    _apply_integer_axis(ax, axis='x')

        if color_attr and not use_label_markers:
            ax.legend(title=color_attr, bbox_to_anchor=(1.02, 1), loc='upper left', borderaxespad=0)

        fig.tight_layout()
        fig.savefig(output_file, format='svg')
        plt.close(fig)

    def generate_interactive_html(
        self,
        dataframe,
        attributes=None,
        title=None,
        use_relative_time=True,
        div_id='dotted-chart',
        max_points_per_candidate=500,
        y_axis_title=None,
        x_axis_title=None,
    ):
        attrs = _resolve_attributes_with_aliases(dataframe, attributes, self.alias_map)
        x_attr = attrs[0]
        y_attr = attrs[1]
        color_attr = attrs[2] if len(attrs) == 3 else None

        effective_y_title = y_axis_title if y_axis_title is not None else y_attr
        effective_x_title = x_axis_title if x_axis_title is not None else x_attr

        x_series = _coerce_datetime(dataframe[x_attr])
        if x_series is None:
            raise ValueError(f"x-as attribuut '{x_attr}' moet datetime waarden bevatten")

        working_df = pd.DataFrame({
            'x': x_series,
            'y': dataframe[y_attr].astype(str),
        })
        working_df['c'] = dataframe[color_attr].astype(str) if color_attr else 'default'
        working_df = working_df.dropna(subset=['x', 'y'])

        if working_df.empty:
            raise ValueError('Geen data beschikbaar voor interactieve dotted chart')

        if use_relative_time:
            working_df['x_seconds'] = _to_relative_seconds(working_df['x'])
        else:
            working_df['x_seconds'] = (working_df['x'] - working_df['x'].min()).dt.total_seconds()
        x_axis_title = effective_x_title

        working_df['x_hover'] = working_df['x_seconds'].apply(_format_elapsed_seconds)

        # tijdas als fictieve datumtijd plotten zodat plotly hh:mm:ss ticks kan tonen, net als de linechart
        time_axis_origin = pd.Timestamp('1970-01-01 00:00:00')
        working_df['x_plot'] = time_axis_origin + pd.to_timedelta(working_df['x_seconds'], unit='s')

        max_elapsed_seconds = working_df['x_seconds'].max()
        tick_seconds = _choose_elapsed_tick_seconds(max_elapsed_seconds)
        rounded_upper = (
            ((int(max_elapsed_seconds) + tick_seconds - 1) // tick_seconds) * tick_seconds
            if max_elapsed_seconds > 0 else tick_seconds
        )
        left_margin_seconds = tick_seconds * 0.08
        x_axis_config = {
            'showgrid': True,
            'gridcolor': 'rgba(0, 0, 0, 0.08)',
            'tickformat': '%H:%M:%S',
            'dtick': tick_seconds * 1000,
            'range': [
                time_axis_origin - pd.to_timedelta(left_margin_seconds, unit='s'),
                time_axis_origin + pd.to_timedelta(rounded_upper, unit='s'),
            ],
        }

        # ordenen van rijen op basis van laatste event / duur, zoals bij de statische dotted chart
        end_times = working_df.groupby('y')['x_seconds'].max()
        start_times = working_df.groupby('y')['x_seconds'].min()
        order_df = pd.DataFrame({'end': end_times, 'start': start_times})
        order_df['duration'] = order_df['end'] - order_df['start']
        ordered_candidates = order_df.sort_values(['end', 'duration']).index.tolist()

        fig = go.Figure()
        color_values = sorted(working_df['c'].unique())
        palette = px.colors.qualitative.Alphabet

        for idx, color_value in enumerate(color_values):
            subset = working_df[working_df['c'] == color_value]
            if max_points_per_candidate:
                # groupby().apply() zou de group-kolom 'y' laten vallen (pandas >= 3.0), dus handmatig samplen per groep
                sampled_parts = []
                for _, group in subset.groupby('y'):
                    if len(group) > max_points_per_candidate:
                        group = group.sample(max_points_per_candidate, random_state=0)
                    sampled_parts.append(group)
                subset = pd.concat(sampled_parts) if sampled_parts else subset
            fig.add_trace(go.Scattergl(
                x=subset['x_plot'],
                y=subset['y'],
                mode='markers',
                name=color_value,
                marker={'size': 6, 'color': palette[idx % len(palette)]},
                customdata=subset[['c', 'x_hover']],
                hovertemplate=(
                    f'Actie: %{{customdata[0]}}<br>{effective_y_title}: %{{y}}<br>Tijd: %{{customdata[1]}}<extra></extra>'
                ),
            ))

        fig.update_yaxes(categoryorder='array', categoryarray=ordered_candidates, title=effective_y_title)
        fig.update_xaxes(title=x_axis_title, **x_axis_config)
        fig.update_layout(
            title=title,
            hovermode='closest',
            legend_title=color_attr or '',
            height=max(420, 24 * len(ordered_candidates) + 160),
            width=920,
            paper_bgcolor='white',
            plot_bgcolor='white',
            margin={'l': 120, 'r': 30, 't': 60, 'b': 50},
        )

        return fig.to_html(
            full_html=False,
            include_plotlyjs=False,
            div_id=div_id,
            config={'displaylogo': False},
        )


_DEFAULT_GENERATOR = DottedChartGenerator()


def generate_dotted_chart(
    dataframe,
    output_file,
    attributes=None,
    time_bucket='auto',
    title='Dotted Chart',
    show_overlap_spread=True,
    use_label_markers=False,
    use_relative_time=True,
):
    _DEFAULT_GENERATOR.generate(
        dataframe=dataframe,
        output_file=output_file,
        attributes=attributes,
        time_bucket=time_bucket,
        title=title,
        show_overlap_spread=show_overlap_spread,
        use_label_markers=use_label_markers,
        use_relative_time=use_relative_time,
    )
