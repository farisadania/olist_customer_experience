'''Tests which order and delivery factors are associated with low review scores.

Inputs:
    One-row-per-order customer-experience metrics.
Outputs:
    Unadjusted low-review rates with confidence intervals and adjusted odds ratios.
'''

import logging
import math

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.stats.multitest import multipletests


logger = logging.getLogger(__name__)

CUSTOMER_EXPERIENCE_ASSOCIATION_COLUMNS = [
    "analysis",
    "factor",
    "group",
    "reference_group",
    "eligible_orders",
    "low_review_orders",
    "low_review_rate_percent",
    "rate_ci_lower_percent",
    "rate_ci_upper_percent",
    "model_orders",
    "adjusted_odds_ratio",
    "odds_ratio_ci_lower",
    "odds_ratio_ci_upper",
    "p_value",
    "q_value",
]

MINIMUM_CATEGORY_MODEL_ORDERS = 100

FACTOR_DEFINITIONS = [
    {
        "key": "late_delivery",
        "factor": "Late delivery",
        "definition": "Late versus on-time delivered orders with valid delivery timestamps.",
        "reference_group": "On time",
    },
    {
        "key": "delivery_time",
        "factor": "Delivery time",
        "definition": (
            "Purchase-to-arrival time grouped into quartiles; Q1 is shortest and "
            "the last quartile is longest."
        ),
        "reference_group": "Q1 (lowest)",
    },
    {
        "key": "freight_cost",
        "factor": "Freight costs",
        "definition": (
            "Total order freight grouped into quartiles; Q1 is lowest and the last "
            "quartile is highest."
        ),
        "reference_group": "Q1 (lowest)",
    },
    {
        "key": "seller_count",
        "factor": "Number of sellers",
        "definition": "Orders with one seller compared with multiple sellers.",
        "reference_group": "1 seller",
    },
    {
        "key": "product_category",
        "factor": "Product category",
        "definition": "The order's main product category.",
        "reference_group": None,
    },
    {
        "key": "installments",
        "factor": "Number of installments",
        "definition": (
            "One installment compared with multiple installments; zero or missing "
            "counts are excluded."
        ),
        "reference_group": "1 installment",
    },
    {
        "key": "order_value",
        "factor": "Order value",
        "definition": (
            "Total item value plus total freight, grouped into quartiles; Q1 is "
            "lowest and the last quartile is highest."
        ),
        "reference_group": "Q1 (lowest)",
    },
    {
        "key": "review_response_delay",
        "factor": "Review response delay",
        "definition": (
            "Time between review creation and seller response, grouped into "
            "quartiles; Q1 is shortest and the last quartile is longest."
        ),
        "reference_group": "Q1 (lowest)",
    },
]


def _require_columns(dataframe, required_columns):
    logger.info("Checking required columns for association analysis.")
    missing_columns = [
        column for column in required_columns if column not in dataframe.columns
    ]
    if missing_columns:
        raise ValueError(
            "customer_experience_metrics is missing required columns: "
            f"{missing_columns}"
        )


def _quartile_groups(values):
    '''Creates ordered quartile labels while collapsing tied quantile cut points.'''
    logger.info("Grouping a numeric association factor into quartiles.")
    numeric_values = pd.to_numeric(values, errors="coerce")
    result = pd.Series(pd.NA, index=values.index, dtype="string")
    observed_values = numeric_values.dropna()
    if observed_values.empty:
        return result

    edges = observed_values.quantile([0, 0.25, 0.5, 0.75, 1]).drop_duplicates()
    if len(edges) == 1:
        result.loc[observed_values.index] = "All observed values"
        return result

    bins = pd.cut(
        numeric_values,
        bins=edges.to_numpy(),
        include_lowest=True,
        duplicates="drop",
    )
    categories = bins.cat.categories
    labels = {}
    for index, interval in enumerate(categories):
        if len(categories) == 1:
            label = "All observed values"
        elif index == 0:
            label = f"Q{index + 1} (lowest)"
        elif index == len(categories) - 1:
            label = f"Q{index + 1} (highest)"
        else:
            label = f"Q{index + 1}"
        labels[interval] = label
    grouped = bins.cat.rename_categories(labels).astype("string")
    result.loc[observed_values.index] = grouped.loc[observed_values.index]
    return result


