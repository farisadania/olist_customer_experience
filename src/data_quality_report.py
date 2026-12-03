'''Profiles dataset tables, checks data quality, and writes organized project reports.

Inputs:
    Source DataFrames, an order-level DataFrame, and customer-experience metric summaries.
Outputs:
    A quality report dictionary, four-tab project HTML report, and relationship and quality exports.
'''

import csv
import html
import json
import logging
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd

if __package__:
    from .customer_experience_metrics import render_customer_experience_metrics_report
else:
    from customer_experience_metrics import render_customer_experience_metrics_report


logger = logging.getLogger(__name__)


# Define expected unique keys for each Olist table.
PRIMARY_KEYS = {
    "orders": ["order_id"],
    "items": ["order_id", "order_item_id"],
    "payments": ["order_id", "payment_sequential"],
    "reviews": ["review_id"],
    "customers": ["customer_id"],
    "products": ["product_id"],
    "sellers": ["seller_id"],
    "category_translation": ["product_category_name"],
}

# Define relationships that should connect records across tables.
FOREIGN_KEYS = [
    ("orders", "customer_id", "customers", "customer_id"),
    ("items", "order_id", "orders", "order_id"),
    ("items", "product_id", "products", "product_id"),
    ("items", "seller_id", "sellers", "seller_id"),
    ("payments", "order_id", "orders", "order_id"),
    ("reviews", "order_id", "orders", "order_id"),
    ("products", "product_category_name", "category_translation", "product_category_name"),
]

# List date fields to profile and parse for validation.
DATE_COLUMNS = {
    "orders": [
        "order_purchase_timestamp",
        "order_approved_at",
        "order_delivered_carrier_date",
        "order_delivered_customer_date",
        "order_estimated_delivery_date",
    ],
    "reviews": ["review_creation_date", "review_answer_timestamp"],
}

# Define timestamp pairs whose order should be chronological.
DATE_ORDER_RULES = [
    ("orders", "order_purchase_timestamp", "order_approved_at"),
    ("orders", "order_approved_at", "order_delivered_carrier_date"),
    ("orders", "order_delivered_carrier_date", "order_delivered_customer_date"),
    ("reviews", "review_creation_date", "review_answer_timestamp"),
]

# Set valid numeric bounds for fields with known constraints.
NUMERIC_RANGES = {
    ("items", "price"): (0, None),
    ("items", "freight_value"): (0, None),
    ("payments", "payment_value"): (0, None),
    ("reviews", "review_score"): (1, 5),
}

ORDER_STATUSES = frozenset(
    {
        "created",
        "approved",
        "invoiced",
        "processing",
        "shipped",
        "delivered",
        "unavailable",
        "canceled",
    }
)
MAX_IMPLAUSIBLE_DELIVERY_DAYS = 90

CLEANING_DECISIONS = [
    {
        "area": "Source records",
        "recommendation": "Preserve source rows and columns during profiling.",
        "reason": "Dropping or imputing data before understanding it could hide quality issues.",
    },
    {
        "area": "Missing values",
        "recommendation": "Leave missing timestamps and scores unchanged, then use only records with the values each metric or model needs.",
        "reason": "Avoids distorting results or creating unsupported labels.",
    },
    {
        "area": "Order status",
        "recommendation": "Report cancelled orders separately and leave them out of delivery metrics.",
        "reason": "Cancelled orders were not delivered and have no delivery outcome to measure.",
    },
    {
        "area": "Review records",
        "recommendation": "Do not deduplicate on review_id alone; instead, investigate exact duplicate rows and repeated (review_id, order_id) pairs.",
        "reason": "The same review ID can occur on different orders.",
    },
    {
        "area": "Invalid values",
        "recommendation": "Investigate negative prices and delivery durations below zero or above 90 days before changing or removing records.",
        "reason": "These may be data errors or unusual valid cases; 90 days is a screening threshold, not an automatic exclusion rule.",
    },
    {
        "area": "Model predictors",
        "recommendation": "Leave review scores, review text, and review timestamps out of predictors.",
        "reason": "They reveal the outcome or information recorded after the prediction point.",
    },
]

ISSUE_DESCRIPTIONS = {
    "empty_dataset": "No rows were loaded from this file. Check that the source file contains data.",
    "duplicate_rows": "These rows match across every column, so the same complete record appears more than once.",
    "primary_key_columns_missing": "The expected ID column is missing, so rows in this table cannot be reliably identified.",
    "null_primary_key": "Some rows are missing a value that should identify them.",
    "duplicate_primary_key": "A value that should identify one row appears in multiple rows.",
    "date_column_missing": "An expected date column is missing, so its timeline cannot be checked.",
    "missing_timestamp_values": "Some timestamp values are missing and may limit timestamp-based metrics.",
    "invalid_date_values": "Some non-empty values could not be read as dates.",
    "missing_review_scores": "Some review records have no score and cannot provide a review-score outcome.",
    "delivered_orders_without_valid_review_score": "Some delivered orders have no valid review score and cannot be labeled for low-review modeling.",
    "duplicate_review_records": "A (review_id, order_id) pair appears in multiple review records.",
    "missing_order_status": "Some orders have no status, which limits cancellation and delivery-status metrics.",
    "order_status_column_missing": "The order status column is missing, so delivered and cancelled orders cannot be separated.",
    "unexpected_order_status": "Some order statuses are outside the recognized Olist status values.",
    "foreign_key_column_missing": "A relationship column is missing, so the link between these tables cannot be checked.",
    "unmatched_foreign_key": "Some values do not have a matching record in the referenced table.",
    "numeric_check_column_missing": "A numeric column needed for a value check is missing.",
    "invalid_numeric_values": "Some non-empty values could not be read as numbers.",
    "numeric_value_out_of_range": "Some numbers are outside the expected range.",
    "timestamp_order_violation": "The two dates are present, but their order conflicts with the expected event sequence.",
    "delivery_duration_out_of_range": "A purchase-to-arrival duration is negative or exceeds the 90-day review threshold.",
}


def _add_issue(
    issues,
    severity,
    table,
    check,
    count,
    columns=None,
    details=None,
    sample_rows=None,
    duplicate_key_example=None,
    sample_group_size=None,
    foreign_key_example=None,
    timestamp_example=None,
    affected_row_indices=None,
):
    '''Adds a structured data-quality finding to the issue list.

    Args:
        issues: List that receives the new finding.
        severity: Finding severity, such as "error" or "warning".
        table: Name of the dataset table associated with the finding.
        check: Name of the quality check that found the issue.
        count: Number of affected rows or columns.
        columns: Optional column names associated with the finding.
        details: Optional additional context for the finding.
        sample_rows: Optional sample records demonstrating the finding.
        duplicate_key_example: Optional duplicated primary-key values for the sample.
        sample_group_size: Total number of affected rows represented by the sample.
        foreign_key_example: Optional unmatched foreign-key value and its reference.
        timestamp_example: Optional values demonstrating an unexpected date order.
        affected_row_indices: Optional zero-based row positions for every affected record.

    Returns:
        None. The issues list is updated in place.
    '''
    logger.info("Adding %s issue for %s: %s (%s rows).", severity, table, check, count)
    # Create the required fields for this quality finding.
    issue = {
        "severity": severity,
        "table": table,
        "check": check,
        "count": int(count),
        "description": _describe_issue(check, table, columns, details),
    }
    # Add optional context only when it was provided.
    if columns:
        issue["columns"] = columns
    if details:
        issue["details"] = details
    if sample_rows:
        issue["sample_rows"] = sample_rows
    if sample_group_size is not None:
        issue["sample_group_size"] = int(sample_group_size)
    if duplicate_key_example is not None:
        issue["duplicate_key_example"] = duplicate_key_example
    if foreign_key_example is not None:
        issue["foreign_key_example"] = foreign_key_example
    if timestamp_example is not None:
        issue["timestamp_example"] = timestamp_example
    if affected_row_indices is not None:
        issue["affected_row_indices"] = affected_row_indices
    # Store the completed finding in the report's issue list.
    issues.append(issue)


def _row_positions(mask):
    '''Converts a boolean row mask into zero-based DataFrame row positions.

    Args:
        mask: Boolean pandas Series identifying rows of interest.

    Returns:
        A list of zero-based integer row positions.
    '''
    logger.info("Finding row positions for affected records.")
    return mask.to_numpy().nonzero()[0].tolist()


def _describe_issue(check, table, columns=None, details=None):
    '''Creates a plain-language explanation for a quality finding.

    Args:
        check: Name of the quality check that found the issue.
        table: Name of the affected dataset table.
        columns: Columns involved in the finding, if applicable.
        details: Additional reference-table or validation context, if available.

    Returns:
        A short explanation suitable for non-technical report readers.
    '''
    logger.info("Describing %s finding for %s.", check, table)
    # Tailor relationship and date explanations with the involved column names.
    if check == "unmatched_foreign_key":
        column = columns[0] if columns else "value"
        reference = details.replace("References ", "", 1) if details else "the related table"
        return (
            f"Some {table}.{column} values do not appear in {reference}. "
            "This may mean a related record is missing; for product categories, "
            "it can also mean no English translation is available."
        )
    if check == "timestamp_order_violation" and columns and len(columns) == 2:
        return (
            f"{columns[0]} is later than {columns[1]}, even though {columns[0]} "
            "is expected to happen first. We should verify the affected dates because "
            "these events are expected to occur in this order."
        )

    # Use the plain-language explanation associated with this check.
    return ISSUE_DESCRIPTIONS.get(
        check,
        f"A data-quality check found something to review in the {table} table.",
    )


def _format_issue_example(issue):
    '''Formats a finding's example fields or values as a short readable sentence.

    Args:
        issue: Quality finding that may contain example key or field values.

    Returns:
        A readable example description, or an empty string when no example exists.
    '''
    logger.info("Formatting example for %s finding.", issue.get("check", "unknown"))
    if issue["check"] == "missing_timestamp_values":
        return f"Missing timestamp: {', '.join(issue.get('columns', []))}."
    if issue["check"] == "missing_review_scores":
        return "review_score is missing."
    if issue["check"] == "delivered_orders_without_valid_review_score":
        return "No valid review score is linked to this delivered order."
    if issue["check"] == "unexpected_order_status":
        return issue.get("details", "Unrecognized order status.")
    if issue["check"] == "delivery_duration_out_of_range":
        return f"Duration is outside 0-{MAX_IMPLAUSIBLE_DELIVERY_DAYS} days."
    # Show the duplicate primary-key column names without exposing the key values here.
    if "duplicate_key_example" in issue:
        return ", ".join(issue["duplicate_key_example"])

    # Describe the unmatched value and the table where a match was expected.
    if "foreign_key_example" in issue:
        example = issue["foreign_key_example"]
        return (
            f"Example: {example['column']}={example['value']!r} has no match in "
            f"{example['reference']}."
        )

    # Show the two timestamp values in the unexpected order.
    if "timestamp_example" in issue:
        example = issue["timestamp_example"]
        return (
            f"Example: {example['earlier_column']}={example['earlier_value']} "
            f"is later than {example['later_column']}={example['later_value']}."
        )

    return ""


