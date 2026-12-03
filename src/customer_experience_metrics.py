'''Calculates order-level customer-experience measures and summary metrics.

Inputs:
    The source customer table and one-row-per-order analytical DataFrame.
Outputs:
    An order-level metrics DataFrame and an overall metric summary.
'''

import html
import logging
from functools import wraps

import pandas as pd


logger = logging.getLogger(__name__)


def _log_exceptions(function):
    '''Adds consistent execution and exception logging to metric functions.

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
    '''Raises a clear error when required source or order columns are absent.

    Args:
        dataframe: DataFrame to validate.
        table_name: Table name used in the error message.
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
def _nullable_indicator(dataframe, column_name, eligible_mask, positive_mask):
    '''Creates an integer indicator that remains missing outside its population.

    Args:
        dataframe: DataFrame whose index defines the indicator index.
        column_name: Name used for execution logging.
        eligible_mask: Rows where the indicator can be calculated.
        positive_mask: Rows that meet the indicator's positive condition.

    Returns:
        A nullable integer Series containing 1, 0, or missing values.
    '''
    logger.info("Creating nullable indicator %s.", column_name)
    indicator = pd.Series(pd.NA, index=dataframe.index, dtype="Int64")
    eligible_mask = eligible_mask.fillna(False)
    positive_mask = positive_mask.fillna(False)
    indicator.loc[eligible_mask] = positive_mask.loc[eligible_mask].astype("int64")
    return indicator


@_log_exceptions
def _summary_row(
    metric,
    value,
    unit,
    definition,
    numerator=None,
    denominator=None,
    sample_size=None,
):
    '''Builds one serializable summary record for the report.

    Args:
        metric: Human-readable metric name.
        value: Calculated result, or None when no records are eligible.
        unit: Display unit such as percent, days, or score.
        definition: Population and calculation used for the result.
        numerator: Optional event count for a rate.
        denominator: Optional population count for a rate.
        sample_size: Number of observations used for a mean.

    Returns:
        A dictionary used by the report renderer.
    '''
    logger.info("Preparing summary row for %s.", metric)
    if value is None or pd.isna(value):
        normalized_value = None
    else:
        normalized_value = float(value)
    return {
        "metric": metric,
        "value": normalized_value,
        "unit": unit,
        "definition": definition,
        "numerator": numerator,
        "denominator": denominator,
        "sample_size": sample_size,
    }


@_log_exceptions
def render_customer_experience_metrics_report(summary, metrics_dataset_link):
    '''Renders the overall metric results for the project HTML report.

    Args:
        summary: Summary metric records produced by build_customer_experience_metrics.
        metrics_dataset_link: Relative path to the downloadable order-level metrics CSV.

    Returns:
        HTML markup for the customer-experience metrics tab.
    '''
    logger.info("Rendering the customer-experience metrics tab.")
    table_rows = []
    for metric in summary:
        value = metric["value"]
        if value is None:
            formatted_value = "N/A"
        elif metric["unit"] == "percent":
            formatted_value = f"{value:.2f}%"
        elif metric["unit"] == "days":
            formatted_value = f"{value:.2f} days"
        else:
            formatted_value = f"{value:.2f} / 5"

        if metric["numerator"] is not None and metric["denominator"] is not None:
            records_used = (
                f'{metric["numerator"]:,} / {metric["denominator"]:,}'
            )
        else:
            records_used = f'{metric["sample_size"]:,} records'
        table_rows.append(
            "<tr>"
            f"<td>{html.escape(metric['metric'])}</td>"
            f"<td>{html.escape(formatted_value)}</td>"
            f"<td>{html.escape(records_used)}</td>"
            f"<td>{html.escape(metric['definition'])}</td>"
            "</tr>"
        )

    table_html = (
        "<div class=\"table-scroll\"><table><thead><tr>"
        "<th>Metric</th><th>Result</th><th>Numerator / denominator or records used</th>"
        "<th>Definition</th></tr></thead><tbody>"
        f"{''.join(table_rows)}"
        "</tbody></table></div>"
    )
    sections = [
        "<h2>Customer Experience Metrics</h2>",
        '<p class="muted">Overall descriptive metrics calculated from the order-level dataset. '
        "Each result uses the eligible population stated in its definition; unavailable "
        "results are shown as N/A.</p>",
        '<p class="muted">Delivery and review measures use delivered orders. Cancellation '
        "uses orders with a known status. Repeat-order rate is calculated at the "
        "customer_unique_id level. These summaries describe associations and outcomes; "
        "they do not establish causes.</p>",
    ]
    if metrics_dataset_link:
        sections.append(
            f'<p><a href="{html.escape(metrics_dataset_link, quote=True)}" download>'
            "Download order-level customer-experience metrics CSV</a></p>"
        )
    sections.extend(
        [
            table_html,
            '<p class="muted">The downloadable order-level metrics table supports analysis; '
            "it is not a prediction-ready dataset.</p>"
        ]
    )
    return "".join(sections)


