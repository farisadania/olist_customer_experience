'''Compares customer-experience measures across order and seller groups.

Inputs:
    Source order items and the one-row-per-order customer-experience metrics.
Outputs:
    Group-level metric summaries with eligible counts and rate denominators.
'''

import logging
from functools import wraps

import pandas as pd


logger = logging.getLogger(__name__)

CUSTOMER_EXPERIENCE_ANALYSIS_COLUMNS = [
    "dimension",
    "group",
    "order_count",
    "low_review_count",
    "reviewed_delivered_orders",
    "low_review_rate_percent",
    "average_review_score",
    "on_time_orders",
    "delivery_comparison_orders",
    "on_time_rate_percent",
    "late_orders",
    "late_delivery_rate_percent",
    "cancelled_orders",
    "known_status_orders",
    "cancellation_rate_percent",
    "average_delay_days",
    "late_orders_with_valid_delay",
    "average_delivery_time_days",
    "delivered_orders_with_timestamps",
    "average_freight_share_percent",
    "orders_with_valid_freight_values",
    "repeat_customers",
    "customers",
    "repeat_customer_rate_percent",
]

DIMENSION_DEFINITIONS = [
    {
        "dimension": "Product category",
        "definition": "Orders are assigned to their main product category.",
    },
    {
        "dimension": "Seller",
        "definition": (
            "An order is counted once for each seller represented in its item rows. "
            "Seller groups therefore overlap and their order counts should not be summed."
        ),
    },
    {
        "dimension": "Customer state",
        "definition": "State recorded for the customer associated with the order.",
    },
    {
        "dimension": "Delivery status",
        "definition": "The order status recorded in the source orders table.",
    },
    {
        "dimension": "Freight-cost range",
        "definition": (
            "Quartile-based ranges of total order freight value. Repeated quantile "
            "boundaries are collapsed; missing values are shown separately."
        ),
    },
    {
        "dimension": "Payment type",
        "definition": "The main payment type selected for the order.",
    },
    {
        "dimension": "Order-value range",
        "definition": (
            "Quartile-based ranges of total item value plus total freight value. "
            "Repeated quantile boundaries are collapsed; missing values are shown separately."
        ),
    },
    {
        "dimension": "Maximum installments",
        "definition": "Exact maximum installment count recorded for the order.",
    },
]


def _log_exceptions(function):
    '''Adds consistent execution and exception logging to analysis functions.

    Args:
        function: Function whose execution should be logged.

    Returns:
        A wrapped function that logs and re-raises processing errors.
    '''
    logger.info("Configuring exception logging for %s.", function.__name__)

    @wraps(function)
    def wrapper(*args, **kwargs):
        logger.info("Running %s.", function.__name__)
        try:
            return function(*args, **kwargs)
        except Exception:
            logger.exception("%s failed", function.__name__)
            raise

    return wrapper


@_log_exceptions
def _require_columns(dataframe, table_name, required_columns):
    '''Raises a clear error if an analysis input is missing required columns.

    Args:
        dataframe: DataFrame to validate.
        table_name: Input name used in the error message.
        required_columns: Required column names.

    Returns:
        None.
    '''
    logger.info("Checking required columns for %s.", table_name)
    missing_columns = [
        column for column in required_columns if column not in dataframe.columns
    ]
    if missing_columns:
        raise ValueError(f"{table_name} is missing required columns: {missing_columns}")


@_log_exceptions
def _quantile_ranges(values):
    '''Assigns data-driven quartile ranges while tolerating repeated values.

    Args:
        values: Numeric values to divide into up to four groups.

    Returns:
        A string Series containing interval labels or "Missing".
    '''
    logger.info("Creating quartile-based ranges.")
    numeric_values = pd.to_numeric(values, errors="coerce")
    labels = pd.Series("Missing", index=values.index, dtype="string")
    observed_values = numeric_values.dropna()
    if observed_values.empty:
        return labels

    # Collapse tied quantile edges so small or highly discrete samples remain usable.
    edges = observed_values.quantile([0, 0.25, 0.5, 0.75, 1]).drop_duplicates()
    if len(edges) == 1:
        labels.loc[observed_values.index] = (
            f"All observed values equal {edges.iloc[0]:g}"
        )
        return labels

    intervals = pd.cut(
        numeric_values,
        bins=edges.to_numpy(),
        include_lowest=True,
        duplicates="drop",
    )
    labels.loc[numeric_values.notna()] = intervals.loc[
        numeric_values.notna()
    ].astype("string")
    return labels


def _rate(numerator, denominator):
    logger.debug("Calculating grouped rate.")
    return numerator / denominator * 100 if denominator else None