def _format_issue_description_html(issue):
    '''Adds safe emphasis to important field names in HTML descriptions.

    Args:
        issue: Quality finding containing a plain-language description.

    Returns:
        HTML-formatted description with dynamic text escaped.
    '''
    logger.info("Formatting HTML description for %s finding.", issue.get("check", "unknown"))
    # Bold the table and reference fields in unmatched-key explanations.
    if issue["check"] == "unmatched_foreign_key" and issue.get("columns"):
        source_field = f"{issue['table']}.{issue['columns'][0]}"
        reference = issue.get("foreign_key_example", {}).get("reference")
        if not reference:
            reference = issue.get("details", "").replace("References ", "", 1)
        return (
            f"Some <strong>{html.escape(source_field)}</strong> values do not appear in "
            f"<strong>{html.escape(reference)}</strong>. "
            "This may mean a related record is missing; for product categories, "
            "it can also mean no English translation is available."
        )

    # Bold the timestamp fields whose order is being checked.
    if issue["check"] == "timestamp_order_violation" and len(issue.get("columns", [])) == 2:
        earlier_column, later_column = issue["columns"]
        return (
            f"<strong>{html.escape(earlier_column)}</strong> is later than "
            f"<strong>{html.escape(later_column)}</strong>, even though "
            f"<strong>{html.escape(earlier_column)}</strong> is expected to happen first. "
            "We should verify the affected dates because these events are expected to occur in this order."
        )

    # Escape all other descriptions because they are rendered inside a table cell.
    return html.escape(issue["description"])


def _profile_column(series):
    '''Summarizes a column's type, completeness, distinct values, and basic statistics.

    Args:
        series: DataFrame column to profile.

    Returns:
        A dictionary containing the column's type, missingness, cardinality,
        and applicable numeric or categorical summaries.
    '''
    logger.info("Profiling column %s.", series.name)
    # Measure missingness and cardinality for the column.
    null_count = int(series.isna().sum())
    profile = {
        "dtype": str(series.dtype),
        "null_count": null_count,
        "missing_percent": round(null_count / len(series) * 100, 2) if len(series) else 0.0,
        "distinct_count": int(series.nunique(dropna=True)),
    }

    # Summarize numeric distributions or common values in small categories.
    if pd.api.types.is_numeric_dtype(series):
        values = pd.to_numeric(series, errors="coerce").dropna()
        if not values.empty:
            profile["numeric_summary"] = {
                "min": values.min().item() if hasattr(values.min(), "item") else values.min(),
                "median": values.median().item() if hasattr(values.median(), "item") else values.median(),
                "mean": values.mean().item() if hasattr(values.mean(), "item") else values.mean(),
                "max": values.max().item() if hasattr(values.max(), "item") else values.max(),
            }
    elif profile["distinct_count"] <= 50:
        counts = series.dropna().value_counts().head(10)
        profile["top_values"] = [
            {"value": str(value), "count": int(count)}
            for value, count in counts.items()
        ]

    return profile


def _column_or_missing(dataframe, column):
    '''Returns a table column or an aligned missing-value series when absent.

    Args:
        dataframe: Source table to inspect.
        column: Column name to retrieve.

    Returns:
        The requested Series, or an all-missing Series with the same index.
    '''
    logger.info("Reading column %s for metric readiness.", column)
    if column in dataframe.columns:
        return dataframe[column]
    return pd.Series(pd.NA, index=dataframe.index, dtype="object")


def _metric_readiness_entry(metric, eligible_records, complete_records, requirements):
    '''Summarizes required-value coverage for a proposed metric.

    Args:
        metric: Human-readable metric name.
        eligible_records: Number of records in the metric's denominator.
        complete_records: Eligible records with all required values available.
        requirements: Definition of the fields and population used.

    Returns:
        A structured metric-readiness result.
    '''
    logger.info("Summarizing data completeness for %s.", metric)
    eligible_records = int(eligible_records)
    complete_records = min(int(complete_records), eligible_records)
    incomplete_records = eligible_records - complete_records
    completeness_percent = (
        round(complete_records / eligible_records * 100, 2)
        if eligible_records
        else None
    )
    return {
        "metric": metric,
        "eligible_records": eligible_records,
        "complete_records": complete_records,
        "incomplete_records": incomplete_records,
        "completeness_percent": completeness_percent,
        "requirements": requirements,
    }


def _build_metric_readiness(datasets):
    '''Measures source-field completeness for planned experience metrics.

    Args:
        datasets: Mapping of source table names to DataFrames.

    Returns:
        One readiness record for each proposed customer-experience metric.
    '''
    logger.info("Checking source completeness for customer-experience metrics.")
    orders = datasets.get("orders", pd.DataFrame())
    reviews = datasets.get("reviews", pd.DataFrame())
    items = datasets.get("items", pd.DataFrame())
    customers = datasets.get("customers", pd.DataFrame())

    order_ids = _column_or_missing(orders, "order_id")
    statuses = (
        _column_or_missing(orders, "order_status")
        .astype("string")
        .str.strip()
        .str.casefold()
    )
    eligible_order_ids = set(order_ids.dropna().tolist())
    delivered_mask = statuses.eq("delivered").fillna(False)
    delivered_order_ids = set(order_ids.loc[delivered_mask].dropna().tolist())
    delivered_order_count = len(delivered_order_ids)

    purchase_dates = pd.to_datetime(
        _column_or_missing(orders, "order_purchase_timestamp"),
        errors="coerce",
    )
    arrival_dates = pd.to_datetime(
        _column_or_missing(orders, "order_delivered_customer_date"),
        errors="coerce",
    )
    estimated_dates = pd.to_datetime(
        _column_or_missing(orders, "order_estimated_delivery_date"),
        errors="coerce",
    )
    delivery_dates_available = (
        delivered_mask & purchase_dates.notna() & arrival_dates.notna()
    ).fillna(False)
    delivery_comparison_available = (
        delivered_mask
        & arrival_dates.notna()
        & estimated_dates.notna()
    ).fillna(False)
    delivery_time_order_ids = set(
        order_ids.loc[delivery_dates_available].dropna().tolist()
    )
    delivery_comparison_order_ids = set(
        order_ids.loc[delivery_comparison_available].dropna().tolist()
    )

    review_order_ids = _column_or_missing(reviews, "order_id")
    review_scores = pd.to_numeric(
        _column_or_missing(reviews, "review_score"),
        errors="coerce",
    )
    valid_review_scores = (
        review_scores.between(1, 5)
        & review_scores.mod(1).eq(0)
    ).fillna(False)
    scored_order_ids = (
        set(review_order_ids.loc[valid_review_scores].dropna().tolist())
        & delivered_order_ids
    )

    cancellation_status_order_ids = set(
        order_ids.loc[statuses.notna()].dropna().tolist()
    )

    item_order_ids = _column_or_missing(items, "order_id")
    item_prices = pd.to_numeric(_column_or_missing(items, "price"), errors="coerce")
    item_freight = pd.to_numeric(
        _column_or_missing(items, "freight_value"),
        errors="coerce",
    )
    item_data = pd.DataFrame(
        {
            "order_id": item_order_ids,
            "item_price": item_prices,
            "item_freight": item_freight,
        },
        index=items.index,
    ).dropna(subset=["order_id"])
    item_groups = item_data.groupby("order_id", sort=False).agg(
        item_rows=("order_id", "size"),
        price_rows=("item_price", "count"),
        freight_rows=("item_freight", "count"),
        total_item_value=(
            "item_price",
            lambda values: values.sum(min_count=1),
        ),
        total_freight_value=(
            "item_freight",
            lambda values: values.sum(min_count=1),
        ),
    )
    valid_item_groups = (
        item_groups["price_rows"].eq(item_groups["item_rows"])
        & item_groups["freight_rows"].eq(item_groups["item_rows"])
        & (
            item_groups["total_item_value"]
            + item_groups["total_freight_value"]
        ).ne(0)
    )
    complete_freight_order_ids = set(
        item_groups.index[valid_item_groups].tolist()
    )

    customer_ids = _column_or_missing(orders, "customer_id")
    customer_lookup = pd.DataFrame(
        {
            "customer_id": _column_or_missing(customers, "customer_id"),
            "customer_unique_id": _column_or_missing(customers, "customer_unique_id"),
        }
    ).dropna(subset=["customer_id"])
    customer_lookup = customer_lookup.drop_duplicates("customer_id")
    unique_id_lookup = customer_lookup.set_index("customer_id")["customer_unique_id"]
    order_customer_unique_ids = customer_ids.map(unique_id_lookup)
    repeat_customer_order_ids = set(
        order_ids.loc[order_customer_unique_ids.notna()].dropna().tolist()
    )

    return [
        _metric_readiness_entry(
            "Low-review rate",
            delivered_order_count,
            len(scored_order_ids),
            "Delivered orders with an integer review score from 1 to 5; count each order once.",
        ),
        _metric_readiness_entry(
            "Average review score",
            delivered_order_count,
            len(scored_order_ids),
            "Delivered orders with an integer review score from 1 to 5; count each order once.",
        ),
        _metric_readiness_entry(
            "On-time delivery rate",
            delivered_order_count,
            len(delivery_comparison_order_ids),
            "Delivered orders with both actual arrival and estimated delivery timestamps.",
        ),
        _metric_readiness_entry(
            "Late-delivery rate",
            delivered_order_count,
            len(delivery_comparison_order_ids),
            "Delivered orders with both actual arrival and estimated delivery timestamps.",
        ),
        _metric_readiness_entry(
            "Cancellation rate",
            len(eligible_order_ids),
            len(cancellation_status_order_ids),
            "Orders with a non-missing order status.",
        ),
        _metric_readiness_entry(
            "Average delivery delay",
            delivered_order_count,
            len(delivery_comparison_order_ids),
            "Delivered orders with both actual arrival and estimated delivery timestamps.",
        ),
        _metric_readiness_entry(
            "Delivery time from purchase to arrival",
            delivered_order_count,
            len(delivery_time_order_ids),
            "Delivered orders with purchase and actual arrival timestamps.",
        ),
        _metric_readiness_entry(
            "Freight value share of order value",
            len(item_groups),
            len(complete_freight_order_ids),
            "Orders with item rows and complete item-price/freight totals whose combined value is nonzero.",
        ),
        _metric_readiness_entry(
            "Repeat-order rate",
            len(eligible_order_ids),
            len(repeat_customer_order_ids),
            "Orders linked to customer_unique_id; identify repeat customers using that ID.",
        ),
    ]


