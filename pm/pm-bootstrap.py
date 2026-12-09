import os
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from statsmodels.stats.multitest import multipletests
from scipy.stats import chi2_contingency, bootstrap


# Pad naar je CSV-bestand
SOURCE_FILE_REVIEW_STRATEGY = "pm/data/strategy_review_answer_result_VALID.csv"
SOURCE_FILE_REVIEW_STRATEGY_ALL = "pm/data/strategy_review_answer_result_ALL.csv"
SOURCE_FILE_SEQUENCING_STRATEGY = "pm/data/strategy_sequencing_answer_result_VALID.csv"
SOURCE_FILE_SEQUENCING_STRATEGY_ALL = "pm/data/strategy_sequencing_answer_result_ALL.csv"
SOURCE_FILE_TIMEMANAGMENT_STRATEGY = "data/strategy_timemanagement_result_VALID.csv"
SCOREGROUP_MAPPING_L_H = {"A": "L", "B": "L", "C": "N", "D": "H", "E": "H"}

# reads the CSV file, adds numeric score_group_num and score_group_l_h columns, and returns a pandas DataFrame
def read_csv(file_path):
    try:
        df = pd.read_csv(file_path, sep=";", encoding="utf-8")
        # add numeric group_score_rel column
        df["score_group_l_h"] = df["score_group_rel"].map(SCOREGROUP_MAPPING_L_H)

        print(f"CSV-bestand '{file_path}' succesvol ingelezen.")
        return df
    except FileNotFoundError:
        print(f"Fout: Het bestand '{file_path}' is niet gevonden.")
        return None
    except pd.errors.ParserError:
        print(f"Fout: Er is een probleem met het parseren van het bestand '{file_path}'.")
        return None
    except Exception as e:
        print(f"Er is een onverwachte fout opgetreden: {e}")
        return None

# calculate transition statistics for an event log, including absolute frequency, case frequency, and case coverage percentage
# only for statistics, not for bootstrap analysis
def get_transition_statistics(data, case_id_col, activity_col, group_col=None):

    if case_id_col is None or case_id_col not in data.columns:
        raise ValueError(f"case_id_col '{case_id_col}' is niet aanwezig.")
    if activity_col is None or activity_col not in data.columns:
        raise ValueError(f"activity_col '{activity_col}' is niet aanwezig.")
    if group_col is not None and group_col not in data.columns:
        raise ValueError(f"group_col '{group_col}' is niet aanwezig.")
        
    data = data.copy()
    # Tijdstip converteren en events sorteren
    data["tijdstip"] = pd.to_datetime(data["tijdstip"])
    data = data.sort_values(
        [case_id_col, "tijdstip", "event_nr"]
    )

    # Aantal cases bepalen
    if group_col is None:
        n_cases = data[case_id_col].nunique()
    else:
        group_sizes = (
            data.groupby(group_col)[case_id_col]
            .nunique()
            .rename("n_cases")
            .reset_index()
        )

    # Directly-follows transitions maken
    data["next_activity"] = (
        data.groupby(case_id_col)[activity_col]
        .shift(-1)
    )
    transitions = data.dropna(
        subset=[activity_col, "next_activity"]
    ).copy()
    transitions["transition"] = (
        transitions[activity_col].astype(str)
        + " → "
        + transitions["next_activity"].astype(str)
    )

    # Statistieken bepalen
    if group_col is None: # zonder scoregroep

        result = (
            transitions
            .groupby("transition")
            .agg(
                absolute_frequency=("transition", "size"),
                case_frequency=(case_id_col, "nunique")
            )
            .reset_index()
        )

        result["n_cases"] = n_cases

    else: # statistieken per scoregroep

        result = (
            transitions
            .groupby([group_col, "transition"])
            .agg(
                absolute_frequency=("transition", "size"),
                case_frequency=(case_id_col, "nunique")
            )
            .reset_index()
        )

        result = result.merge(
            group_sizes,
            on=group_col,
            how="left"
        )

    # Case coverage
    result["case_coverage_pct"] = (
        result["case_frequency"]
        / result["n_cases"]
        * 100
    )

    return result