def _summarize_group(dimension, group_label, group):
    '''Calculates metric values and eligible counts for one analysis group.

    Args:
        dimension: Human-readable dimension name.
        group_label: Group label within that dimension.
        group: Order-grain metrics for the group.

    Returns:
        A dictionary containing metric values, counts, and denominators.
    '''
    logger.debug("Summarizing %s group %s.", dimension, group_label)
    low_review_flags = pd.to_numeric(group["low_review_flag"], errors="coerce")
    reviewed = low_review_flags.notna()
    reviewed_delivered_orders = int(reviewed.sum())
    low_review_count = int(low_review_flags.loc[reviewed].sum())
    review_scores = pd.to_numeric(group["latest_review_score"], errors="coerce")

    on_time_flags = pd.to_numeric(group["on_time_delivery_flag"], errors="coerce")
    delivery_comparison_orders = int(on_time_flags.notna().sum())
    on_time_orders = int(on_time_flags.sum(skipna=True))
    late_flags = pd.to_numeric(group["late_delivery_flag"], errors="coerce")
    late_orders = int(late_flags.sum(skipna=True))

    cancellation_flags = pd.to_numeric(group["cancellation_flag"], errors="coerce")
    known_status_orders = int(cancellation_flags.notna().sum())
    cancelled_orders = int(cancellation_flags.sum(skipna=True))

    delivery_delay_days = pd.to_numeric(group["delivery_delay_days"], errors="coerce")
    late_delays = delivery_delay_days.loc[delivery_delay_days.gt(0)]
    delivery_time_days = pd.to_numeric(group["delivery_time_days"], errors="coerce")
    freight_shares = pd.to_numeric(
        group["freight_share_of_order_value"],
        errors="coerce",
    ).dropna()

    customer_order_counts = (
        group.dropna(subset=["customer_unique_id"])
        .groupby("customer_unique_id", sort=False)["order_id"]
        .nunique()
    )
    customers = int(customer_order_counts.size)
    repeat_customers = int(customer_order_counts.gt(1).sum())

    return {
        "dimension": dimension,
        "group": group_label,
        "order_count": int(group["order_id"].nunique()),
        "low_review_count": low_review_count,
        "reviewed_delivered_orders": reviewed_delivered_orders,
        "low_review_rate_percent": _rate(
            low_review_count,
            reviewed_delivered_orders,
        ),
        "average_review_score": (
            float(review_scores.loc[reviewed].mean())
            if reviewed_delivered_orders
            else None
        ),
        "on_time_orders": on_time_orders,
        "delivery_comparison_orders": delivery_comparison_orders,
        "on_time_rate_percent": _rate(
            on_time_orders,
            delivery_comparison_orders,
        ),
        "late_orders": late_orders,
        "late_delivery_rate_percent": _rate(
            late_orders,
            delivery_comparison_orders,
        ),
        "cancelled_orders": cancelled_orders,
        "known_status_orders": known_status_orders,
        "cancellation_rate_percent": _rate(
            cancelled_orders,
            known_status_orders,
        ),
        "average_delay_days": (
            float(late_delays.mean()) if not late_delays.empty else None
        ),
        "late_orders_with_valid_delay": int(late_delays.count()),
        "average_delivery_time_days": (
            float(delivery_time_days.mean())
            if delivery_time_days.notna().any()
            else None
        ),
        "delivered_orders_with_timestamps": int(delivery_time_days.notna().sum()),
        "average_freight_share_percent": (
            float(freight_shares.mean() * 100) if not freight_shares.empty else None
        ),
        "orders_with_valid_freight_values": int(freight_shares.count()),
        "repeat_customers": repeat_customers,
        "customers": customers,
        "repeat_customer_rate_percent": _rate(repeat_customers, customers),
    }


@_log_exceptions
def _summarize_dimension(dimension, group_column, dataframe):
    '''Builds sorted group summaries for one descriptive-analysis dimension.

    Args:
        dimension: Human-readable dimension name.
        group_column: Column containing the group's label.
        dataframe: Order-grain metrics with the grouping column.

    Returns:
        Summary records sorted by order count, largest groups first.
    '''
    logger.info("Summarizing customer-experience groups by %s.", dimension)
    grouping_frame = dataframe.copy()
    grouping_frame["_analysis_group"] = (
        grouping_frame[group_column].astype("string").fillna("Missing")
    )
    rows = [
        _summarize_group(dimension, str(group_label), group)
        for group_label, group in grouping_frame.groupby(
            "_analysis_group",
            sort=False,
            observed=True,
        )
    ]
    return sorted(rows, key=lambda row: (-row["order_count"], row["group"]))