def build_cleaning_report(datasets, source_dir, dataset_filenames):
    '''Profiles tables and checks their keys, relationships, value ranges, and dates.

    Args:
        datasets: Mapping of table names to their source DataFrames.
        source_dir: Directory containing the source dataset files.
        dataset_filenames: Mapping of table names to their source filenames.

    Returns:
        A dictionary containing dataset profiles, quality findings, and summary counts.
    '''
    logger.info("Building the data quality report for %s datasets.", len(datasets))
    # Set up containers for findings, per-table profiles, and parsed dates.
    issues = []
    dataset_reports = {}
    parsed_dates = {}

    for table, dataframe in datasets.items():
        # Record empty tables, column profiles, and duplicate full rows.
        if dataframe.empty:
            _add_issue(issues, "error", table, "empty_dataset", len(dataframe))

        column_profiles = {
            column: _profile_column(dataframe[column])
            for column in dataframe.columns
        }
        duplicate_rows = int(dataframe.duplicated().sum())
        if duplicate_rows:
            duplicate_row_mask = dataframe.duplicated(keep=False)
            _add_issue(
                issues,
                "warning",
                table,
                "duplicate_rows",
                duplicate_rows,
                affected_row_indices=_row_positions(duplicate_row_mask),
            )

        dataset_reports[table] = {
            "filename": dataset_filenames[table],
            "rows": int(dataframe.shape[0]),
            "columns": int(dataframe.shape[1]),
            "duplicate_rows": duplicate_rows,
            "column_profiles": column_profiles,
        }
        if table == "orders" and "order_status" in dataframe.columns:
            order_status_counts = dataframe["order_status"].value_counts(dropna=False)
            dataset_reports[table]["order_status_counts"] = {
                "<missing>" if pd.isna(status) else str(status): int(count)
                for status, count in order_status_counts.items()
            }

        # Check required key columns, null keys, and duplicate keys.
        key_columns = PRIMARY_KEYS.get(table, [])
        missing_key_columns = [column for column in key_columns if column not in dataframe.columns]
        if missing_key_columns:
            _add_issue(
                issues,
                "error",
                table,
                "primary_key_columns_missing",
                len(missing_key_columns),
                missing_key_columns,
            )
        elif key_columns:
            null_key_rows = int(dataframe[key_columns].isna().any(axis=1).sum())
            null_key_mask = dataframe[key_columns].isna().any(axis=1)
            duplicate_key_mask = dataframe.duplicated(subset=key_columns, keep=False)
            duplicate_key_rows = int(duplicate_key_mask.sum())
            if null_key_rows:
                _add_issue(
                    issues,
                    "error",
                    table,
                    "null_primary_key",
                    null_key_rows,
                    key_columns,
                    affected_row_indices=_row_positions(null_key_mask),
                )
            if duplicate_key_rows:
                # Select one duplicated key value and match every row in that key group.
                first_duplicate_key = dataframe.loc[duplicate_key_mask, key_columns].iloc[0]
                example_key = {}
                example_key_mask = pd.Series(True, index=dataframe.index)
                for column in key_columns:
                    value = first_duplicate_key[column]
                    example_key[column] = value
                    if pd.isna(value):
                        example_key_mask &= dataframe[column].isna()
                    else:
                        example_key_mask &= dataframe[column].eq(value)

                # Print the key before printing up to five rows from that one group.
                example_group = dataframe.loc[example_key_mask]
                duplicate_samples = example_group.head(5)
                print(f"\nDuplicate primary key columns in {table}: {key_columns}")
                print(f"Example duplicate primary key value: {example_key}")
                print(f"First {len(duplicate_samples)} of {len(example_group)} matching rows:")
                print(duplicate_samples.to_string(index=False))
                _add_issue(
                    issues,
                    "error",
                    table,
                    "duplicate_primary_key",
                    duplicate_key_rows,
                    key_columns,
                    sample_rows=duplicate_samples.to_dict(orient="records"),
                    duplicate_key_example=example_key,
                    sample_group_size=len(example_group),
                    affected_row_indices=_row_positions(duplicate_key_mask),
                )

        # Parse configured date columns and record ranges and invalid values.
        for column in DATE_COLUMNS.get(table, []):
            if column not in dataframe.columns:
                _add_issue(issues, "error", table, "date_column_missing", 1, [column])
                continue
            parsed = pd.to_datetime(dataframe[column], errors="coerce")
            missing_timestamp_mask = dataframe[column].isna()
            missing_timestamp_count = int(missing_timestamp_mask.sum())
            invalid_count = int((dataframe[column].notna() & parsed.isna()).sum())
            parsed_dates[(table, column)] = parsed
            non_null_dates = parsed.dropna()
            dataset_reports[table].setdefault("date_ranges", {})[column] = {
                "min": non_null_dates.min().isoformat() if not non_null_dates.empty else None,
                "max": non_null_dates.max().isoformat() if not non_null_dates.empty else None,
                "missing_count": missing_timestamp_count,
                "invalid_count": invalid_count,
            }
            if missing_timestamp_count:
                _add_issue(
                    issues,
                    "warning",
                    table,
                    "missing_timestamp_values",
                    missing_timestamp_count,
                    [column],
                    "We should check missing timestamps by order status and calculate each metric only for records with the timestamps it needs, because these values may be absent by design for cancelled or in-progress orders.",
                    sample_rows=dataframe.loc[missing_timestamp_mask].head(5).to_dict(
                        orient="records"
                    ),
                    sample_group_size=missing_timestamp_count,
                    affected_row_indices=_row_positions(missing_timestamp_mask),
                )
            if invalid_count:
                invalid_date_mask = dataframe[column].notna() & parsed.isna()
                _add_issue(
                    issues,
                    "warning",
                    table,
                    "invalid_date_values",
                    invalid_count,
                    [column],
                    affected_row_indices=_row_positions(invalid_date_mask),
                )

        if table == "orders":
            if "order_status" not in dataframe.columns:
                _add_issue(
                    issues,
                    "error",
                    table,
                    "order_status_column_missing",
                    1,
                    ["order_status"],
                )
            else:
                status_values = (
                    dataframe["order_status"]
                    .astype("string")
                    .str.strip()
                    .str.casefold()
                )
                missing_status_mask = status_values.isna()
                missing_status_count = int(missing_status_mask.sum())
                if missing_status_count:
                    _add_issue(
                        issues,
                        "warning",
                        table,
                        "missing_order_status",
                        missing_status_count,
                        ["order_status"],
                        affected_row_indices=_row_positions(missing_status_mask),
                    )

                unexpected_status_mask = (
                    status_values.notna() & ~status_values.isin(ORDER_STATUSES)
                )
                unexpected_status_count = int(unexpected_status_mask.sum())
                if unexpected_status_count:
                    unexpected_statuses = sorted(
                        status_values.loc[unexpected_status_mask].unique().tolist()
                    )
                    _add_issue(
                        issues,
                        "warning",
                        table,
                        "unexpected_order_status",
                        unexpected_status_count,
                        ["order_status"],
                        f"Unrecognized statuses: {unexpected_statuses}",
                        sample_rows=dataframe.loc[unexpected_status_mask]
                        .head(5)
                        .to_dict(orient="records"),
                        sample_group_size=unexpected_status_count,
                        affected_row_indices=_row_positions(unexpected_status_mask),
                    )

        if table == "reviews":
            if "review_score" in dataframe.columns:
                missing_score_mask = dataframe["review_score"].isna()
                missing_score_count = int(missing_score_mask.sum())
                if missing_score_count:
                    _add_issue(
                        issues,
                        "warning",
                        table,
                        "missing_review_scores",
                        missing_score_count,
                        ["review_score"],
                        "Rows without a score cannot be used as labeled examples for low-review modeling.",
                        sample_rows=dataframe.loc[missing_score_mask]
                        .head(5)
                        .to_dict(orient="records"),
                        sample_group_size=missing_score_count,
                        affected_row_indices=_row_positions(missing_score_mask),
                    )

            review_key_columns = ["review_id", "order_id"]
            if all(column in dataframe.columns for column in review_key_columns):
                complete_review_key_mask = dataframe[review_key_columns].notna().all(
                    axis=1
                )
                duplicate_review_mask = complete_review_key_mask & dataframe.duplicated(
                    subset=review_key_columns,
                    keep=False,
                )
                duplicate_review_count = int(duplicate_review_mask.sum())
                if duplicate_review_count:
                    first_duplicate = dataframe.loc[
                        duplicate_review_mask,
                        review_key_columns,
                    ].iloc[0]
                    _add_issue(
                        issues,
                        "warning",
                        table,
                        "duplicate_review_records",
                        duplicate_review_count,
                        review_key_columns,
                        sample_rows=dataframe.loc[duplicate_review_mask]
                        .head(5)
                        .to_dict(orient="records"),
                        duplicate_key_example=first_duplicate.to_dict(),
                        sample_group_size=duplicate_review_count,
                        affected_row_indices=_row_positions(duplicate_review_mask),
                    )

    orders = datasets.get("orders", pd.DataFrame())
    reviews = datasets.get("reviews", pd.DataFrame())
    if all(
        column in orders.columns for column in ("order_id", "order_status")
    ) and all(column in reviews.columns for column in ("order_id", "review_score")):
        normalized_statuses = (
            orders["order_status"].astype("string").str.strip().str.casefold()
        )
        delivered_mask = normalized_statuses.eq("delivered").fillna(False)
        review_scores = pd.to_numeric(reviews["review_score"], errors="coerce")
        valid_review_score_mask = (
            review_scores.between(1, 5) & review_scores.mod(1).eq(0)
        ).fillna(False)
        scored_order_ids = set(
            reviews.loc[valid_review_score_mask, "order_id"].dropna().tolist()
        )
        missing_score_order_mask = (
            delivered_mask
            & orders["order_id"].notna()
            & ~orders["order_id"].isin(scored_order_ids)
        )
        missing_score_order_count = int(missing_score_order_mask.sum())
        if missing_score_order_count:
            _add_issue(
                issues,
                "warning",
                "orders",
                "delivered_orders_without_valid_review_score",
                missing_score_order_count,
                ["order_id", "order_status"],
                "We should leave these orders unlabeled for low-review modeling because "
                "no valid score is available to determine their outcome.",
                sample_rows=orders.loc[missing_score_order_mask]
                .head(5)
                .to_dict(orient="records"),
                sample_group_size=missing_score_order_count,
                affected_row_indices=_row_positions(missing_score_order_mask),
            )

    # Find non-null foreign-key values with no matching target record.
    for source_table, source_column, target_table, target_column in FOREIGN_KEYS:
        source = datasets[source_table]
        target = datasets[target_table]
        if source_column not in source.columns or target_column not in target.columns:
            missing = []
            if source_column not in source.columns:
                missing.append(f"{source_table}.{source_column}")
            if target_column not in target.columns:
                missing.append(f"{target_table}.{target_column}")
            _add_issue(issues, "error", source_table, "foreign_key_column_missing", len(missing), missing)
            continue

        unmatched_mask = (
            source[source_column].notna()
            & ~source[source_column].isin(target[target_column].dropna())
        )
        unmatched_count = int(unmatched_mask.sum())
        if unmatched_count:
            # Select one unmatched value and collect up to five rows that use it.
            example_value = source.loc[unmatched_mask, source_column].iloc[0]
            example_value_mask = unmatched_mask & source[source_column].eq(example_value)
            example_group = source.loc[example_value_mask]
            sample_rows = example_group.head(5)
            example_reference = f"{target_table}.{target_column}"

            # Print the missing relationship before showing its example records.
            print(f"\nUnmatched foreign key in {source_table}.{source_column}: {example_value!r}")
            print(f"No matching value exists in {example_reference}.")
            print(f"First {len(sample_rows)} of {len(example_group)} matching rows:")
            print(sample_rows.to_string(index=False))
            _add_issue(
                issues,
                "warning",
                source_table,
                "unmatched_foreign_key",
                unmatched_count,
                [source_column],
                f"References {example_reference}",
                sample_rows=sample_rows.to_dict(orient="records"),
                sample_group_size=len(example_group),
                foreign_key_example={
                    "column": source_column,
                    "value": example_value,
                    "reference": example_reference,
                },
                affected_row_indices=_row_positions(unmatched_mask),
            )

    # Check numeric fields against their configured bounds.
    for (table, column), (minimum, maximum) in NUMERIC_RANGES.items():
        dataframe = datasets[table]
        if column not in dataframe.columns:
            _add_issue(issues, "error", table, "numeric_check_column_missing", 1, [column])
            continue

        numeric_values = pd.to_numeric(dataframe[column], errors="coerce")
        invalid_count = int((dataframe[column].notna() & numeric_values.isna()).sum())
        if invalid_count:
            invalid_numeric_mask = dataframe[column].notna() & numeric_values.isna()
            _add_issue(
                issues,
                "warning",
                table,
                "invalid_numeric_values",
                invalid_count,
                [column],
                affected_row_indices=_row_positions(invalid_numeric_mask),
            )

        invalid_range = numeric_values.notna()
        if minimum is not None:
            invalid_range &= numeric_values < minimum
        if maximum is not None:
            invalid_range |= numeric_values.notna() & (numeric_values > maximum)
        range_count = int(invalid_range.sum())
        if range_count:
            _add_issue(
                issues,
                "warning",
                table,
                "numeric_value_out_of_range",
                range_count,
                [column],
                f"Expected values between {minimum} and {maximum}",
                affected_row_indices=_row_positions(invalid_range),
            )

    # Flag date pairs where the earlier event occurs after the later event.
    for table, earlier_column, later_column in DATE_ORDER_RULES:
        earlier = parsed_dates.get((table, earlier_column))
        later = parsed_dates.get((table, later_column))
        if earlier is None or later is None:
            continue
        invalid_order_mask = earlier.notna() & later.notna() & earlier.gt(later)
        invalid_order_count = int(invalid_order_mask.sum())
        if invalid_order_count:
            # Capture the first violating timestamp pair and up to five affected rows.
            dataframe = datasets[table]
            sample_rows = dataframe.loc[invalid_order_mask].head(5)
            timestamp_example = {
                "earlier_column": earlier_column,
                "earlier_value": str(earlier.loc[invalid_order_mask].iloc[0]),
                "later_column": later_column,
                "later_value": str(later.loc[invalid_order_mask].iloc[0]),
            }

            # Print the expected event order, the example values, and affected rows.
            print(f"\nTimestamp order issue in {table}:")
            print(
                f"{earlier_column}={timestamp_example['earlier_value']} occurs after "
                f"{later_column}={timestamp_example['later_value']}."
            )
            print(f"First {len(sample_rows)} of {invalid_order_count} affected rows:")
            print(sample_rows.to_string(index=False))
            _add_issue(
                issues,
                "warning",
                table,
                "timestamp_order_violation",
                invalid_order_count,
                [earlier_column, later_column],
                sample_rows=sample_rows.to_dict(orient="records"),
                sample_group_size=invalid_order_count,
                timestamp_example=timestamp_example,
                affected_row_indices=_row_positions(invalid_order_mask),
            )

    purchase_dates = parsed_dates.get(("orders", "order_purchase_timestamp"))
    arrival_dates = parsed_dates.get(("orders", "order_delivered_customer_date"))
    if purchase_dates is not None and arrival_dates is not None:
        delivery_duration_days = (
            arrival_dates - purchase_dates
        ).dt.total_seconds() / 86400
        implausible_duration_mask = delivery_duration_days.notna() & (
            delivery_duration_days.lt(0)
            | delivery_duration_days.gt(MAX_IMPLAUSIBLE_DELIVERY_DAYS)
        )
        implausible_duration_count = int(implausible_duration_mask.sum())
        if implausible_duration_count:
            _add_issue(
                issues,
                "warning",
                "orders",
                "delivery_duration_out_of_range",
                implausible_duration_count,
                ["order_purchase_timestamp", "order_delivered_customer_date"],
                "We should investigate these durations before using delivery-time metrics "
                "because they may reflect date errors or unusual deliveries. "
                f"The {MAX_IMPLAUSIBLE_DELIVERY_DAYS}-day limit is a screening threshold, "
                "not an automatic exclusion rule.",
                sample_rows=datasets["orders"]
                .loc[implausible_duration_mask]
                .head(5)
                .to_dict(orient="records"),
                sample_group_size=implausible_duration_count,
                affected_row_indices=_row_positions(implausible_duration_mask),
            )

    # Aggregate findings and return the complete report structure.
    severity_counts = Counter(issue["severity"] for issue in issues)
    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_directory": str(Path(source_dir).resolve()),
        "summary": {
            "dataset_count": len(datasets),
            "total_rows": sum(report["rows"] for report in dataset_reports.values()),
            "issue_count": len(issues),
            "issues_by_severity": {
                severity: severity_counts.get(severity, 0)
                for severity in ("error", "warning")
            },
        },
        "datasets": dataset_reports,
        "issues": issues,
        "metric_readiness": _build_metric_readiness(datasets),
        "cleaning_decisions": CLEANING_DECISIONS,
    }