# prepare the data for bootstrap analysis, creating a matrix indicating both whether (has_<transition>) and how often (count_<transition>) each transition occurs in a case
def prepare_case_transition_data(data, case_id_col=None, activity_col=None, group_col=None):
    if case_id_col is None or case_id_col not in data.columns:
        raise ValueError(f"case_id_col '{case_id_col}' is niet aanwezig.")
    if activity_col is None or activity_col not in data.columns:
        raise ValueError(f"activity_col '{activity_col}' is niet aanwezig.")
    if group_col is None or group_col not in data.columns:
        raise ValueError(f"group_col '{group_col}' is niet aanwezig.")

    data = data.copy()
    # Events ordenen
    data["tijdstip"] = pd.to_datetime(data["tijdstip"])
    data = data.sort_values(
        [case_id_col, "tijdstip", "event_nr"]
    )

    # Transitions maken
    data["next_activity"] = (
        data.groupby(case_id_col)[activity_col]
        .shift(-1)
    )
    transitions = data.dropna(
        subset=[activity_col, "next_activity"]
    ).copy()

    transitions["transition"] = (
        transitions[activity_col].astype(str)
        + " → "
        + transitions["next_activity"].astype(str)
    )

    # Transitie matrix maken (aantallen en 0/1)
    counts = pd.crosstab(
        transitions[case_id_col],
        transitions["transition"]
    )
    has_matrix = (counts > 0).astype(int)

    # Veilige kolomnamen
    formatted_cols = [
        col.lower()
           .replace(" → ", "_")
           .replace(" ", "_")
        for col in counts.columns
    ]

    has_matrix.columns = ["has_" + col for col in formatted_cols]
    count_matrix = counts.copy()
    count_matrix.columns = ["count_" + col for col in formatted_cols]

    # Beide kolommen naast elkaar in de matrix
    combined_cols = []
    for h_col, c_col in zip(has_matrix.columns, count_matrix.columns):
        combined_cols.extend([h_col, c_col])

    transition_matrix = pd.concat([has_matrix, count_matrix], axis=1)[combined_cols]

    # Case-informatie
    case_info = (
        data[
            [case_id_col, group_col]
        ]
        .drop_duplicates(case_id_col)
        .set_index(case_id_col)
    )

    # Terugjoinen, Ook cases zonder transition meenemen
    case_data = case_info.join(
        transition_matrix,
        how="left"
    )
    # Ontbrekende transitions = 0
    transition_cols = [
        col for col in case_data.columns
        if col.startswith("has_") or col.startswith("count_")
    ]
    case_data[transition_cols] = (
        case_data[transition_cols]
        .fillna(0)
        .astype(int)
    )

    # Tel het aantal events per case + terugjoinen
    event_counts = (
        data.groupby(case_id_col)
        .size()
        .rename("n_events")
    )
    case_data = case_data.merge(
        event_counts,
        on=case_id_col,
        how="left"
    )
    # toevoegen aantal transitions per case
    case_data["n_transitions"] = case_data["n_events"] - 1 

    # Bereken de relatieve frequentie per transition (rel_<transition>) als percentage van het aantal transitions per case
    count_columns = [
        col for col in case_data.columns
        if col.startswith("count_")
    ]
    for col in count_columns:
        relative_col = col.replace("count_", "rel_", 1)

        case_data[relative_col] = (
            case_data[col] / case_data["n_transitions"]
        ).where(case_data["n_transitions"] > 0)

    return case_data.reset_index()

# bootstrap case coverage (i.o. case frequency)of all transitions, grouped by group_col, returning mean and confidence intervals for each transition
def bootstrap_case_transitions(case_data, group_col, transition_col_prefix="has_", n_boot=5000, confidence=0.95, random_state=42, method="percentile"):

    if group_col not in case_data.columns:
        raise ValueError(f"Kolom '{group_col}' bestaat niet. Beschikbare kolommen: {case_data.columns.tolist()}")   

    # determine all transition columns, marked with "has_" or "count_"
    transition_cols = [
        col for col in case_data.columns
        if col.startswith(transition_col_prefix)
    ]

    results = []

    # bootstrap results per group
    for group, group_data in case_data.groupby(group_col):
        values = group_data[transition_cols].to_numpy()
        n_cases = len(group_data)

        observed = values.mean(axis=0) * 100 # get mean observed coverage

        # bootstrap confidence interval via scipy.stats.bootstrap
        boot_res = bootstrap(
            (values,),
            np.mean,
            axis=0,
            confidence_level=confidence,
            n_resamples=n_boot,
            random_state=random_state,
            method=method
        )

        lower = boot_res.confidence_interval.low * 100
        upper = boot_res.confidence_interval.high * 100

        for j, transition in enumerate(transition_cols):

            results.append({
                group_col: group,
                "transition": transition,
                "n_cases": n_cases,
                "case_frequency": int(
                    values[:, j].sum()
                ),
                "observed_mean": observed[j],
                "ci_lower_pct": lower[j],
                "ci_upper_pct": upper[j]
            })

    return pd.DataFrame(results)

