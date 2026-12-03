'''Calculates order-level customer-experience measures and summary metrics.

Inputs:
    The source customer table and one-row-per-order analytical DataFrame.
Outputs:
    An order-level metrics DataFrame and an overall metric summary.
'''

import html
import logging
import math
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
def _render_donut_chart(
    chart_id,
    title,
    primary_label,
    primary_count,
    secondary_label,
    secondary_count,
    denominator,
    primary_color,
):
    '''Renders an accessible two-part SVG donut chart with its population counts.

    Args:
        chart_id: Unique HTML identifier for the chart title and description.
        title: Visible heading for the chart.
        primary_label: Name of the highlighted population.
        primary_count: Count in the highlighted population.
        secondary_label: Name of the comparison population.
        secondary_count: Count in the comparison population.
        denominator: Total eligible records represented in the chart.
        primary_color: SVG stroke color for the highlighted population.

    Returns:
        HTML markup for one chart card, including a legend and population note.
    '''
    logger.info("Rendering %s donut chart.", chart_id)
    proportion = primary_count / denominator if denominator else 0
    percent = proportion * 100
    circumference = 2 * math.pi * 48
    primary_arc = circumference * proportion
    secondary_arc = circumference - primary_arc
    safe_id = html.escape(chart_id, quote=True)
    safe_title = html.escape(title)
    safe_primary_label = html.escape(primary_label)
    safe_secondary_label = html.escape(secondary_label)
    display_percent = f"{percent:.2f}%" if denominator else "N/A"
    return "".join(
        [
            '<article class="metric-visualization">',
            f'<h3>{safe_title}</h3>',
            '<svg class="metric-donut" viewBox="0 0 160 160" role="img" '
            f'aria-labelledby="{safe_id}-title {safe_id}-description">',
            f'<title id="{safe_id}-title">{safe_title}</title>',
            f'<desc id="{safe_id}-description">{primary_count:,} {safe_primary_label} '
            f"and {secondary_count:,} {safe_secondary_label}, out of {denominator:,} eligible records.</desc>",
            '<circle class="metric-donut-track" cx="80" cy="80" r="48"></circle>',
            '<circle class="metric-donut-primary" cx="80" cy="80" r="48" '
            f'stroke="{html.escape(primary_color, quote=True)}" '
            f'stroke-dasharray="{primary_arc:.2f} {secondary_arc:.2f}" '
            'transform="rotate(-90 80 80)"></circle>',
            f'<text class="metric-donut-value" x="80" y="77">{display_percent}</text>',
            '<text class="metric-donut-caption" x="80" y="99">of eligible</text>',
            "</svg>",
            '<ul class="metric-legend">',
            f'<li><span class="metric-swatch" style="background:{html.escape(primary_color, quote=True)}"></span>'
            f"{safe_primary_label}: {primary_count:,}</li>",
            f'<li><span class="metric-swatch metric-swatch-secondary"></span>'
            f"{safe_secondary_label}: {secondary_count:,}</li>",
            f"<li>{denominator:,} eligible records</li>",
            "</ul>",
            "</article>",
        ]
    )


