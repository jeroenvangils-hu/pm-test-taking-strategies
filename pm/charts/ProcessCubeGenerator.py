import os
import shutil
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pandas.io.sql as psql
import pm4py
import seaborn as sns
from pm4py.statistics.process_cube.variants import classic as process_cube_builder

import helpers




# generates multiple charts using pm4py and saves them to the report folder
class ProcessCubeGenerator:
    def __init__(self, report_name='default', report_folder='pm-images/default', timestamp_prefix=None):
        self.report_name = report_name
        self.report_slug = helpers.create_file_name(report_name, fallback='report')
        self.report_folder = Path(report_folder)
        self.timestamp_prefix = timestamp_prefix or datetime.now().strftime('%Y%m%d%H%M')

    def output_file(self, suffix, extension='svg'):
        file_name = f'{self.timestamp_prefix}_{self.report_slug}-{suffix}.{extension}'
        return str(self.report_folder / file_name)
    
    # prepare dataframe for pm by build a feature table
    def build_feature_table(self, dataframe):
        enriched_df = pm4py.extract_outcome_enriched_dataframe(dataframe)
        feature_table = pm4py.extract_features_dataframe(enriched_df, include_case_id=True)\
        # add column to count the instance number #cases that use this feature combination
        feature_table["count"] = 1
         
        # remove duplicate columns with __1
        columns_to_drop = []

        for col in feature_table.columns:
            if col.endswith("__1"):
                original = col[:-3]

                if original in feature_table.columns:
                    left = feature_table[original].fillna(-999999)
                    right = feature_table[col].fillna(-999999)

                    if left.equals(right):
                        columns_to_drop.append(col)

        feature_table_clean = feature_table.drop(columns=columns_to_drop)
        #print(feature_table_clean.columns.tolist())
        return feature_table_clean
    
    def _normalize_cube_to_percentage(self, cube_df, mode='column'):
        numeric_cube = cube_df.astype(float)

        if mode == 'all':
            total = numeric_cube.to_numpy().sum()
            if total == 0:
                return numeric_cube * 0
            return (numeric_cube / total) * 100

        if mode == 'row':
            denominator = numeric_cube.sum(axis=1).replace(0, float('nan'))
            return numeric_cube.div(denominator, axis=0).fillna(0) * 100

        # default: 'column'
        denominator = numeric_cube.sum(axis=0).replace(0, float('nan'))
        return numeric_cube.div(denominator, axis=1).fillna(0) * 100

    def generate_event_frequency_heatmap(self, dataframe, x_col='score_group_rel', y_col=None, x_col_title="Relatieve scoregroep", y_col_title=None, percentage_mode='all', title=None, output_path=None, y_order=None):
        if percentage_mode not in ('column', 'row', 'all'):
            raise ValueError("percentage_mode moet een van: 'column', 'row', 'all' zijn")

        if x_col not in dataframe.columns:
            raise ValueError(f"x_col '{x_col}' niet gevonden in dataframe")
        if y_col is not None and y_col not in dataframe.columns:
            raise ValueError(f"y_col '{y_col}' niet gevonden in dataframe")

        # Event-level frequentie (elke rij is een event)
        counts_df = (
            dataframe
            .groupby([y_col, x_col], dropna=False)
            .size()
            .unstack(fill_value=0)
        )

        if y_order is not None:
            ordered_index = [item for item in y_order if item in counts_df.index]
            remaining_index = [item for item in counts_df.index if item not in ordered_index]
            counts_df = counts_df.reindex(ordered_index + remaining_index)
        else:
            counts_df = counts_df.sort_index(axis=0)

        counts_df = counts_df.reindex(sorted(counts_df.columns), axis=1)

        display_df = self._normalize_cube_to_percentage(counts_df, mode=percentage_mode)
        print(display_df)

        annot_labels = np.array([
            [f"{display_df.iloc[r, c]:.1f}%\n({int(counts_df.iloc[r, c])})" for c in range(display_df.shape[1])]
            for r in range(display_df.shape[0])
        ])

        fig, ax = plt.subplots(figsize=(12, 7))
        sns.heatmap(
            display_df,
            annot=annot_labels,
            fmt='',
            cmap='YlOrRd',
            annot_kws={'fontsize': 9},
            ax=ax
        )

        if title:
            ax.set_title(title)

        #ax.set_title(f"{self.report_name} (event % per {percentage_mode})")
        ax.set_xlabel(x_col_title)
        ax.set_ylabel(y_col_title or y_col)

        fig.tight_layout()
        target_file = output_path or self.output_file('event_frequency_heatmap', extension='svg')
        fig.savefig(target_file, format='svg', bbox_inches='tight')
        if output_path is None:
            display_df.to_csv(self.output_file('event_frequency_heatmap', extension='csv'), sep=';', index=True, encoding='utf-8')
        plt.close(fig)

        return display_df

    def generate_process_cube(self, feature_table, x_col, y_col, agg_col="@@sojourn_time", parameters=None, output_path=None):
        if parameters is None:
            parameters = {} 

        parameters = dict(parameters)
        percentage_mode = parameters.pop('percentage_mode', None)

        # Shorthand: agg_col='percentage' gebruikt case count + kolomnormalisatie.
        if agg_col == 'percentage':
            agg_col = 'count'
            if percentage_mode is None:
                percentage_mode = 'column'

        if percentage_mode not in (None, 'column', 'row', 'all'):
            raise ValueError("percentage_mode moet een van: None, 'column', 'row', 'all' zijn")

        if agg_col not in feature_table.columns:
            raise ValueError(
                f"agg_col '{agg_col}' niet gevonden in feature_table. Beschikbaar: {sorted(feature_table.columns)}"
            )

        #"@@sojourn_time",
        cube_df, cell_case_dict = process_cube_builder.apply(
            feature_table,
            x_col=x_col,
            y_col=y_col,
            agg_col=agg_col, 
            parameters=parameters
        )
        # Sorteer assen alfabetisch voor consistente heatmap-volgorde
        cube_df = cube_df.sort_index(axis=0)
        cube_df = cube_df.reindex(sorted(cube_df.columns), axis=1)

        display_df = cube_df
        if percentage_mode is not None:
            display_df = self._normalize_cube_to_percentage(cube_df, mode=percentage_mode)

        #print("Process Cube:")
        print(display_df)

        plot_data = display_df
        heatmap_fmt = '.1f'
        if percentage_mode is None:
            plot_data = display_df.astype(int)
            heatmap_fmt = 'd'

        #cube_days = cube_df / (24 * 60 * 60)
        fig, ax = plt.subplots(figsize=(12, 7))
        
        sns.heatmap(
            plot_data,
            annot=True,
            fmt=heatmap_fmt,
            cmap="YlOrRd",
            ax=ax
        )

        title_suffix = ''
        if percentage_mode is not None:
            title_suffix = f" (% per {percentage_mode})"

        ax.set_title(self.report_name + title_suffix)
        ax.set_xlabel(x_col)
        ax.set_ylabel(y_col)

        fig.tight_layout()
        target_file = output_path or self.output_file('process_cube_heatmap', extension='svg')
        fig.savefig(target_file, format="svg", bbox_inches="tight")

        plt.close(fig)
        return display_df

    def generate_temporal_profile_heatmap(self, temporal_profile, output_path=None, title=None, x_label='Naar vraagnr', y_label='Van vraagnr', metric='mean'):
        """
        Genereert een heatmap visualisatie op basis van een temporal profile dictionary
        met {(act_from, act_to): (mean_duration, std_duration)}.
        """
        if not temporal_profile:
            raise ValueError("Geen gegevens in het temporaal profiel beschikbaar om een heatmap van te maken.")

        nodes_set = set()
        for k in temporal_profile.keys():
            if isinstance(k, (tuple, list)) and len(k) >= 2:
                nodes_set.add(k[0])
                nodes_set.add(k[1])

        def _sort_key(x):
            try:
                return (0, int(x))
            except (ValueError, TypeError):
                return (1, str(x))

        all_nodes = sorted(list(nodes_set), key=_sort_key)
        matrix_df = pd.DataFrame(index=all_nodes, columns=all_nodes, dtype=float)

        val_idx = 0 if metric == 'mean' else 1
        for (src, dst), stats in temporal_profile.items():
            val = stats[val_idx] if isinstance(stats, (tuple, list)) else stats
            try:
                matrix_df.loc[src, dst] = float(val) if val is not None else float('nan')
            except Exception:
                pass

        fig, ax = plt.subplots(figsize=(10, 7))
        sns.heatmap(
            matrix_df,
            annot=False,
            fmt='.1f',
            cmap='YlOrRd',
            cbar_kws={'label': 'Gemiddelde duur (sec)' if metric == 'mean' else 'Standaarddeviatie (sec)'},
            ax=ax
        )

        chart_title = title or f"{self.report_name} - Temporaal profiel"
        ax.set_title(chart_title)
        ax.set_xlabel(x_label)
        ax.set_ylabel(y_label)

        fig.tight_layout()

        target_file = output_path or self.output_file('temporal_profile_heatmap', extension='svg')
        fig.savefig(target_file, format='svg', bbox_inches='tight')
        plt.close(fig)

        return matrix_df

        
        #pm4py.sasave_process_cube(process_cube, self.output_file('process_cube'), format='csv')