# plot diagram of case coverage per group with confidence intervals and sort order. Saves results as svg in output_dir
def plot_bootstrap_transition(bootstrap_results, transition, group_col="score_group_l_h", sort_order=None, output_dir="results"):
    df_plot = bootstrap_results[bootstrap_results["transition"] == transition].copy()
    if df_plot.empty:
        raise ValueError(f"Geen gegevens gevonden voor transitie '{transition}' in bootstrap_results.")


    if sort_order is not None:
        df_plot[group_col] = pd.Categorical(
            df_plot[group_col],
            categories=sort_order,
            ordered=True
        )
        df_plot = df_plot.sort_values(group_col)
    else:
        # Sorteer alfabetisch
        df_plot = df_plot.sort_values(group_col)

    # Bereken asymmetrische error bars voor errorbar plot
    # yerr moet afwijkingen ten opzichte van de mean zijn: [y - lower, upper - y]
    y = df_plot["observed_mean"].to_numpy()
    lower = df_plot["ci_lower_pct"].to_numpy()
    upper = df_plot["ci_upper_pct"].to_numpy()
    yerr = [np.maximum(0, y - lower), np.maximum(0, upper - y)]

    os.makedirs(output_dir, exist_ok=True)
    file_path = os.path.join(output_dir, f"bootstrap_{transition}.svg")

    fig, ax = plt.subplots(figsize=(8, 5))

    # Error bars met markers
    ax.errorbar(
        df_plot[group_col],
        y,
        yerr=yerr,
        fmt="-o",
        color="#1f77b4",
        ecolor="#1f77b4",
        elinewidth=1.5,
        capsize=5,
        capthick=1.5,
        label="Bootstrap resultaten frequentie (95% CI)"
    )

    # Shaded confidence band voor extra duidelijkheid
    ax.fill_between(
        df_plot[group_col],
        lower,
        upper,
        color="#1f77b4",
        alpha=0.15
    )

    #ax.set_title(f"Case frequentie per scoregroep: {transition}", fontsize=13, pad=12)
    ax.set_xlabel("Scoregroep", fontsize=11)
    label = "Case coverage (%)" if transition.startswith("has_") else "Absolute frequency (count)"
    ax.set_ylabel(label, fontsize=11)
    ax.set_xticks(df_plot[group_col].unique())
    ax.grid(True, linestyle="--", alpha=0.5)
    ax.legend(loc="best")
    plt.tight_layout()

    fig.savefig(file_path, format="svg")
    plt.close(fig)

    print(f"Grafiek succesvol opgeslagen in: {file_path}")
    return file_path

# returns a new dataframe with p_fdr and p_fdr_formatted columns added to the original dataframe
def add_fdr_correction(df_results, p_col="p_value", alpha=0.05):
    df_results["p_fdr"] = multipletests(
        df_results[p_col],
        alpha=alpha, # significantieniveau
        method="fdr_bh"
    )[1]
    # store formatted p-values for better readability
    df_results["p_fdr_formatted"] = df_results["p_fdr"].apply(lambda x: f"{x:.6f}")
    return df_results