def _html_table(headers, rows, trusted_html_cells=None):
    '''Renders headers and rows as an HTML table.

    Args:
        headers: Column headings for the HTML table.
        rows: Table rows, each represented as a sequence of values.
        trusted_html_cells: Optional set of row/column indexes containing safe generated HTML.

    Returns:
        An HTML string containing the escaped table markup.
    '''
    logger.info("Rendering an HTML table.")
    trusted_html_cells = trusted_html_cells or set()

    # Escape table headings and values before embedding them in HTML.
    header_html = "".join(f"<th>{html.escape(str(header))}</th>" for header in headers)
    # Render each row using escaped cells, then wrap the rows in a table.
    rendered_rows = []
    for row_index, row in enumerate(rows):
        rendered_cells = []
        for column_index, value in enumerate(row):
            if (row_index, column_index) in trusted_html_cells:
                rendered_cells.append(f"<td>{value}</td>")
            else:
                rendered_cells.append(f"<td>{html.escape(str(value))}</td>")
        rendered_rows.append("<tr>" + "".join(rendered_cells) + "</tr>")
    row_html = "".join(rendered_rows)
    return f"<table><thead><tr>{header_html}</tr></thead><tbody>{row_html}</tbody></table>"


def _missing_relationship_columns(datasets, required_fields):
    '''Finds relationship fields that are unavailable in the loaded datasets.

    Args:
        datasets: Mapping of table names to their DataFrames.
        required_fields: Sequence of (table name, column name) pairs.

    Returns:
        A list of missing table-qualified field names.
    '''
    logger.info("Checking required relationship columns.")
    return [
        f"{table}.{column}"
        for table, column in required_fields
        if table not in datasets or column not in datasets[table].columns
    ]


def _relationship_rows(datasets, geolocation_zip_prefixes=None):
    '''Summarizes customer, order, item, product, seller, payment, review, and location links.

    Args:
        datasets: Mapping of table names to their DataFrames.
        geolocation_zip_prefixes: Optional set of ZIP prefixes available in the geolocation lookup.

    Returns:
        Table rows describing each relationship and its observed record counts.
    '''
    logger.info("Summarizing dataset relationships.")
    rows = []

    # Summarize customers who place orders and those with multiple orders.
    fields = [
        ("customers", "customer_id"),
        ("customers", "customer_unique_id"),
        ("orders", "customer_id"),
        ("orders", "order_id"),
    ]
    missing = _missing_relationship_columns(datasets, fields)
    if missing:
        summary = f"Unavailable; missing fields: {', '.join(missing)}."
    else:
        customer_lookup = datasets["customers"][
            ["customer_id", "customer_unique_id"]
        ].drop_duplicates("customer_id")
        orders = datasets["orders"]
        linked_orders = orders.merge(customer_lookup, on="customer_id", how="inner")
        orders_per_customer = (
            linked_orders.dropna(subset=["customer_unique_id"])
            .groupby("customer_unique_id")["order_id"]
            .nunique()
        )
        summary = (
            f'{linked_orders["order_id"].nunique():,} orders link to '
            f'{linked_orders["customer_id"].nunique():,} customer records; '
            f"{int(orders_per_customer.gt(1).sum()):,} unique customers have multiple orders."
        )
    rows.append(
        [
            "Customer → order",
            "An order references a customer record; a customer may place multiple orders.",
            summary,
        ]
    )

    # Summarize order item counts for orders that exist in the orders table.
    fields = [("orders", "order_id"), ("items", "order_id"), ("items", "order_item_id")]
    missing = _missing_relationship_columns(datasets, fields)
    if missing:
        summary = f"Unavailable; missing fields: {', '.join(missing)}."
    else:
        order_ids = datasets["orders"]["order_id"].dropna().drop_duplicates()
        linked_items = datasets["items"][datasets["items"]["order_id"].isin(order_ids)]
        items_per_order = linked_items.groupby("order_id").size()
        maximum_items = int(items_per_order.max()) if not items_per_order.empty else 0
        summary = (
            f"{len(linked_items):,} item rows link to {len(items_per_order):,} orders; "
            f"{int(items_per_order.gt(1).sum()):,} orders have multiple items "
            f"(maximum {maximum_items:,} items per order)."
        )
    rows.append(["Order → items", "An order may contain several item rows.", summary])

    # Summarize item rows that reference known products and sellers.
    fields = [
        ("items", "product_id"),
        ("items", "seller_id"),
        ("products", "product_id"),
        ("sellers", "seller_id"),
    ]
    missing = _missing_relationship_columns(datasets, fields)
    if missing:
        summary = f"Unavailable; missing fields: {', '.join(missing)}."
    else:
        items = datasets["items"]
        product_ids = datasets["products"]["product_id"].dropna()
        seller_ids = datasets["sellers"]["seller_id"].dropna()
        summary = (
            f"{int(items['product_id'].isin(product_ids).sum()):,} of {len(items):,} item rows "
            "reference a listed product; "
            f"{int(items['seller_id'].isin(seller_ids).sum()):,} reference a listed seller."
        )
    rows.append(["Item → product and seller", "Each item is associated with a product and a seller.", summary])

    # Summarize products appearing in orders and translated product categories.
    fields = [
        ("items", "product_id"),
        ("products", "product_id"),
        ("products", "product_category_name"),
        ("category_translation", "product_category_name"),
    ]
    missing = _missing_relationship_columns(datasets, fields)
    if missing:
        summary = f"Unavailable; missing fields: {', '.join(missing)}."
    else:
        items = datasets["items"]
        products = datasets["products"]
        product_ids = set(products["product_id"].dropna())
        ordered_product_ids = set(items["product_id"].dropna()) & product_ids
        product_categories = products["product_category_name"]
        translated_categories = set(
            datasets["category_translation"]["product_category_name"].dropna()
        )
        has_category = product_categories.notna()
        has_translation = product_categories.isin(translated_categories)
        translated_products = int((has_category & has_translation).sum())
        unmatched_categories = int((has_category & ~has_translation).sum())
        missing_categories = int((~has_category).sum())
        summary = (
            f"{len(ordered_product_ids):,} of {len(product_ids):,} catalog products appear "
            f"in order items; {translated_products:,} products have translated categories, "
            f"{unmatched_categories:,} have an untranslated category, and "
            f"{missing_categories:,} have no category value."
        )
    rows.append(
        [
            "Product → category translation",
            "A product category can map to an English category description.",
            summary,
        ]
    )

    # Summarize seller activity through the order-item records.
    fields = [("items", "seller_id"), ("sellers", "seller_id")]
    missing = _missing_relationship_columns(datasets, fields)
    if missing:
        summary = f"Unavailable; missing fields: {', '.join(missing)}."
    else:
        items = datasets["items"]
        seller_ids = set(datasets["sellers"]["seller_id"].dropna())
        linked_items = items[items["seller_id"].isin(seller_ids)]
        items_per_seller = linked_items.groupby("seller_id").size()
        maximum_items = int(items_per_seller.max()) if not items_per_seller.empty else 0
        summary = (
            f"{items_per_seller.size:,} of {len(seller_ids):,} listed sellers appear in "
            f"order items; the most active seller is associated with {maximum_items:,} item rows."
        )
    rows.append(
        [
            "Seller → order items",
            "Seller activity can be examined through the items they fulfill.",
            summary,
        ]
    )

    # Summarize payment rows linked to orders and orders with multiple payments.
    fields = [
        ("orders", "order_id"),
        ("payments", "order_id"),
        ("payments", "payment_type"),
        ("payments", "payment_installments"),
    ]
    missing = _missing_relationship_columns(datasets, fields)
    if missing:
        summary = f"Unavailable; missing fields: {', '.join(missing)}."
    else:
        order_ids = datasets["orders"]["order_id"].dropna().drop_duplicates()
        linked_payments = datasets["payments"][datasets["payments"]["order_id"].isin(order_ids)]
        payments_per_order = linked_payments.groupby("order_id").size()
        top_payment_types = linked_payments["payment_type"].value_counts().head(3)
        payment_type_summary = ", ".join(
            f"{payment_type} ({count:,})"
            for payment_type, count in top_payment_types.items()
        ) or "none recorded"
        average_installments = pd.to_numeric(
            linked_payments["payment_installments"],
            errors="coerce",
        ).mean()
        installments_summary = (
            f"{average_installments:.2f}"
            if pd.notna(average_installments)
            else "N/A"
        )
        summary = (
            f"{len(linked_payments):,} payment rows link to {len(payments_per_order):,} orders; "
            f"{int(payments_per_order.gt(1).sum()):,} orders have multiple payment records. "
            f"Common types: {payment_type_summary}; average installments: {installments_summary}."
        )
    rows.append(
        [
            "Order → payments",
            "An order may have several payment records, with type and installment details.",
            summary,
        ]
    )

    # Summarize review scores alongside order status.
    fields = [
        ("orders", "order_id"),
        ("orders", "order_status"),
        ("reviews", "order_id"),
        ("reviews", "review_score"),
    ]
    missing = _missing_relationship_columns(datasets, fields)
    if missing:
        summary = f"Unavailable; missing fields: {', '.join(missing)}."
    else:
        orders = datasets["orders"]
        delivered_orders = orders.loc[
            orders["order_status"].astype("string").str.casefold().eq("delivered"),
            "order_id",
        ].dropna().drop_duplicates()
        order_status = orders[["order_id", "order_status"]].drop_duplicates("order_id")
        linked_reviews = datasets["reviews"].merge(order_status, on="order_id", how="inner")
        review_scores = pd.to_numeric(linked_reviews["review_score"], errors="coerce")
        order_status_values = linked_reviews["order_status"].astype("string").str.casefold()
        delivered_mask = order_status_values.eq("delivered").fillna(False)
        other_status_mask = order_status_values.notna() & ~delivered_mask
        delivered_reviews_per_order = linked_reviews.loc[delivered_mask].groupby("order_id").size()
        delivered_average = review_scores.loc[delivered_mask].mean()
        other_average = review_scores.loc[other_status_mask].mean()
        delivered_average_text = (
            f"{delivered_average:.2f}" if pd.notna(delivered_average) else "N/A"
        )
        other_average_text = f"{other_average:.2f}" if pd.notna(other_average) else "N/A"
        summary = (
            f"{len(delivered_orders):,} delivered orders; "
            f"{delivered_reviews_per_order.size:,} have reviews; "
            f"{int(delivered_reviews_per_order.gt(1).sum()):,} have multiple review records. "
            f"Average recorded score: delivered {delivered_average_text}, "
            f"other statuses {other_average_text}."
        )
    rows.append(
        [
            "Order status → reviews",
            "Review scores can be compared with order status and delivery dates.",
            summary,
        ]
    )

    # Summarize customer and seller ZIP-prefix matches to the geolocation lookup.
    fields = [
        ("customers", "customer_zip_code_prefix"),
        ("sellers", "seller_zip_code_prefix"),
    ]
    missing = _missing_relationship_columns(datasets, fields)
    if missing:
        summary = f"Unavailable; missing fields: {', '.join(missing)}."
    elif geolocation_zip_prefixes is None:
        summary = "Geolocation ZIP-prefix lookup is not loaded."
    else:
        customer_matches = int(
            datasets["customers"]["customer_zip_code_prefix"]
            .isin(geolocation_zip_prefixes)
            .sum()
        )
        seller_matches = int(
            datasets["sellers"]["seller_zip_code_prefix"]
            .isin(geolocation_zip_prefixes)
            .sum()
        )
        summary = (
            f"Customer ZIP prefixes match for {customer_matches:,} of "
            f"{len(datasets['customers']):,} records; seller ZIP prefixes match for "
            f"{seller_matches:,} of {len(datasets['sellers']):,} records; "
            f"the lookup contains {len(geolocation_zip_prefixes):,} distinct prefixes."
        )
    rows.append(
        [
            "Customer/seller → geolocation",
            "Customer and seller ZIP prefixes can be connected to geographic coordinates.",
            summary,
        ]
    )
    return rows