@_log_exceptions
def _render_metric_bar(metric, scale_maximum, scale_label, color, population_label):
    '''Renders one metric as an accessible horizontal bar with its own scale.

    Args:
        metric: Summary record for the metric.
        scale_maximum: Value represented by the full bar width.
        scale_label: Visible explanation of the bar's scale.
        color: Bar color.
        population_label: Population represented by the observation count.

    Returns:
        HTML markup for one metric bar card.
    '''
    metric_name = metric["metric"]
    logger.info("Rendering %s metric bar.", metric_name)
    value = metric["value"]
    if value is None:
        formatted_value = "N/A"
        fill_percent = 0
    else:
        if metric["unit"] == "percent":
            formatted_value = f"{value:.2f}%"
        elif metric["unit"] == "days":
            formatted_value = f"{value:.2f} days"
        else:
            formatted_value = f"{value:.2f} / 5"
        fill_percent = min(max(value / scale_maximum * 100, 0), 100)

    if metric["numerator"] is not None and metric["denominator"] is not None:
        population_count = (
            f'{metric["numerator"]:,} / {metric["denominator"]:,} '
            f"{population_label}"
        )
    else:
        population_count = (
            f'{metric["sample_size"]:,} {population_label}'
            if metric["sample_size"] is not None
            else f"No eligible {population_label}"
        )

    safe_name = html.escape(metric_name)
    safe_value = html.escape(formatted_value)
    safe_scale = html.escape(scale_label)
    safe_population_count = html.escape(population_count)
    aria_label = html.escape(
        f"{metric_name}: {formatted_value}; scale {scale_label}",
        quote=True,
    )
    return "".join(
        [
            '<article class="metric-bar-card">',
            f"<h4>{safe_name}</h4>",
            f'<strong class="metric-bar-value">{safe_value}</strong>',
            f'<div class="metric-bar-track" role="img" aria-label="{aria_label}">',
            f'<span class="metric-bar-fill" style="width:{fill_percent:.2f}%;'
            f'background-color:{html.escape(color, quote=True)}"></span>',
            "</div>",
            f'<p class="metric-bar-scale muted">Scale: {safe_scale}</p>',
            f'<p class="metric-bar-population muted">{safe_population_count}</p>',
            "</article>",
        ]
    )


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
    summary_by_name = {metric["metric"]: metric for metric in summary}
    visualizations = []
    if "On-time delivery rate" in summary_by_name:
        on_time = summary_by_name["On-time delivery rate"]
        late = summary_by_name["Late-delivery rate"]
        visualizations.append(
            _render_donut_chart(
                "delivery-timeliness",
                "Delivered-order timeliness",
                "On time",
                on_time["numerator"] or 0,
                "Late",
                late["numerator"] or 0,
                on_time["denominator"] or 0,
                "#2563eb",
            )
        )
    if "Low-review rate" in summary_by_name:
        low_review = summary_by_name["Low-review rate"]
        denominator = low_review["denominator"] or 0
        numerator = low_review["numerator"] or 0
        visualizations.append(
            _render_donut_chart(
                "review-outcomes",
                "Delivered-order review outcomes",
                "Low review (1-2)",
                numerator,
                "Review score 3-5",
                denominator - numerator,
                denominator,
                "#dc2626",
            )
        )

    day_metric_names = (
        "Average delivery delay",
        "Delivery time from purchase to arrival",
    )
    available_day_values = [
        summary_by_name[name]["value"]
        for name in day_metric_names
        if name in summary_by_name and summary_by_name[name]["value"] is not None
    ]
    day_scale_maximum = max(available_day_values, default=0) or 1
    bar_specs = [
        ("Average review score", 5, "0-5 points", "#7c3aed", "reviewed delivered orders"),
        ("Cancellation rate", 100, "0-100%", "#d97706", "orders with a known status"),
        (
            "Average delivery delay",
            day_scale_maximum,
            f"0-{day_scale_maximum:.2f} days",
            "#d97706",
            "late delivered orders",
        ),
        (
            "Delivery time from purchase to arrival",
            day_scale_maximum,
            f"0-{day_scale_maximum:.2f} days",
            "#2563eb",
            "delivered orders with both timestamps",
        ),
        (
            "Freight value share of order value",
            100,
            "0-100%",
            "#0891b2",
            "orders with valid order and freight values",
        ),
        (
            "Repeat-order rate",
            100,
            "0-100%",
            "#059669",
            "unique customer IDs",
        ),
    ]
    metric_bars = [
        _render_metric_bar(
            summary_by_name[metric_name],
            scale_maximum,
            scale_label,
            color,
            population_label,
        )
        for (
            metric_name,
            scale_maximum,
            scale_label,
            color,
            population_label,
        ) in bar_specs
        if metric_name in summary_by_name
    ]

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
    if visualizations:
        sections.extend(
            [
                "<h3>Delivery and review distributions</h3>",
                '<div class="metric-visualizations">',
                "".join(visualizations),
                "</div>",
            ]
        )
    if metric_bars:
        sections.extend(
            [
                "<h3>Additional customer-experience metrics</h3>",
                '<p class="muted">Each bar uses a scale appropriate to its unit. '
                "The two delivery-time averages share a days scale, while percentage "
                "metrics and review scores use separate scales.</p>",
                '<div class="metric-bar-grid">',
                "".join(metric_bars),
                "</div>",
            ]
        )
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