def bootstrap_with_chi_squared(df, activity_col, relevant_transitions, transition_col_prefix="has_", toetsfase_filter=None, toetssize_filter=None, group_col="score_group_l_h", group_selected_values=["L", "H"]):
    print (f"Original data: {len(df)} rows, {df['resultaat_id'].nunique()} unique cases, {df[group_col].nunique()} unique groups in '{group_col}'")
    df = df[df[group_col].isin(group_selected_values)].copy()  # filter for group_col e.g. score_group_l_h in ["L", "H"]
    if toetsfase_filter is not None:
        df = df[df["toets_fase"] == toetsfase_filter].copy()  # filter for toets_fase e.g. 1
    if toetssize_filter is not None:
        df = df[df["toets_size"] == toetssize_filter].copy()  # filter for toets_size e.g. "S" (for small)
    print (f"Filtered data: {len(df)} rows, {df['resultaat_id'].nunique()} unique cases, {df[group_col].nunique()} unique groups in '{group_col}'")
    
    case_data = prepare_case_transition_data(df, case_id_col="resultaat_id", activity_col=activity_col, group_col=group_col)
    case_data.to_csv(f"pm/results/case_data_{group_col}_{transition_col_prefix}{activity_col}.csv", index=False, sep=";", decimal=",")
    bootstrap_results = bootstrap_case_transitions(case_data, group_col=group_col, transition_col_prefix=transition_col_prefix, n_boot=5000)
    bootstrap_results.to_csv(f"pm/results/bootstrap_results_{group_col}_{transition_col_prefix}{activity_col}.csv", index=False, sep=";", decimal=",")

    for transition in relevant_transitions:
        item = "cases" if transition_col_prefix == "has_" else "events"
        print (f"Number of {item} for transition '{transition}': {case_data[transition].sum()} (out of {len(case_data)} cases)")
        plot_bootstrap_transition(bootstrap_results, transition=transition, group_col=group_col, sort_order=group_selected_values, output_dir=f"pm\\results\\{group_col}\\{transition_col_prefix}{activity_col}")

    if transition_col_prefix == "has_":
        results = []
        for transition in relevant_transitions:
            # create kruistabel per transition (count) and score_group_l_h
            contingency_table = pd.crosstab(
                case_data[group_col],
                case_data[transition]
            )
            chi2, p, dof, expected = chi2_contingency(contingency_table, correction=False) # avoid Yates' correction for continuity to stick with Pearson's chi-squared test

            # 2. Totale steekproefgrootte N (som van alle cellen in de tabel)
            N = np.sum(contingency_table)

            # 3. Bereken de correlatiecoëfficiënt r (Phi-coëfficiënt)
            r = np.sqrt(chi2 / N)

            # 3. richting bepalen +/-
            # .loc['H', 1] pakt exact het aantal High-achievers met patroon=1
            prop_H = contingency_table.loc["H", 1] / contingency_table.loc["H"].sum()
            prop_N = contingency_table.loc["L", 1] / contingency_table.loc["L"].sum()

            # 4. Richting bepalen: als High een lagere proportie heeft dan Low, wordt r negatief
            if prop_H < prop_N:
                r = -r

            results.append({
                "transition": transition,
                "chi2": chi2,
                "dof": dof,
                "r": r,
                "p_value": p
            })

            print(f"Contingency Table for transition '{transition}':")
            print(contingency_table)
            # print("Expected Frequencies:")
            # print(expected)

        df_results = add_fdr_correction(pd.DataFrame(results), p_col="p_value", alpha=0.05)

        for idx, row in df_results.iterrows():
            print("--------------------------------------------------")
            print(f"Chi-squared test for transition '{row['transition']}':")
            print(f"Chi2 statistic: {row['chi2']}, p-value: {row['p_value']}, r-value: {row['r']}, degrees of freedom: {row['dof']}")
            print(f"FDR-corrected p-value: {row['p_fdr_formatted']} ({row['p_fdr']}) - Significant" if row['p_fdr'] < 0.05 else f"FDR-corrected p-value: {row['p_fdr_formatted']} ({row['p_fdr']}) - Not significant")
    else:
        # count transitions
        rel_columns = [
            col for col in case_data.columns
            if col.startswith("rel_") and col.replace("rel_", "count_", 1) in relevant_transitions
        ]

        results = []

        # Loop through rel_ transition cols
        for col in rel_columns:
            result = {"transitie": col}
            group_data = {}

            # Loop through scoregroup and bootstrap avg relative frequency values
            for group in group_selected_values:
                values = case_data.loc[
                    case_data[group_col] == group, col
                ].dropna().to_numpy()

                group_data[group] = values

                if len(values) < 2:
                    result[f"{group}_avg"] = np.nan
                    result[f"{group}_BI_upper"] = np.nan
                    result[f"{group}_BI_lower"] = np.nan
                    continue

                ci = bootstrap(
                    (values,),
                    np.mean,
                    n_resamples=5000,
                    confidence_level=0.95,
                    method="percentile",
                    random_state=42
                ).confidence_interval

                result[f"{group}_avg"] = values.mean()
                result[f"{group}_BI_upper"] = ci.high
                result[f"{group}_BI_lower"] = ci.low
            
            results.append(result)

        bootstrap_results = pd.DataFrame(results)
        print(bootstrap_results.round(3))