def _wilson_interval(successes, sample_size):
    '''Returns a two-sided 95% Wilson score interval for a binomial rate.'''
    logger.debug("Calculating a Wilson confidence interval.")
    if sample_size <= 0:
        raise ValueError("A Wilson interval requires at least one observation.")
    if successes < 0 or successes > sample_size:
        raise ValueError("Success count must be between zero and the sample size.")

    z_score = 1.959963984540054
    observed_rate = successes / sample_size
    adjustment = 1 + z_score**2 / sample_size
    center = (
        observed_rate + z_score**2 / (2 * sample_size)
    ) / adjustment
    half_width = (
        z_score
        * math.sqrt(
            observed_rate * (1 - observed_rate) / sample_size
            + z_score**2 / (4 * sample_size**2)
        )
        / adjustment
    )
    return (center - half_width) * 100, (center + half_width) * 100


def _make_factor_data(cohort):
    '''Builds category and quartile predictors for the eligible review cohort.'''
    logger.info("Preparing candidate factors for low-review association analysis.")
    features = {}

    late_flags = pd.to_numeric(cohort["late_delivery_flag"], errors="coerce")
    late_delivery = pd.Series(pd.NA, index=cohort.index, dtype="string")
    late_delivery.loc[late_flags.eq(0)] = "On time"
    late_delivery.loc[late_flags.eq(1)] = "Late"
    features["late_delivery"] = late_delivery

    delivery_time = pd.to_numeric(cohort["delivery_time_days"], errors="coerce")
    delivery_time = delivery_time.where(delivery_time.ge(0))
    features["delivery_time"] = _quartile_groups(delivery_time)

    freight_cost = pd.to_numeric(cohort["total_freight_value"], errors="coerce")
    freight_cost = freight_cost.where(freight_cost.ge(0))
    features["freight_cost"] = _quartile_groups(freight_cost)

    seller_counts = pd.to_numeric(cohort["seller_count"], errors="coerce")
    valid_seller_counts = seller_counts.ge(0) & seller_counts.mod(1).eq(0)
    seller_counts = seller_counts.where(valid_seller_counts)
    seller_groups = pd.Series(pd.NA, index=cohort.index, dtype="string")
    seller_groups.loc[seller_counts.eq(0)] = "No seller records"
    seller_groups.loc[seller_counts.eq(1)] = "1 seller"
    seller_groups.loc[seller_counts.gt(1)] = "2+ sellers"
    features["seller_count"] = seller_groups

    product_categories = (
        cohort["main_product_category"]
        .astype("string")
        .str.strip()
        .replace("", pd.NA)
        .fillna("Missing category")
    )
    features["product_category"] = product_categories

    installments = pd.to_numeric(cohort["max_installments"], errors="coerce")
    valid_installments = installments.ge(1) & installments.mod(1).eq(0)
    installments = installments.where(valid_installments)
    installment_groups = pd.Series(pd.NA, index=cohort.index, dtype="string")
    installment_groups.loc[installments.eq(1)] = "1 installment"
    installment_groups.loc[installments.gt(1)] = "2+ installments"
    features["installments"] = installment_groups

    item_values = pd.to_numeric(cohort["total_item_value"], errors="coerce")
    freight_values = pd.to_numeric(cohort["total_freight_value"], errors="coerce")
    order_values = item_values + freight_values
    valid_order_values = (
        item_values.ge(0) & freight_values.ge(0) & order_values.ge(0)
    )
    order_values = order_values.where(valid_order_values)
    features["order_value"] = _quartile_groups(order_values)

    review_created = pd.to_datetime(
        cohort["latest_review_creation_date"],
        errors="coerce",
        utc=True,
    )
    review_answered = pd.to_datetime(
        cohort["latest_review_answer_timestamp"],
        errors="coerce",
        utc=True,
    )
    response_delay = (
        review_answered - review_created
    ).dt.total_seconds() / 86400
    response_delay = response_delay.where(response_delay.ge(0))
    features["review_response_delay"] = _quartile_groups(response_delay)

    return pd.DataFrame(features, index=cohort.index)