def _relationship_diagram_svg():
    '''Creates an inline SVG diagram of the main Olist dataset relationships.

    Args:
        None.

    Returns:
        Accessible SVG markup showing tables, join fields, and relationship direction.
    '''
    logger.info("Rendering the dataset relationship diagram.")
    return """<svg class="relationship-diagram" viewBox="0 0 1250 420" role="img"
        aria-labelledby="relationship-diagram-title relationship-diagram-description">
        <title id="relationship-diagram-title">Olist dataset relationship map</title>
        <desc id="relationship-diagram-description">
            Customer identities connect to customer records and orders. Orders connect to
            items, payments, and reviews. Items connect to products and sellers. Products
            connect to category translations. Customer and seller ZIP prefixes connect to
            the geolocation lookup.
        </desc>
        <defs>
            <marker id="relationship-arrow" markerWidth="10" markerHeight="8"
                refX="9" refY="4" orient="auto">
                <path d="M0,0 L10,4 L0,8 z" class="arrow-head"></path>
            </marker>
        </defs>
        <path d="M200 86 H245" class="relationship-edge" marker-end="url(#relationship-arrow)"></path>
        <text x="222" y="75" class="edge-label">identity</text>
        <path d="M415 86 H460" class="relationship-edge" marker-end="url(#relationship-arrow)"></path>
        <text x="438" y="75" class="edge-label">customer_id</text>
        <path d="M610 86 H660" class="relationship-edge" marker-end="url(#relationship-arrow)"></path>
        <text x="635" y="75" class="edge-label">order_id</text>
        <path d="M825 76 C865 76 870 48 910 48" class="relationship-edge" marker-end="url(#relationship-arrow)"></path>
        <text x="858" y="48" class="edge-label">product_id</text>
        <path d="M825 100 C865 100 870 148 910 148" class="relationship-edge" marker-end="url(#relationship-arrow)"></path>
        <text x="858" y="132" class="edge-label">seller_id</text>
        <path d="M1065 48 H1090" class="relationship-edge" marker-end="url(#relationship-arrow)"></path>
        <text x="1077" y="38" class="edge-label">category</text>
        <path d="M535 122 V220" class="relationship-edge" marker-end="url(#relationship-arrow)"></path>
        <text x="543" y="178" class="edge-label">order_id</text>
        <path d="M610 110 C635 145 670 195 715 220" class="relationship-edge" marker-end="url(#relationship-arrow)"></path>
        <text x="646" y="175" class="edge-label">order_id</text>
        <path d="M330 122 V350 H987 V327" class="relationship-edge geo-edge" marker-end="url(#relationship-arrow)"></path>
        <text x="650" y="342" class="edge-label">ZIP prefix</text>
        <path d="M988 188 V255" class="relationship-edge geo-edge" marker-end="url(#relationship-arrow)"></path>
        <text x="996" y="225" class="edge-label">ZIP prefix</text>
        <g class="relationship-node">
            <rect x="30" y="50" width="170" height="72" rx="9"></rect>
            <text x="115" y="80" text-anchor="middle">
                <tspan x="115">Customer identities</tspan>
                <tspan x="115" dy="20" class="node-field">customer_unique_id</tspan>
            </text>
        </g>
        <g class="relationship-node">
            <rect x="245" y="50" width="170" height="72" rx="9"></rect>
            <text x="330" y="80" text-anchor="middle">
                <tspan x="330">Customer records</tspan>
                <tspan x="330" dy="20" class="node-field">customer_id</tspan>
            </text>
        </g>
        <g class="relationship-node">
            <rect x="460" y="50" width="150" height="72" rx="9"></rect>
            <text x="535" y="80" text-anchor="middle">
                <tspan x="535">Orders</tspan>
                <tspan x="535" dy="20" class="node-field">order_id</tspan>
            </text>
        </g>
        <g class="relationship-node">
            <rect x="660" y="50" width="165" height="72" rx="9"></rect>
            <text x="742" y="80" text-anchor="middle">
                <tspan x="742">Order items</tspan>
                <tspan x="742" dy="20" class="node-field">order_item_id</tspan>
            </text>
        </g>
        <g class="relationship-node">
            <rect x="910" y="12" width="155" height="72" rx="9"></rect>
            <text x="987" y="42" text-anchor="middle">
                <tspan x="987">Products</tspan>
                <tspan x="987" dy="20" class="node-field">product_id</tspan>
            </text>
        </g>
        <g class="relationship-node">
            <rect x="1090" y="12" width="145" height="72" rx="9"></rect>
            <text x="1162" y="42" text-anchor="middle">
                <tspan x="1162">Category</tspan>
                <tspan x="1162" dy="20">translations</tspan>
            </text>
        </g>
        <g class="relationship-node">
            <rect x="910" y="112" width="155" height="76" rx="9"></rect>
            <text x="987" y="144" text-anchor="middle">
                <tspan x="987">Sellers</tspan>
                <tspan x="987" dy="20" class="node-field">seller_id</tspan>
            </text>
        </g>
        <g class="relationship-node">
            <rect x="460" y="220" width="150" height="72" rx="9"></rect>
            <text x="535" y="250" text-anchor="middle">
                <tspan x="535">Payments</tspan>
                <tspan x="535" dy="20" class="node-field">order_id</tspan>
            </text>
        </g>
        <g class="relationship-node">
            <rect x="660" y="220" width="165" height="72" rx="9"></rect>
            <text x="742" y="250" text-anchor="middle">
                <tspan x="742">Reviews</tspan>
                <tspan x="742" dy="20" class="node-field">order_id</tspan>
            </text>
        </g>
        <g class="relationship-node">
            <rect x="910" y="255" width="155" height="72" rx="9"></rect>
            <text x="987" y="285" text-anchor="middle">
                <tspan x="987">Geolocation</tspan>
                <tspan x="987" dy="20" class="node-field">ZIP prefix lookup</tspan>
            </text>
        </g>
    </svg>"""


def _relationship_coverage_rows(datasets, geolocation_zip_prefixes=None):
    '''Calculates match coverage for important dataset relationships.

    Args:
        datasets: Mapping of table names to their DataFrames.
        geolocation_zip_prefixes: Optional set of ZIP prefixes available in the geolocation lookup.

    Returns:
        A list of relationship labels, matched counts, and denominator counts.
    '''
    logger.info("Calculating relationship match coverage.")
    coverage_rows = []

    # Measure orders linked to a known customer record.
    fields = [("customers", "customer_id"), ("orders", "customer_id")]
    if not _missing_relationship_columns(datasets, fields):
        customer_ids = datasets["customers"]["customer_id"].dropna()
        orders = datasets["orders"]
        coverage_rows.append(
            (
                "Orders with a customer record",
                int(orders["customer_id"].isin(customer_ids).sum()),
                len(orders),
            )
        )

    # Measure order items linked to known products and sellers.
    fields = [
        ("items", "product_id"),
        ("items", "seller_id"),
        ("products", "product_id"),
        ("sellers", "seller_id"),
    ]
    if not _missing_relationship_columns(datasets, fields):
        items = datasets["items"]
        coverage_rows.extend(
            [
                (
                    "Item rows linked to products",
                    int(items["product_id"].isin(datasets["products"]["product_id"].dropna()).sum()),
                    len(items),
                ),
                (
                    "Item rows linked to sellers",
                    int(items["seller_id"].isin(datasets["sellers"]["seller_id"].dropna()).sum()),
                    len(items),
                ),
            ]
        )

    # Measure populated product categories with an English translation.
    fields = [
        ("products", "product_category_name"),
        ("category_translation", "product_category_name"),
    ]
    if not _missing_relationship_columns(datasets, fields):
        categories = datasets["products"]["product_category_name"]
        populated_categories = categories.notna()
        translations = datasets["category_translation"]["product_category_name"].dropna()
        coverage_rows.append(
            (
                "Populated product categories translated",
                int((populated_categories & categories.isin(translations)).sum()),
                int(populated_categories.sum()),
            )
        )

    # Measure payment records linked to a known order.
    fields = [("orders", "order_id"), ("payments", "order_id")]
    if not _missing_relationship_columns(datasets, fields):
        order_ids = datasets["orders"]["order_id"].dropna()
        payments = datasets["payments"]
        coverage_rows.append(
            (
                "Payment rows linked to orders",
                int(payments["order_id"].isin(order_ids).sum()),
                len(payments),
            )
        )

    # Measure delivered orders associated with one or more review rows.
    fields = [
        ("orders", "order_id"),
        ("orders", "order_status"),
        ("reviews", "order_id"),
    ]
    if not _missing_relationship_columns(datasets, fields):
        orders = datasets["orders"]
        delivered_orders = orders.loc[
            orders["order_status"].astype("string").str.casefold().eq("delivered"),
            "order_id",
        ].dropna().drop_duplicates()
        review_order_ids = datasets["reviews"]["order_id"].dropna()
        coverage_rows.append(
            (
                "Delivered orders with reviews",
                int(delivered_orders.isin(review_order_ids).sum()),
                len(delivered_orders),
            )
        )

    # Measure customer and seller ZIP-prefix matches to geolocation.
    fields = [
        ("customers", "customer_zip_code_prefix"),
        ("sellers", "seller_zip_code_prefix"),
    ]
    if geolocation_zip_prefixes is not None and not _missing_relationship_columns(datasets, fields):
        coverage_rows.extend(
            [
                (
                    "Customer ZIP prefixes in geolocation",
                    int(datasets["customers"]["customer_zip_code_prefix"].isin(geolocation_zip_prefixes).sum()),
                    len(datasets["customers"]),
                ),
                (
                    "Seller ZIP prefixes in geolocation",
                    int(datasets["sellers"]["seller_zip_code_prefix"].isin(geolocation_zip_prefixes).sum()),
                    len(datasets["sellers"]),
                ),
            ]
        )
    return coverage_rows