# bootstrap average of a numeric column (check_col) for two groups (group_selected_values) in a dataframe, returning mean and confidence intervals for each group
def bootstrap_avg_other(df, check_col, group_col="score_group_l_h", group_selected_values=["L", "H"]):

    if group_col not in df.columns:
        raise ValueError(f"Kolom '{group_col}' bestaat niet. Beschikbare kolommen: {df.columns.tolist()}")   

    if check_col not in df.columns:
        raise ValueError(f"Kolom '{check_col}' bestaat niet. Beschikbare kolommen: {df.columns.tolist()}")   

    # define relevant columns for case data and filter
    columns = [
        "resultaat_id",
        "vraagnr",
        check_col,
        group_col,
    ]
    case_data = df[columns].drop_duplicates().reset_index(drop=True)
    # drop empty or NaN values in check_col
    case_data = case_data[case_data[check_col].notna()].copy()

    # convert col to numeric, handling commas and dots
    case_data[check_col] = (
        case_data[check_col]
        .str.replace(",", ".")
        .astype(float)
    ) 

    filtered_data = case_data[case_data[group_col].isin(group_selected_values)].copy() 
    results = []
    for group, group_data in filtered_data.groupby(group_col):
        values = group_data[check_col].to_numpy()
        n_cases = len(group_data)
        observed = values.mean() # get mean percentage

        # bootstrap confidence interval via scipy.stats.bootstrap
        boot_res = bootstrap(
            (values,),
            np.mean,
            axis=0,
            confidence_level=0.95,
            n_resamples=5000,
            random_state=42,
            method="percentile"
        )

        lower = boot_res.confidence_interval.low
        upper = boot_res.confidence_interval.high 

        results.append({
            group_col: group,
            "n_cases": n_cases,           
            "observed_mean": observed,
            "ci_lower_pct": lower,
            "ci_upper_pct": upper
        })

    return pd.DataFrame(results)

# beperk de collectie tot een bepaald aantal cases per toets, nr_of_cases is hierbij de max.
def limit_or_stretch_to_equal_case_size(df, min_cases, nr_of_cases):
            
    # 1. Unieke case-toets paren ophalen (inclusief score_group_l_h)
    case_df = df[["toets_id", "resultaat_id", "score_group_l_h"]].drop_duplicates()

    # Aantal unieke cases per toets bekijken:
    #print("Unieke cases per toets_id:")
    #print(case_df.groupby("toets_id")["resultaat_id"].count())

    # filter toetsen die minder dan 30 unieke cases hebben
    valid_toetsen = case_df["toets_id"].value_counts()[lambda x: x >= min_cases].index
    case_df = case_df[case_df["toets_id"].isin(valid_toetsen)]

    target_l = int(round(nr_of_cases * 0.4))
    target_h = int(round(nr_of_cases * 0.4))
    target_n = nr_of_cases - target_l - target_h
    targets = {"L": target_l, "H": target_h, "N": target_n}

    def sample_toets(g):
        parts = []
        for label, target in targets.items():
            sub = g[g["score_group_l_h"] == label]
            if len(sub) > 0 and target > 0:
                parts.append(sub.sample(n=min(len(sub), target), random_state=42)) # pas random_state aan voor andere steekproef
        return pd.concat(parts) if parts else g.iloc[0:0]

    # Sample unieke resultaat_ids per toets_id met 40% L, 40% H, 20% N
    sampled_case_ids = (
        case_df.groupby("toets_id", group_keys=False)
        .apply(sample_toets)["resultaat_id"]
    )

    # Filter de volledige dataset op alle interacties/rijen van de geselecteerde cases
    sample = df[df["resultaat_id"].isin(sampled_case_ids)].copy()

    return sample