def _comparison_rows(factor_data, low_review_flags):
    '''Calculates unadjusted rates and Wilson intervals for each factor group.'''
    logger.info("Calculating unadjusted group rates and confidence intervals.")
    rows = []
    factor_summaries = []
    cohort_size = len(low_review_flags)

    for definition in FACTOR_DEFINITIONS:
        factor_key = definition["key"]
        factor_values = factor_data[factor_key]
        eligible_mask = factor_values.notna()
        eligible_count = int(eligible_mask.sum())
        factor_summaries.append(
            {
                **definition,
                "eligible_orders": eligible_count,
                "excluded_orders": cohort_size - eligible_count,
                "group_count": int(factor_values.loc[eligible_mask].nunique()),
            }
        )
        observed = pd.DataFrame(
            {
                "group": factor_values.loc[eligible_mask].astype("string"),
                "low_review": low_review_flags.loc[eligible_mask].astype("int64"),
            }
        )
        for group_label, group in observed.groupby("group", sort=False):
            eligible_orders = int(len(group))
            low_review_orders = int(group["low_review"].sum())
            rate = low_review_orders / eligible_orders * 100
            interval_lower, interval_upper = _wilson_interval(
                low_review_orders,
                eligible_orders,
            )
            rows.append(
                {
                    "analysis": "unadjusted",
                    "factor": definition["factor"],
                    "group": str(group_label),
                    "reference_group": "",
                    "eligible_orders": eligible_orders,
                    "low_review_orders": low_review_orders,
                    "low_review_rate_percent": rate,
                    "rate_ci_lower_percent": interval_lower,
                    "rate_ci_upper_percent": interval_upper,
                    "model_orders": None,
                    "adjusted_odds_ratio": None,
                    "odds_ratio_ci_lower": None,
                    "odds_ratio_ci_upper": None,
                    "p_value": None,
                    "q_value": None,
                }
            )
    return rows, factor_summaries


def _rare_product_category_grouping(factor_data):
    '''Combines rare observed categories for stable regression estimates.'''
    product_categories = factor_data["product_category"].copy()
    category_counts = product_categories.value_counts()
    rare_categories = category_counts.loc[
        category_counts < MINIMUM_CATEGORY_MODEL_ORDERS
    ].index
    product_categories.loc[product_categories.isin(rare_categories)] = (
        "Other or missing (<100 eligible orders)"
    )
    return product_categories