@_log_exceptions
def build_customer_experience_metrics(datasets, order_level_dataset):
    '''Creates customer-experience measures for each order and overall summaries.

    Rate denominators are limited to records with the values needed for that
    metric. Delivery delay is the average positive lateness among late deliveries;
    freight share is the mean per-order share of freight in item-plus-freight cost.

    Args:
        datasets: Mapping containing the customers DataFrame.
        order_level_dataset: One-row-per-order analytical DataFrame.

    Returns:
        A tuple of the order-level metrics DataFrame and summary metric records.

    Raises:
        ValueError: If required columns are absent or order/customer keys are duplicated.
    '''
    logger.info("Building order-level and overall customer-experience metrics.")
    if "customers" not in datasets:
        raise ValueError("Required dataset is missing: customers")
    customers = datasets["customers"]
    _require_columns(
        customers,
        "customers",
        ["customer_id", "customer_unique_id"],
    )
    required_order_columns = [
        "order_id",
        "customer_id",
        "order_status",
        "latest_review_score",
        "order_purchase_timestamp",
        "order_delivered_customer_date",
        "order_estimated_delivery_date",
        "total_item_value",
        "total_freight_value",
    ]
    _require_columns(order_level_dataset, "order_level_dataset", required_order_columns)

    if order_level_dataset["order_id"].isna().any():
        raise ValueError("order_level_dataset.order_id cannot contain null values.")
    if order_level_dataset["order_id"].duplicated().any():
        raise ValueError("order_level_dataset.order_id must be unique.")
    customer_key = customers["customer_id"].dropna()
    if customer_key.duplicated().any():
        raise ValueError("customers.customer_id must be unique for repeat-customer metrics.")

    # Keep the original order columns and append derived values for later analysis.
    metrics = order_level_dataset.copy()
    statuses = (
        metrics["order_status"].astype("string").str.strip().str.casefold()
    )
    delivered = statuses.eq("delivered").fillna(False)
    valid_status = statuses.notna()
    cancelled = statuses.isin(["canceled", "cancelled"]).fillna(False)

    scores = pd.to_numeric(metrics["latest_review_score"], errors="coerce")
    valid_score = (
        scores.between(1, 5) & scores.mod(1).eq(0)
    ).fillna(False)
    reviewed_delivered = delivered & valid_score
    low_review = scores.le(2).fillna(False)
    metrics["low_review_flag"] = _nullable_indicator(
        metrics,
        "low_review_flag",
        reviewed_delivered,
        low_review,
    )
    metrics["cancellation_flag"] = _nullable_indicator(
        metrics,
        "cancellation_flag",
        valid_status,
        cancelled,
    )

    # Compare arrival to estimate only for delivered orders with both timestamps.
    purchase_dates = pd.to_datetime(
        metrics["order_purchase_timestamp"],
        errors="coerce",
    )
    arrival_dates = pd.to_datetime(
        metrics["order_delivered_customer_date"],
        errors="coerce",
    )
    estimated_dates = pd.to_datetime(
        metrics["order_estimated_delivery_date"],
        errors="coerce",
    )
    delivery_comparison = (
        delivered & arrival_dates.notna() & estimated_dates.notna()
    ).fillna(False)
    delivery_delay_days = pd.Series(
        float("nan"),
        index=metrics.index,
        dtype="float64",
    )
    delivery_delay_days.loc[delivery_comparison] = (
        arrival_dates.loc[delivery_comparison]
        - estimated_dates.loc[delivery_comparison]
    ).dt.total_seconds() / 86400
    metrics["delivery_delay_days"] = delivery_delay_days
    on_time = delivery_comparison & delivery_delay_days.le(0)
    late = delivery_comparison & delivery_delay_days.gt(0)
    metrics["on_time_delivery_flag"] = _nullable_indicator(
        metrics,
        "on_time_delivery_flag",
        delivery_comparison,
        on_time,
    )
    metrics["late_delivery_flag"] = _nullable_indicator(
        metrics,
        "late_delivery_flag",
        delivery_comparison,
        late,
    )

    # Calculate purchase-to-arrival duration for delivered orders with both dates.
    delivery_time_eligible = (
        delivered & purchase_dates.notna() & arrival_dates.notna()
    ).fillna(False)
    delivery_time_days = pd.Series(
        float("nan"),
        index=metrics.index,
        dtype="float64",
    )
    delivery_time_days.loc[delivery_time_eligible] = (
        arrival_dates.loc[delivery_time_eligible]
        - purchase_dates.loc[delivery_time_eligible]
    ).dt.total_seconds() / 86400
    metrics["delivery_time_days"] = delivery_time_days

    # Freight share uses the combined item and freight cost as order value.
    item_value = pd.to_numeric(metrics["total_item_value"], errors="coerce")
    freight_value = pd.to_numeric(metrics["total_freight_value"], errors="coerce")
    order_value = item_value + freight_value
    freight_eligible = (
        item_value.notna() & freight_value.notna() & order_value.gt(0)
    ).fillna(False)
    freight_share = pd.Series(
        float("nan"),
        index=metrics.index,
        dtype="float64",
    )
    freight_share.loc[freight_eligible] = (
        freight_value.loc[freight_eligible]
        / order_value.loc[freight_eligible]
    )
    metrics["freight_share_of_order_value"] = freight_share

    # Repeat-customer identity uses customer_unique_id, not customer_id.
    customer_lookup = customers[["customer_id", "customer_unique_id"]]
    unique_ids = metrics["customer_id"].map(
        customer_lookup.set_index("customer_id")["customer_unique_id"]
    )
    customer_order_counts = unique_ids.dropna().value_counts()
    repeat_customer = unique_ids.map(customer_order_counts).gt(1).fillna(False)
    repeat_eligible = unique_ids.notna()
    metrics["repeat_customer_flag"] = _nullable_indicator(
        metrics,
        "repeat_customer_flag",
        repeat_eligible,
        repeat_customer,
    )

    # Summaries use explicit populations so missing data does not silently alter rates.
    reviewed_count = int(reviewed_delivered.sum())
    low_review_count = int((reviewed_delivered & low_review).sum())
    delivery_comparison_count = int(delivery_comparison.sum())
    on_time_count = int(on_time.sum())
    late_count = int(late.sum())
    cancellation_population = int(valid_status.sum())
    cancellation_count = int((valid_status & cancelled).sum())
    delivery_time_count = int(delivery_time_eligible.sum())
    freight_count = int(freight_eligible.sum())
    known_customer_ids = int(unique_ids.nunique(dropna=True))
    repeat_customer_ids = int(
        unique_ids.loc[repeat_customer].nunique(dropna=True)
    )

    summary = [
        _summary_row(
            "Low-review rate",
            low_review_count / reviewed_count * 100 if reviewed_count else None,
            "percent",
            "Delivered orders with valid integer review scores; low review means score 1 or 2.",
            low_review_count,
            reviewed_count,
        ),
        _summary_row(
            "Average review score",
            scores.loc[reviewed_delivered].mean() if reviewed_count else None,
            "score",
            "Mean valid review score among delivered orders with a score.",
            sample_size=reviewed_count,
        ),
        _summary_row(
            "On-time delivery rate",
            on_time_count / delivery_comparison_count * 100
            if delivery_comparison_count
            else None,
            "percent",
            "Delivered orders arriving on or before the estimated delivery timestamp.",
            on_time_count,
            delivery_comparison_count,
        ),
        _summary_row(
            "Late-delivery rate",
            late_count / delivery_comparison_count * 100
            if delivery_comparison_count
            else None,
            "percent",
            "Delivered orders arriving after the estimated delivery timestamp.",
            late_count,
            delivery_comparison_count,
        ),
        _summary_row(
            "Cancellation rate",
            cancellation_count / cancellation_population * 100
            if cancellation_population
            else None,
            "percent",
            "Cancelled orders divided by orders with a known status.",
            cancellation_count,
            cancellation_population,
        ),
        _summary_row(
            "Average delivery delay",
            delivery_delay_days.loc[late].mean() if late_count else None,
            "days",
            "Mean positive lateness among delivered orders arriving after the estimate.",
            sample_size=late_count,
        ),
        _summary_row(
            "Delivery time from purchase to arrival",
            delivery_time_days.loc[delivery_time_eligible].mean()
            if delivery_time_count
            else None,
            "days",
            "Mean elapsed days from purchase to arrival for delivered orders with both timestamps.",
            sample_size=delivery_time_count,
        ),
        _summary_row(
            "Freight value share of order value",
            freight_share.loc[freight_eligible].mean() * 100
            if freight_count
            else None,
            "percent",
            "Mean per-order freight share: freight divided by item value plus freight, for orders with a positive combined value.",
            sample_size=freight_count,
        ),
        _summary_row(
            "Repeat-order rate",
            repeat_customer_ids / known_customer_ids * 100
            if known_customer_ids
            else None,
            "percent",
            "Distinct customer_unique_id values with more than one order, divided by distinct customer_unique_id values with at least one order.",
            repeat_customer_ids,
            known_customer_ids,
        ),
    ]
    return metrics, summary