if __name__ == "__main__":
    ###################################################################################
    # REVIEW STRATEGIE, patronen REVIEW van en naar REVIEW 
    ###################################################################################
    df = read_csv(SOURCE_FILE_REVIEW_STRATEGY_ALL)
    
    # print(f"Voor limit_or_stretch_to_equal_case_size: Aantal rijen: {len(df)}, Aantal unieke cases: {df['resultaat_id'].nunique()}")
    # df = limit_or_stretch_to_equal_case_size(df, min_cases=40, nr_of_cases=40)
    # print(f"Na limit_or_stretch_to_equal_case_size: Aantal rijen: {len(df)}, Aantal unieke cases: {df['resultaat_id'].nunique()}")
    # print("Getrokken cases per toets:")

    # for toets_id, groep in df.groupby("toets_id"):
    #     print(f"Toets {toets_id}: {groep['resultaat_id'].nunique()} unieke cases, {len(groep)} rijen (events)")
    #     aantal_scoregroep_a = groep[groep["score_group_rel_a"] == "A"]["resultaat_id"].nunique()
    #     aantal_scoregroep_b = groep[groep["score_group_rel_a"] == "B"]["resultaat_id"].nunique()
    #     aantal_scoregroep_c = groep[groep["score_group_rel_a"] == "C"]["resultaat_id"].nunique()
    #     aantal_scoregroep_d = groep[groep["score_group_rel_a"] == "D"]["resultaat_id"].nunique()
    #     aantal_scoregroep_e = groep[groep["score_group_rel_a"] == "E"]["resultaat_id"].nunique()
    #     print (f"Scoregroep A: {aantal_scoregroep_a}, B: {aantal_scoregroep_b}, C: {aantal_scoregroep_c}, D: {aantal_scoregroep_d}, E: {aantal_scoregroep_e}")
    #     aantal_l = groep[groep["score_group_l_h"] == "L"]["resultaat_id"].nunique()
    #     aantal_h = groep[groep["score_group_l_h"] == "H"]["resultaat_id"].nunique()
    #     print (f"Scoregroep L: {aantal_l}, H: {aantal_h}")
       
    relevant_transitions = ["has_review_review", "has_view_review", "has_review_view", "has_answer_review", "has_review_answer"]
    bootstrap_with_chi_squared(df, "vraag_toestand", relevant_transitions, transition_col_prefix="has_", group_selected_values=["L", "H"]) 

    relevant_transitions = ["count_review_review", "count_view_review", "count_review_view", "count_answer_review", "count_review_answer"]
    bootstrap_with_chi_squared(df, "vraag_toestand", relevant_transitions, transition_col_prefix="count_")

    ###################################################################################
    # DOORLEZEN TOETS, patroon VIEW > VIEW in toetsfase 1
    # let op: gebruikt hier bovenstaande df
    ###################################################################################
    
    # relevant_transitions = ["has_view_view"]
    # bootstrap_with_chi_squared(df, "vraag_toestand", relevant_transitions, toetsfase_filter=1)

    # relevant_transitions = ["count_view_view"]
    # bootstrap_with_chi_squared(df, "vraag_toestand", relevant_transitions,  transition_col_prefix="count_",toetsfase_filter=1)

    ###################################################################################
    # AANPASSEN VRAAGVOLGORDE, patronen NEXT, SKIP_FORWARD en SKIP_BACK
    ###################################################################################
    # df = read_csv(SOURCE_FILE_SEQUENCING_STRATEGY_ALL)

    # print(f"Voor limit_or_stretch_to_equal_case_size: Aantal rijen: {len(df)}, Aantal unieke cases: {df['resultaat_id'].nunique()}")
    # df = limit_or_stretch_to_equal_case_size(df, min_cases=40, nr_of_cases=40)  
    # # print(f"Na limit_or_stretch_to_equal_case_size: Aantal rijen: {len(df)}, Aantal unieke cases: {df['resultaat_id'].nunique()}")

    # relevant_transitions = ["has_next_next", "has_first_skip_forward", "has_skip_forward_skip_back", "has_first_skip_back", "has_next_skip_forward", "has_next_skip_back", 
    #                         "has_skip_forward_skip_forward", "has_skip_back_skip_back", "has_skip_back_skip_forward", "has_previous_skip_back", "has_previous_skip_forward"]
    # bootstrap_with_chi_squared(df, "skip_toestand", relevant_transitions, transition_col_prefix="has_")

    # relevant_transitions = ["count_next_next", "count_first_skip_forward", "count_skip_forward_skip_back", "count_first_skip_back", "count_next_skip_forward", "count_next_skip_back", 
    #                         "count_skip_forward_skip_forward", "count_skip_back_skip_back", "count_skip_back_skip_forward", "count_previous_skip_back", "count_previous_skip_forward"]
    # bootstrap_with_chi_squared(df, "skip_toestand", relevant_transitions, transition_col_prefix="count_")

    ###################################################################################
    # TIMEMANAGEMENT STRATEGIEEN
    ###################################################################################
    # df = read_csv(SOURCE_FILE_TIMEMANAGMENT_STRATEGY)
    #df = df[df["is_open"]== True].copy()   # filter for open questions only
    #df = df[df["toets_fase"].isin([5])].copy()  # filter for toets_fase 

    # results = bootstrap_avg_other(df, check_col="tijd_op_vraag_seconden", group_col="score_group_l_h", group_selected_values=["L", "H"])
    # print(results)
    


   
    