def _fit_adjusted_model(factor_data, low_review_flags, customer_clusters):
    '''Fits a multivariable logistic regression with factor-specific contrasts.'''
    logger.info("Fitting adjusted logistic regression for low-review outcomes.")
    model_factors = factor_data.copy()
    model_factors["product_category"] = _rare_product_category_grouping(
        factor_data
    )
    model_frame = model_factors.copy()
    model_frame["_low_review"] = low_review_flags.astype("int64")
    model_frame["_customer_cluster"] = customer_clusters
    model_frame = model_frame.dropna(
        subset=[
            *[definition["key"] for definition in FACTOR_DEFINITIONS],
            "_customer_cluster",
        ]
    )
    if model_frame.empty:
        raise ValueError(
            "No eligible reviewed delivered orders have complete values for all "
            "association-model factors."
        )
    if model_frame["_low_review"].nunique() != 2:
        raise ValueError(
            "Adjusted logistic regression requires both low-review and other "
            "eligible review outcomes in the complete-case sample."
        )
    cluster_codes, cluster_labels = pd.factorize(
        model_frame["_customer_cluster"],
        sort=True,
    )
    if len(cluster_labels) < 2:
        raise ValueError(
            "Cluster-robust regression requires at least two unique customers."
        )

    design_columns = {}
    coefficient_definitions = []
    factor_coefficients = {}
    reference_groups = {}

    for factor_index, definition in enumerate(FACTOR_DEFINITIONS):
        factor_key = definition["key"]
        values = model_frame[factor_key].astype("string")
        levels = sorted(values.unique().tolist())
        if len(levels) < 2:
            reference_groups[definition["factor"]] = (
                levels[0] if levels else None
            )
            factor_coefficients[factor_key] = []
            continue

        preferred_reference = definition["reference_group"]
        if factor_key == "product_category":
            preferred_reference = values.value_counts().idxmax()
        reference = (
            preferred_reference
            if preferred_reference in levels
            else values.value_counts().idxmax()
        )
        reference_groups[definition["factor"]] = reference
        factor_coefficients[factor_key] = []

        for level_index, level in enumerate(
            item for item in levels if item != reference
        ):
            column_name = f"factor_{factor_index}_level_{level_index}"
            design_columns[column_name] = values.eq(level).astype("float64")
            coefficient_definitions.append(
                {
                    "column": column_name,
                    "factor_key": factor_key,
                    "factor": definition["factor"],
                    "group": level,
                    "reference_group": reference,
                }
            )
            factor_coefficients[factor_key].append(column_name)

    if not design_columns:
        raise ValueError(
            "Adjusted logistic regression requires variation in at least one factor."
        )

    design = pd.DataFrame(design_columns, index=model_frame.index)
    design = sm.add_constant(design, has_constant="add")
    if np.linalg.matrix_rank(design.to_numpy()) < design.shape[1]:
        raise ValueError(
            "Adjusted logistic regression cannot estimate the listed factors "
            "because their design matrix is rank-deficient."
        )
    fitted_model = sm.GLM(
        model_frame["_low_review"],
        design,
        family=sm.families.Binomial(),
    ).fit(
        maxiter=100,
        cov_type="cluster",
        cov_kwds={"groups": cluster_codes},
    )
    if not fitted_model.converged:
        raise RuntimeError(
            "Adjusted logistic regression did not converge; no association "
            "estimates were produced."
        )

    confidence_intervals = fitted_model.conf_int()
    coefficient_p_values = [
        float(fitted_model.pvalues[item["column"]])
        for item in coefficient_definitions
    ]
    if coefficient_p_values:
        adjusted_q_values = multipletests(
            coefficient_p_values,
            method="fdr_bh",
        )[1]
    else:
        adjusted_q_values = []

    model_rows = []
    for index, definition in enumerate(coefficient_definitions):
        column = definition["column"]
        coefficient = float(fitted_model.params[column])
        confidence_lower = float(confidence_intervals.loc[column, 0])
        confidence_upper = float(confidence_intervals.loc[column, 1])
        try:
            odds_ratio = math.exp(coefficient)
            odds_ratio_lower = math.exp(confidence_lower)
            odds_ratio_upper = math.exp(confidence_upper)
        except OverflowError as error:
            raise RuntimeError(
                "Adjusted logistic regression produced an unbounded odds ratio "
                f"for {definition['factor']} / {definition['group']}."
            ) from error
        if not all(
            math.isfinite(value)
            for value in (odds_ratio, odds_ratio_lower, odds_ratio_upper)
        ):
            raise RuntimeError(
                "Adjusted logistic regression produced a non-finite odds ratio "
                f"for {definition['factor']} / {definition['group']}."
            )

        group_mask = model_frame[definition["factor_key"]].eq(
            definition["group"]
        )
        group_orders = int(group_mask.sum())
        low_review_orders = int(model_frame.loc[group_mask, "_low_review"].sum())
        interval_lower, interval_upper = _wilson_interval(
            low_review_orders,
            group_orders,
        )
        model_rows.append(
            {
                "analysis": "adjusted_logistic_regression",
                "factor": definition["factor"],
                "group": definition["group"],
                "reference_group": definition["reference_group"],
                "eligible_orders": group_orders,
                "low_review_orders": low_review_orders,
                "low_review_rate_percent": (
                    low_review_orders / group_orders * 100
                ),
                "rate_ci_lower_percent": interval_lower,
                "rate_ci_upper_percent": interval_upper,
                "model_orders": int(len(model_frame)),
                "adjusted_odds_ratio": odds_ratio,
                "odds_ratio_ci_lower": odds_ratio_lower,
                "odds_ratio_ci_upper": odds_ratio_upper,
                "p_value": coefficient_p_values[index],
                "q_value": float(adjusted_q_values[index]),
            }
        )

    non_estimable_factors = [
        definition["factor"]
        for definition in FACTOR_DEFINITIONS
        if not factor_coefficients[definition["key"]]
    ]
    model_summary = {
        "target_orders": int(len(low_review_flags)),
        "target_low_review_orders": int(low_review_flags.sum()),
        "model_orders": int(len(model_frame)),
        "model_low_review_orders": int(model_frame["_low_review"].sum()),
        "excluded_orders": int(len(low_review_flags) - len(model_frame)),
        "customer_clusters": int(len(cluster_labels)),
        "category_minimum_orders": MINIMUM_CATEGORY_MODEL_ORDERS,
        "reference_groups": reference_groups,
        "non_estimable_factors": non_estimable_factors,
    }
    return model_rows, model_summary