@_log_exceptions
def build_customer_experience_analysis(datasets, customer_experience_metrics):
    '''Compares customer-experience outcomes across defined order groups.

    Rates use metric-specific eligible populations. Repeat-customer rates are
    calculated within each group using distinct customer_unique_id values.

    Args:
        datasets: Mapping containing source items and customers DataFrames.
        customer_experience_metrics: One-row-per-order output from
            build_customer_experience_metrics.

    Returns:
        A dictionary containing group summary rows and dimension definitions.

    Raises:
        ValueError: If required input tables or columns are missing or order keys
            are duplicated.
    '''
    logger.info("Building grouped customer-experience analysis.")
    if "items" not in datasets or "customers" not in datasets:
        missing_tables = [
            table for table in ("items", "customers") if table not in datasets
        ]
        raise ValueError(f"Required datasets are missing: {missing_tables}")

    _require_columns(
        datasets["items"],
        "items",
        ["order_id", "seller_id"],
    )
    _require_columns(
        datasets["customers"],
        "customers",
        ["customer_id", "customer_unique_id"],
    )
    required_metric_columns = [
        "order_id",
        "customer_id",
        "order_status",
        "main_product_category",
        "customer_state",
        "main_payment_type",
        "max_installments",
        "total_item_value",
        "total_freight_value",
        "latest_review_score",
        "low_review_flag",
        "on_time_delivery_flag",
        "late_delivery_flag",
        "cancellation_flag",
        "delivery_delay_days",
        "delivery_time_days",
        "freight_share_of_order_value",
    ]
    _require_columns(
        customer_experience_metrics,
        "customer_experience_metrics",
        required_metric_columns,
    )
    if customer_experience_metrics["order_id"].isna().any():
        raise ValueError("customer_experience_metrics.order_id cannot contain null values.")
    if customer_experience_metrics["order_id"].duplicated().any():
        raise ValueError("customer_experience_metrics.order_id must be unique.")

    customer_lookup = datasets["customers"][
        ["customer_id", "customer_unique_id"]
    ].dropna(subset=["customer_id"])
    if customer_lookup["customer_id"].duplicated().any():
        raise ValueError("customers.customer_id must be unique for grouped analysis.")

    # Attach the stable customer identity used by repeat-order comparisons.
    analysis_orders = customer_experience_metrics.copy()
    customer_unique_lookup = customer_lookup.set_index("customer_id")[
        "customer_unique_id"
    ]
    analysis_orders["customer_unique_id"] = analysis_orders["customer_id"].map(
        customer_unique_lookup
    )
    analysis_orders["_freight_range"] = _quantile_ranges(
        analysis_orders["total_freight_value"]
    )
    order_value = (
        pd.to_numeric(analysis_orders["total_item_value"], errors="coerce")
        + pd.to_numeric(analysis_orders["total_freight_value"], errors="coerce")
    )
    analysis_orders["_order_value_range"] = _quantile_ranges(order_value)
    analysis_orders["_installment_group"] = (
        pd.to_numeric(analysis_orders["max_installments"], errors="coerce")
        .astype("Int64")
        .astype("string")
        .fillna("Missing")
    )

    dimension_inputs = [
        ("Product category", "main_product_category", analysis_orders),
        ("Customer state", "customer_state", analysis_orders),
        ("Delivery status", "order_status", analysis_orders),
        ("Freight-cost range", "_freight_range", analysis_orders),
        ("Payment type", "main_payment_type", analysis_orders),
        ("Order-value range", "_order_value_range", analysis_orders),
        ("Maximum installments", "_installment_group", analysis_orders),
    ]

    # Expand distinct order-seller pairs; multi-seller orders intentionally overlap.
    seller_orders = (
        datasets["items"][["order_id", "seller_id"]]
        .dropna(subset=["seller_id"])
        .drop_duplicates(["order_id", "seller_id"])
        .merge(
            analysis_orders,
            how="inner",
            on="order_id",
            validate="many_to_one",
            sort=False,
        )
    )
    dimension_inputs.insert(1, ("Seller", "seller_id", seller_orders))

    summary_rows = []
    for dimension, group_column, dataframe in dimension_inputs:
        summary_rows.extend(
            _summarize_dimension(dimension, group_column, dataframe)
        )

    return {
        "summary_rows": summary_rows,
        "dimension_definitions": DIMENSION_DEFINITIONS,
        "overall_summary": _summarize_group(
            "Overall",
            "All orders",
            analysis_orders,
        ),
    }