def _render_relationship_coverage(datasets, geolocation_zip_prefixes=None):
    '''Renders relationship match coverage as accessible progress bars.

    Args:
        datasets: Mapping of table names to their DataFrames.
        geolocation_zip_prefixes: Optional set of ZIP prefixes available in the geolocation lookup.

    Returns:
        HTML markup for the relationship coverage bars.
    '''
    logger.info("Rendering relationship coverage.")
    rows = _relationship_coverage_rows(datasets, geolocation_zip_prefixes)
    sections = [
        "<h3>Relationship match coverage</h3>",
        '<p class="muted">Each bar shows matched records out of the relationship-specific total.</p>',
        '<div class="coverage-list">',
    ]
    for label, matched, total in rows:
        percentage = matched / total * 100 if total else 0
        progress_maximum = total if total else 1
        aria_label = f"{label}: {matched:,} of {total:,} records"
        sections.append(
            '<div class="coverage-row">'
            f'<span class="coverage-label">{html.escape(label)}</span>'
            f'<progress value="{matched}" max="{progress_maximum}" '
            f'aria-label="{html.escape(aria_label)}"></progress>'
            f'<span class="coverage-value">{matched:,} / {total:,} ({percentage:.2f}%)</span>'
            '</div>'
        )
    sections.append("</div>")
    return "".join(sections)


def _render_relationship_report(datasets, geolocation_zip_prefixes=None):
    '''Renders the dataset relationship overview as an HTML table.

    Args:
        datasets: Mapping of table names to their DataFrames.
        geolocation_zip_prefixes: Optional set of ZIP prefixes available in the geolocation lookup.

    Returns:
        HTML markup for the relationship overview.
    '''
    logger.info("Rendering the dataset relationship report.")
    return "".join(
        [
            "<h2>Dataset Relationships</h2>",
            '<p class="muted">These summaries show how records connect across the loaded tables and the geolocation lookup.</p>',
            '<div class="diagram-scroll">',
            _relationship_diagram_svg(),
            "</div>",
            _render_relationship_coverage(datasets, geolocation_zip_prefixes),
            _html_table(
                ["Relationship", "How records connect", "Observed in this dataset"],
                _relationship_rows(datasets, geolocation_zip_prefixes),
            ),
        ]
    )


def _render_order_level_report(order_level_dataset, order_columns, dataset_link):
    '''Renders the order-level analytical dataset summary and feature definitions.

    Args:
        order_level_dataset: One-row-per-order analytical DataFrame.
        order_columns: Original columns retained from the orders table.
        dataset_link: Relative link from the report HTML to the exported CSV.

    Returns:
        HTML markup for the order-level dataset overview.
    '''
    logger.info("Rendering the order-level dataset report.")
    feature_descriptions = {
        "customer_state": "State recorded for the order's customer.",
        "item_count": "Number of order-item rows.",
        "total_item_value": "Sum of item prices for the order.",
        "total_freight_value": "Sum of item freight values for the order.",
        "seller_count": "Number of distinct sellers in the order.",
        "product_count": "Number of distinct products in the order.",
        "main_product_category": (
            "Most common item category; ties use higher total item value, then "
            "alphabetical order. Original category names are retained when untranslated."
        ),
        "payment_value": "Sum of payment values recorded for the order.",
        "max_installments": "Maximum installment count among the order's payment rows.",
        "main_payment_type": (
            "Payment type with the greatest summed value; ties are resolved alphabetically."
        ),
        "latest_review_id": "Review ID from the selected latest review for the order.",
        "latest_review_score": "Score from the selected latest review.",
        "latest_review_comment_title": "Title from the selected latest review.",
        "latest_review_comment_message": "Comment from the selected latest review.",
        "latest_review_creation_date": "Creation date of the selected latest review.",
        "latest_review_answer_timestamp": "Answer timestamp of the selected latest review.",
    }
    feature_columns = [
        column for column in order_level_dataset.columns if column not in order_columns
    ]
    feature_rows = [
        [
            column,
            feature_descriptions.get(column, "Derived order-level feature."),
        ]
        for column in feature_columns
    ]
    example_rows = order_level_dataset.head(5).fillna("").itertuples(
        index=False,
        name=None,
    )
    sections = [
        "<h2>Order-Level Analytical Dataset</h2>",
        '<p class="muted">This is the shared starting point for customer-experience metrics and prediction.</p>',
        '<p class="muted">Item and payment records are aggregated separately before joining to avoid multiplying values.</p>',
        f'<p><a href="{html.escape(dataset_link, quote=True)}" download>Download order-level feature CSV</a></p>',
        '<div class="summary">',
        f'<div class="card">Orders<strong>{len(order_level_dataset):,}</strong></div>',
        f'<div class="card">Columns<strong>{len(order_level_dataset.columns):,}</strong></div>',
        f'<div class="card">Derived features<strong>{len(feature_columns):,}</strong></div>',
        f'<div class="card">Total item value<strong>{order_level_dataset["total_item_value"].sum():,.2f}</strong></div>',
        f'<div class="card">Total freight<strong>{order_level_dataset["total_freight_value"].sum():,.2f}</strong></div>',
        f'<div class="card">Total payment value<strong>{order_level_dataset["payment_value"].sum():,.2f}</strong></div>',
        f'<div class="card">Orders with reviews<strong>{order_level_dataset["latest_review_id"].notna().sum():,}</strong></div>',
        "</div>",
        "<h3>Example rows (first 5)</h3>",
        '<div class="table-scroll">',
        _html_table(order_level_dataset.columns.tolist(), example_rows),
        "</div>",
        "<h3>Derived feature definitions</h3>",
        _html_table(["Feature", "Definition"], feature_rows),
        '<p class="muted">For orders with multiple reviews, the latest is selected by creation date, then answer timestamp, then original source-row order.</p>',
    ]
    return "".join(sections)