def build_customer_experience_associations(datasets, customer_experience_metrics):
    '''Compares low-review rates across candidate factors and adjusts for others.

    Unadjusted groups receive two-sided 95% Wilson confidence intervals. The
    adjusted logistic model reports customer-clustered odds ratios and Wald
    confidence intervals; its coefficient p-values are corrected using
    Benjamini-Hochberg FDR.

    Args:
        datasets: Mapping containing the customers DataFrame used for clustering.
        customer_experience_metrics: One-row-per-order output from
            build_customer_experience_metrics.

    Returns:
        A dictionary containing factor-level comparisons, model estimates,
        sample summaries, and definitions.

    Raises:
        ValueError: If required fields or eligible binary review outcomes are absent.
        RuntimeError: If the logistic regression fails to converge or is unbounded.
    '''
    logger.info("Building low-review association analysis.")
    if "customers" not in datasets:
        raise ValueError("Required dataset is missing: customers")
    _require_columns(
        datasets["customers"],
        ["customer_id", "customer_unique_id"],
    )
    required_columns = [
        "customer_id",
        "low_review_flag",
        "late_delivery_flag",
        "delivery_time_days",
        "total_freight_value",
        "seller_count",
        "main_product_category",
        "max_installments",
        "total_item_value",
        "latest_review_creation_date",
        "latest_review_answer_timestamp",
    ]
    _require_columns(customer_experience_metrics, required_columns)
    customer_lookup = datasets["customers"][
        ["customer_id", "customer_unique_id"]
    ].dropna(subset=["customer_id"])
    if customer_lookup["customer_id"].duplicated().any():
        raise ValueError(
            "customers.customer_id must be unique for clustered association analysis."
        )

    low_review_flags = pd.to_numeric(
        customer_experience_metrics["low_review_flag"],
        errors="coerce",
    )
    invalid_outcomes = low_review_flags.notna() & ~low_review_flags.isin([0, 1])
    if invalid_outcomes.any():
        raise ValueError("low_review_flag must contain only 0, 1, or missing values.")
    eligible_mask = low_review_flags.isin([0, 1])
    if not eligible_mask.any():
        raise ValueError(
            "No delivered orders with valid review scores are eligible for "
            "low-review association analysis."
        )

    cohort = customer_experience_metrics.loc[eligible_mask].copy()
    outcome = low_review_flags.loc[eligible_mask].astype("int64")
    customer_clusters = cohort["customer_id"].map(
        customer_lookup.set_index("customer_id")["customer_unique_id"]
    )
    factor_data = _make_factor_data(cohort)
    comparison_rows, factor_summaries = _comparison_rows(factor_data, outcome)
    model_rows, model_summary = _fit_adjusted_model(
        factor_data,
        outcome,
        customer_clusters,
    )
    summary_rows = comparison_rows + model_rows

    return {
        "summary_rows": summary_rows,
        "comparison_rows": comparison_rows,
        "model_rows": model_rows,
        "factor_summaries": factor_summaries,
        "model_summary": model_summary,
        "factor_definitions": FACTOR_DEFINITIONS,
        "overall_low_review_rate_percent": (
            int(outcome.sum()) / int(len(outcome)) * 100
        ),
        "overall_low_review_ci_percent": _wilson_interval(
            int(outcome.sum()),
            int(len(outcome)),
        ),
    }