def _render_html_report(
    report,
    datasets,
    order_level_dataset,
    order_level_dataset_link,
    geolocation_zip_prefixes=None,
    customer_experience_summary=None,
    customer_experience_metrics_link=None,
):
    '''Renders the quality report as a complete, browser-viewable HTML document.

    Args:
        report: Quality report dictionary produced by build_cleaning_report.
        datasets: Mapping of table names to the DataFrames used for the report.
        order_level_dataset: One-row-per-order analytical DataFrame.
        order_level_dataset_link: Relative path from the HTML report to the dataset CSV.
        geolocation_zip_prefixes: Optional set of ZIP prefixes from the geolocation lookup.
        customer_experience_summary: Optional list of overall experience metric results.
        customer_experience_metrics_link: Optional relative path to the metrics CSV.

    Returns:
        A complete HTML document as a string.
    '''
    logger.info("Rendering the combined project HTML report.")
    # Start the document with tabs, a mobile-friendly layout, and styling.
    summary = report["summary"]
    sections = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>Olist Customer Experience Report</title>",
        """<style>
            :root { color-scheme: light; font-family: Arial, sans-serif; color: #1f2937; }
            body { margin: 0; background: #f3f4f6; }
            main { max-width: 1200px; margin: 0 auto; padding: 28px 20px; }
            h1, h2, h3 { color: #111827; }
            h1 { margin-bottom: 8px; }
            h2 { margin-top: 32px; border-bottom: 1px solid #d1d5db; padding-bottom: 8px; }
            .meta, .muted { color: #6b7280; overflow-wrap: anywhere; }
            .tab-list { display: flex; flex-wrap: wrap; gap: 8px; margin: 20px 0; border-bottom: 1px solid #d1d5db; }
            .tab-button { border: 1px solid #d1d5db; border-bottom: 0; border-radius: 6px 6px 0 0; padding: 10px 16px; background: #e5e7eb; color: #374151; cursor: pointer; font-size: 1rem; }
            .tab-button.active { background: white; color: #111827; font-weight: bold; }
            .tab-panel[hidden] { display: none; }
            .summary { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; margin: 22px 0; }
            .card, section { background: white; border: 1px solid #e5e7eb; border-radius: 8px; padding: 16px; }
            .card strong { display: block; font-size: 1.5rem; margin-top: 6px; }
            section { margin: 16px 0; overflow-x: auto; }
            table { border-collapse: collapse; width: 100%; font-size: 0.9rem; }
            th, td { border-bottom: 1px solid #e5e7eb; padding: 9px 10px; text-align: left; vertical-align: top; }
            th { background: #f9fafb; position: sticky; top: 0; }
            tr:last-child td { border-bottom: 0; }
            .sample-block { margin: 12px 0; background: white; border: 1px solid #e5e7eb; border-radius: 8px; padding: 14px; }
            .sample-block summary { cursor: pointer; font-weight: normal; }
            .table-scroll { overflow-x: auto; margin-top: 12px; }
            .sample-block table { min-width: 900px; table-layout: fixed; }
            .sample-block td { max-width: 320px; overflow-wrap: anywhere; }
            .diagram-scroll { overflow-x: auto; margin: 18px 0; padding: 12px; background: white; border: 1px solid #e5e7eb; border-radius: 8px; }
            .relationship-diagram { display: block; width: 100%; min-width: 1050px; height: auto; }
            .relationship-node rect { fill: #eff6ff; stroke: #2563eb; stroke-width: 2; }
            .relationship-node text { fill: #111827; font-size: 16px; font-weight: 600; }
            .relationship-node .node-field { fill: #4b5563; font-size: 12px; font-weight: normal; }
            .relationship-edge { fill: none; stroke: #64748b; stroke-width: 2; }
            .geo-edge { stroke-dasharray: 6 4; }
            .arrow-head { fill: #64748b; }
            .edge-label { fill: #4b5563; font-size: 12px; text-anchor: middle; }
            .coverage-list { display: grid; gap: 12px; margin-bottom: 18px; }
            .coverage-row { display: grid; grid-template-columns: minmax(180px, 250px) minmax(100px, 1fr) minmax(200px, auto); gap: 12px; align-items: center; }
            .coverage-label { font-size: 0.9rem; }
            .coverage-row progress { width: 100%; height: 14px; accent-color: #2563eb; }
            .coverage-value { font-size: 0.85rem; text-align: right; white-space: nowrap; }
            .metric-visualizations { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 14px; margin: 16px 0; }
            .metric-visualization { display: grid; grid-template-columns: 150px minmax(0, 1fr); align-items: center; gap: 0 16px; padding: 14px; border: 1px solid #e5e7eb; border-radius: 8px; }
            .metric-visualization h3 { grid-column: 1 / -1; margin: 0 0 10px; }
            .metric-donut { display: block; width: 150px; max-width: 100%; height: auto; }
            .metric-donut-track { fill: none; stroke: #e5e7eb; stroke-width: 18; }
            .metric-donut-primary { fill: none; stroke-width: 18; }
            .metric-donut-value { fill: #111827; font-size: 18px; font-weight: bold; text-anchor: middle; }
            .metric-donut-caption { fill: #6b7280; font-size: 9px; text-anchor: middle; }
            .metric-legend { display: grid; gap: 8px; margin: 0; padding: 0; list-style: none; font-size: 0.9rem; }
            .metric-legend li { display: flex; align-items: center; gap: 8px; }
            .metric-swatch { flex: 0 0 12px; width: 12px; height: 12px; border-radius: 50%; }
            .metric-swatch-secondary { background: #e5e7eb; }
            .metric-bar-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 12px; margin: 16px 0; }
            .metric-bar-card { min-width: 0; padding: 14px; border: 1px solid #e5e7eb; border-radius: 8px; }
            .metric-bar-card h4 { margin: 0 0 10px; }
            .metric-bar-value { font-size: 1.35rem; }
            .metric-bar-track { height: 12px; margin: 12px 0 6px; overflow: hidden; background: #e5e7eb; border-radius: 999px; }
            .metric-bar-fill { display: block; height: 100%; border-radius: inherit; }
            .metric-bar-scale, .metric-bar-population { margin: 4px 0; font-size: 0.82rem; overflow-wrap: anywhere; }
            .error { color: #991b1b; font-weight: bold; }
            .warning { color: #92400e; font-weight: bold; }
            @media (max-width: 760px) { .coverage-row { grid-template-columns: 1fr; } .coverage-value { text-align: left; } }
            @media (max-width: 520px) { .metric-visualization { grid-template-columns: 1fr; } .metric-donut { margin: 0 auto 12px; } }
            @media (max-width: 600px) { main { padding: 18px 10px; } section { padding: 10px; } }
        </style>""",
        "</head>",
        "<body><main>",
        "<h1>Olist Customer Experience Report</h1>",
        '<div class="tab-list" role="tablist" aria-label="Report sections">',
        '<button id="relationships-tab" class="tab-button active" type="button" role="tab" '
        'aria-selected="true" aria-controls="relationships-panel" '
        'onclick="showReportTab(\'relationships-panel\', this)">Dataset Relationships</button>',
        '<button id="quality-tab" class="tab-button" type="button" role="tab" '
        'aria-selected="false" aria-controls="quality-panel" '
        'onclick="showReportTab(\'quality-panel\', this)">Data Quality Report</button>',
        '<button id="order-level-tab" class="tab-button" type="button" role="tab" '
        'aria-selected="false" aria-controls="order-level-panel" '
        'onclick="showReportTab(\'order-level-panel\', this)">Order-Level Dataset</button>',
        '<button id="customer-metrics-tab" class="tab-button" type="button" role="tab" '
        'aria-selected="false" aria-controls="customer-metrics-panel" '
        'onclick="showReportTab(\'customer-metrics-panel\', this)">Customer Experience Metrics</button>',
        "</div>",
        '<section id="relationships-panel" class="tab-panel" role="tabpanel" '
        'aria-labelledby="relationships-tab">',
        _render_relationship_report(datasets, geolocation_zip_prefixes),
        "</section>",
        '<section id="quality-panel" class="tab-panel" role="tabpanel" '
        'aria-labelledby="quality-tab" hidden>',
        "<h2>Data Quality Report</h2>",
        f'<p class="meta">Generated (UTC): {html.escape(str(report["generated_at_utc"]))}</p>',
        f'<p class="meta">Source: {html.escape(str(report["source_directory"]))}</p>',
        '<div class="summary">',
        f'<div class="card">Datasets<strong>{summary["dataset_count"]}</strong></div>',
        f'<div class="card">Total rows<strong>{summary["total_rows"]:,}</strong></div>',
        f'<div class="card">Findings<strong>{summary["issue_count"]}</strong></div>',
        f'<div class="card">Errors<strong>{summary["issues_by_severity"]["error"]}</strong></div>',
        f'<div class="card">Warnings<strong>{summary["issues_by_severity"]["warning"]}</strong></div>',
        "</div>",
        "<h2>Findings</h2>",
    ]

    # Show each quality finding, or a clear message when none were found.
    if report["issues"]:
        finding_rows = []
        description_cells = set()
        for row_index, issue in enumerate(report["issues"]):
            finding_rows.append(
                [
                    issue["severity"].upper(),
                    issue["table"],
                    issue["check"],
                    issue["count"],
                    ", ".join(issue.get("columns", [])),
                    _format_issue_description_html(issue),
                    issue.get("details", ""),
                    f'{len(issue.get("sample_rows", []))} example rows below'
                    if issue.get("sample_rows")
                    else "",
                ]
            )
            description_cells.add((row_index, 5))
        sections.append(
            _html_table(
                [
                    "Severity",
                    "Dataset",
                    "Check",
                    "Affected",
                    "Columns",
                    "Description",
                    "Details",
                    "Samples",
                ],
                finding_rows,
                trusted_html_cells=description_cells,
            )
        )
    else:
        sections.append('<p class="card">No configured quality issues found.</p>')

    # Render examples as expandable tables instead of dense JSON cells.
    sample_issues = [issue for issue in report["issues"] if issue.get("sample_rows")]
    if sample_issues:
        sections.append("<h3>Example rows for findings</h3>")
        for issue in sample_issues:
            sample_rows = issue["sample_rows"]
            sample_columns = list(sample_rows[0])
            sample_values = [
                [
                    "" if pd.isna(sample_row.get(column)) else sample_row.get(column)
                    for column in sample_columns
                ]
                for sample_row in sample_rows
            ]
            sections.append(
                '<details class="sample-block">'
                f'<summary><strong>{html.escape(str(issue["table"]))}: '
                f'{html.escape(str(issue["check"]))}</strong> '
                f'— {html.escape(_format_issue_example(issue))} '
                f'(first {len(sample_rows)} of {issue.get("sample_group_size", len(sample_rows))} rows)</summary>'
                '<div class="table-scroll">'
                f'{_html_table(sample_columns, sample_values)}'
                '</div></details>'
            )

    sections.append("<h2>Metric readiness</h2>")
    sections.append(
        '<p class="muted">Completeness is the share of eligible records with required values present and parseable. '
        "It does not certify value validity.</p>"
    )
    metric_rows = [
        [
            readiness["metric"],
            readiness["eligible_records"],
            readiness["complete_records"],
            readiness["incomplete_records"],
            (
                f'{readiness["completeness_percent"]:.2f}%'
                if readiness["completeness_percent"] is not None
                else "N/A"
            ),
            readiness["requirements"],
        ]
        for readiness in report.get("metric_readiness", [])
    ]
    sections.append(
        _html_table(
            [
                "Proposed metric",
                "Eligible records",
                "Complete records",
                "Incomplete records",
                "Completeness",
                "Required data / definition",
            ],
            metric_rows,
        )
    )

    sections.append("<h2>Recommended data handling</h2>")
    decision_rows = [
        [
            decision["area"],
            decision["recommendation"],
            decision["reason"],
        ]
        for decision in report.get("cleaning_decisions", [])
    ]
    sections.append(_html_table(["Area", "Recommendation", "Reason"], decision_rows))

    # Add a detailed column profile for every dataset.
    sections.append("<h2>Dataset profiles</h2>")
    for table, details in report["datasets"].items():
        sections.extend(
            [
                "<section>",
                f"<h3>{html.escape(str(table))} "
                f'<span class="muted">({html.escape(str(details["filename"]))})</span></h3>',
                f'<p class="muted">{details["rows"]:,} rows, {details["columns"]} columns, '
                f'{details["duplicate_rows"]:,} duplicate rows</p>',
            ]
        )

        column_rows = []
        for column, profile in details["column_profiles"].items():
            numeric_summary = profile.get("numeric_summary", {})
            numeric_text = ", ".join(
                f"{stat}: {numeric_summary[stat]}"
                for stat in ("min", "median", "mean", "max")
                if stat in numeric_summary
            )
            top_values = ", ".join(
                f"{entry['value']} ({entry['count']})"
                for entry in profile.get("top_values", [])
            )
            column_rows.append(
                [
                    column,
                    profile["dtype"],
                    profile["null_count"],
                    f'{profile["missing_percent"]:.2f}%',
                    profile["distinct_count"],
                    numeric_text,
                    top_values,
                ]
            )
        sections.append(
            _html_table(
                ["Column", "Type", "Missing", "Missing %", "Distinct", "Numeric summary", "Top values"],
                column_rows,
            )
        )

        order_status_counts = details.get("order_status_counts")
        if order_status_counts:
            sections.append("<h3>Order status counts</h3>")
            sections.append(
                _html_table(
                    ["Status", "Orders"],
                    [[status, count] for status, count in order_status_counts.items()],
                )
            )

        # Include date ranges when the dataset has configured date columns.
        date_rows = [
            [
                column,
                date_range["min"] or "N/A",
                date_range["max"] or "N/A",
                date_range["missing_count"],
                date_range["invalid_count"],
            ]
            for column, date_range in details.get("date_ranges", {}).items()
        ]
        if date_rows:
            sections.append("<h3>Date ranges</h3>")
            sections.append(
                _html_table(
                    ["Column", "Minimum", "Maximum", "Missing", "Invalid"],
                    date_rows,
                )
            )
        sections.append("</section>")

    # Close the quality panel, then add the analytical tabs and tab switching.
    sections.extend(
        [
            "</section>",
            '<section id="order-level-panel" class="tab-panel" role="tabpanel" '
            'aria-labelledby="order-level-tab" hidden>',
            _render_order_level_report(
                order_level_dataset,
                datasets["orders"].columns,
                order_level_dataset_link,
            ),
            "</section>",
            '<section id="customer-metrics-panel" class="tab-panel" role="tabpanel" '
            'aria-labelledby="customer-metrics-tab" hidden>',
            render_customer_experience_metrics_report(
                customer_experience_summary or [],
                customer_experience_metrics_link or "",
            ),
            "</section>",
            """<script>
                function showReportTab(panelId, button) {
                    document.querySelectorAll('.tab-panel').forEach(function(panel) {
                        panel.hidden = true;
                    });
                    document.querySelectorAll('.tab-button').forEach(function(tab) {
                        tab.classList.remove('active');
                        tab.setAttribute('aria-selected', 'false');
                    });
                    document.getElementById(panelId).hidden = false;
                    button.classList.add('active');
                    button.setAttribute('aria-selected', 'true');
                }
            </script>""",
            "</main></body>",
            "</html>",
        ]
    )
    return "\n".join(sections)


def _write_findings_csv(report, datasets, csv_path, check=None):
    '''Writes every record affected by a finding to an investigation-ready CSV.

    Args:
        report: Quality report dictionary produced by build_cleaning_report.
        datasets: Mapping of table names to the source DataFrames.
        csv_path: Path where the CSV export will be written.
        check: Optional quality-check name to include in this export.

    Returns:
        None. The CSV file is written to csv_path.
    '''
    logger.info("Writing quality findings CSV to %s.", csv_path)
    # Build a shared record-column set while retaining source column names.
    record_fields = []
    for dataframe in datasets.values():
        for column in dataframe.columns:
            field = f"record_{column}"
            if field not in record_fields:
                record_fields.append(field)

    # Include finding context and the source DataFrame row for each affected record.
    fieldnames = [
        "finding_severity",
        "finding_table",
        "finding_check",
        "finding_count",
        "finding_columns",
        "finding_details",
        "finding_description",
        "source_file",
        "source_row_number",
        *record_fields,
    ]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as findings_file:
        writer = csv.DictWriter(findings_file, fieldnames=fieldnames)
        writer.writeheader()
        for issue in report["issues"]:
            if check is not None and issue["check"] != check:
                continue
            table = issue["table"]
            positions = issue.get("affected_row_indices", [])
            base_row = {
                "finding_severity": issue["severity"],
                "finding_table": table,
                "finding_check": issue["check"],
                "finding_count": issue["count"],
                "finding_columns": ", ".join(issue.get("columns", [])),
                "finding_details": issue.get("details", ""),
                "finding_description": issue["description"],
                "source_file": report["datasets"].get(table, {}).get("filename", ""),
            }

            # Keep findings without identifiable source rows visible in the export.
            if not positions:
                writer.writerow(base_row)
                continue

            # Write one CSV row per affected source record, even when findings overlap.
            dataframe = datasets[table]
            for position in positions:
                record = dataframe.iloc[position]
                csv_row = {
                    **base_row,
                    "source_row_number": position + 1,
                }
                for column, value in record.items():
                    csv_row[f"record_{column}"] = "" if pd.isna(value) else value
                writer.writerow(csv_row)


def _write_original_finding_rows_csv(report, datasets, csv_path, check):
    '''Writes affected records with only their original source-table columns.

    Args:
        report: Quality report dictionary produced by build_cleaning_report.
        datasets: Mapping of table names to the source DataFrames.
        csv_path: Path where the original records will be written.
        check: Quality-check name selecting the affected records.

    Returns:
        None. The original source records are written to csv_path.
    '''
    logger.info("Writing original %s finding rows to %s.", check, csv_path)
    # Gather affected row positions and ensure the export has one source schema.
    issues = [issue for issue in report["issues"] if issue["check"] == check]
    source_tables = {issue["table"] for issue in issues}
    if len(source_tables) > 1:
        raise ValueError(
            f"Cannot export original rows for {check} from multiple tables to one CSV."
        )
    if not source_tables:
        csv_path.write_text("", encoding="utf-8-sig")
        return

    table = source_tables.pop()
    positions = sorted(
        {
            position
            for issue in issues
            for position in issue.get("affected_row_indices", [])
        }
    )
    primary_key_columns = PRIMARY_KEYS.get(table, [])
    missing_key_columns = [
        column for column in primary_key_columns if column not in datasets[table].columns
    ]
    if not primary_key_columns or missing_key_columns:
        raise ValueError(
            f"Cannot sort {check} records because {table} is missing primary-key columns: "
            f"{missing_key_columns or primary_key_columns}."
        )

    # Keep original source columns and order affected records by the table's primary key.
    affected_rows = datasets[table].iloc[positions].sort_values(
        by=primary_key_columns,
        kind="stable",
    )
    affected_rows.to_csv(
        csv_path,
        index=False,
        encoding="utf-8-sig",
    )


def _write_relationship_csvs(datasets, geolocation_zip_prefixes, output_dir):
    '''Writes relationship summaries and match coverage to separate CSV files.

    Args:
        datasets: Mapping of table names to the source DataFrames.
        geolocation_zip_prefixes: Optional set of ZIP prefixes from the geolocation lookup.
        output_dir: Directory where the relationship CSV files will be written.

    Returns:
        A tuple containing the relationship summary and coverage CSV paths.
    '''
    logger.info("Writing relationship CSV exports to %s.", output_dir)
    relationships_path = output_dir / "data_relationships.csv"
    coverage_path = output_dir / "relationship_match_coverage.csv"

    with relationships_path.open("w", encoding="utf-8-sig", newline="") as output_file:
        writer = csv.writer(output_file)
        writer.writerow(["relationship", "how_records_connect", "observed_in_dataset"])
        writer.writerows(_relationship_rows(datasets, geolocation_zip_prefixes))

    with coverage_path.open("w", encoding="utf-8-sig", newline="") as output_file:
        writer = csv.writer(output_file)
        writer.writerow(
            [
                "relationship",
                "matched_records",
                "total_records",
                "coverage_percentage",
            ]
        )
        for label, matched, total in _relationship_coverage_rows(
            datasets,
            geolocation_zip_prefixes,
        ):
            percentage = round(matched / total * 100, 2) if total else 0
            writer.writerow([label, matched, total, percentage])

    return relationships_path, coverage_path


def write_cleaning_report(
    report,
    output_dir,
    datasets,
    order_level_dataset,
    order_level_dataset_path,
    geolocation_zip_prefixes=None,
    customer_experience_summary=None,
    customer_experience_metrics_path=None,
):
    '''Writes the project HTML report and organized relationship and quality outputs.

    Args:
        report: Quality report dictionary produced by build_cleaning_report.
        output_dir: Root reports directory.
        datasets: Mapping of table names to the source DataFrames.
        order_level_dataset: One-row-per-order analytical DataFrame.
        order_level_dataset_path: Path where the order-level CSV is written.
        geolocation_zip_prefixes: Optional set of ZIP prefixes for the relationship overview.
        customer_experience_summary: Optional metric results for the customer-experience tab.
        customer_experience_metrics_path: Optional path where the order-level metrics CSV is written.

    Returns:
        A tuple containing JSON, text, HTML, quality CSV, check-specific CSV, and
        relationship CSV paths.
    '''
    logger.info("Writing project reports to %s.", output_dir)
    # Keep the combined report at the root and organize its data exports by topic.
    reports_dir = Path(output_dir)
    project_reports_dir = reports_dir / "data_relationships_and_quality"
    relationships_dir = project_reports_dir / "data_relationships"
    quality_dir = project_reports_dir / "data_quality"
    reports_dir.mkdir(parents=True, exist_ok=True)
    relationships_dir.mkdir(parents=True, exist_ok=True)
    quality_dir.mkdir(parents=True, exist_ok=True)
    json_path = quality_dir / "data_relationship_and_quality.json"
    text_path = quality_dir / "data_relationship_and_quality.txt"
    html_path = reports_dir / "olist_customer_experience_report.html"
    order_level_dataset_link = Path(
        os.path.relpath(order_level_dataset_path, reports_dir)
    ).as_posix()
    customer_experience_metrics_link = (
        Path(os.path.relpath(customer_experience_metrics_path, reports_dir)).as_posix()
        if customer_experience_metrics_path is not None
        else ""
    )
    csv_path = quality_dir / "data_quality_findings.csv"
    check_csv_paths = {
        "duplicate_primary_key": quality_dir / "duplicate_primary_key.csv",
        "unmatched_foreign_key": quality_dir / "unmatched_foreign_key.csv",
        "timestamp_order_violation": quality_dir / "timestamp_order_violation.csv",
    }
    relationship_csv_paths = _write_relationship_csvs(
        datasets,
        geolocation_zip_prefixes,
        relationships_dir,
    )

    # Save the structured report without internal row positions used by the CSV export.
    json_report = {
        **report,
        "issues": [
            {
                key: value
                for key, value in issue.items()
                if key != "affected_row_indices"
            }
            for issue in report["issues"]
        ],
    }
    with json_path.open("w", encoding="utf-8") as report_file:
        json.dump(json_report, report_file, indent=2, ensure_ascii=False, default=str)

    # Build the readable text summary and append per-dataset details.
    lines = [
        "DATA RELATIONSHIP AND QUALITY REPORT",
        f"Generated (UTC): {report['generated_at_utc']}",
        f"Source directory: {report['source_directory']}",
        f"Datasets: {report['summary']['dataset_count']}",
        f"Total rows: {report['summary']['total_rows']:,}",
        f"Issues: {report['summary']['issue_count']} "
        f"(errors: {report['summary']['issues_by_severity']['error']}, "
        f"warnings: {report['summary']['issues_by_severity']['warning']})",
        "",
    ]

    for table, details in report["datasets"].items():
        lines.append(
            f"{table} ({details['filename']}): "
            f"{details['rows']:,} rows x {details['columns']} columns; "
            f"{details['duplicate_rows']:,} duplicate rows"
        )
        for column, profile in details["column_profiles"].items():
            line = (
                f"  {column}: dtype={profile['dtype']}, "
                f"missing={profile['null_count']:,} ({profile['missing_percent']:.2f}%), "
                f"distinct={profile['distinct_count']:,}"
            )
            if "numeric_summary" in profile:
                summary = profile["numeric_summary"]
                line += (
                    f", min={summary['min']}, median={summary['median']}, "
                    f"mean={summary['mean']}, max={summary['max']}"
                )
            if "top_values" in profile:
                line += f", top_values={profile['top_values']}"
            lines.append(line)
        if "order_status_counts" in details:
            lines.append(f"  order_status_counts={details['order_status_counts']}")
        for column, date_range in details.get("date_ranges", {}).items():
            lines.append(
                f"  {column} date range: {date_range['min']} to {date_range['max']}; "
                f"missing={date_range['missing_count']:,}; "
                f"invalid={date_range['invalid_count']:,}"
            )
        lines.append("")

    lines.append("METRIC READINESS")
    for readiness in report.get("metric_readiness", []):
        completeness = (
            f"{readiness['completeness_percent']:.2f}%"
            if readiness["completeness_percent"] is not None
            else "N/A"
        )
        lines.append(
            f"  {readiness['metric']}: complete="
            f"{readiness['complete_records']:,}/{readiness['eligible_records']:,} "
            f"({completeness}); incomplete={readiness['incomplete_records']:,}; "
            f"requirements={readiness['requirements']}"
        )
    lines.append("")

    lines.append("RECOMMENDED DATA HANDLING")
    for decision in report.get("cleaning_decisions", []):
        lines.append(f"  {decision['area']}:")
        lines.append(f"    Recommendation: {decision['recommendation']}")
        lines.append(f"    Reason: {decision['reason']}")
    lines.append("")

    # Append quality findings after the dataset profiles.
    lines.append("FINDINGS")
    if report["issues"]:
        for issue in report["issues"]:
            columns = f" columns={issue['columns']}" if "columns" in issue else ""
            details = f" ({issue['details']})" if "details" in issue else ""
            lines.append(
                f"  [{issue['severity'].upper()}] {issue['table']}: "
                f"{issue['check']} count={issue['count']}{columns}{details}"
            )
            lines.append(f"    What this means: {issue['description']}")
            example = _format_issue_example(issue)
            if example:
                lines.append(f"    Example: {example}")
            if issue.get("sample_rows"):
                lines.append(
                    f"    First {len(issue['sample_rows'])} of "
                    f"{issue.get('sample_group_size', len(issue['sample_rows']))} example rows:"
                )
                lines.append(f"      {json.dumps(issue['sample_rows'], ensure_ascii=False, default=str)}")
    else:
        lines.append("  No configured quality issues found.")

    # Write text, HTML, and CSV outputs, then return every generated path.
    text_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    html_path.write_text(
        _render_html_report(
            report,
            datasets,
            order_level_dataset,
            order_level_dataset_link,
            geolocation_zip_prefixes,
            customer_experience_summary,
            customer_experience_metrics_link,
        ),
        encoding="utf-8",
    )
    for check, check_csv_path in check_csv_paths.items():
        _write_original_finding_rows_csv(report, datasets, check_csv_path, check)
    _write_findings_csv(report, datasets, csv_path)
    return (
        json_path,
        text_path,
        html_path,
        csv_path,
        *check_csv_paths.values(),
        *relationship_csv_paths,
    )
