'''Profiles source tables and builds structured data-quality findings.

Inputs:
    Source DataFrames and source metadata.
Outputs:
    A report dictionary containing profiles, findings, and metric-readiness summaries.
'''

import logging
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd

if __package__:
    from .data_quality_report_formatters import MAX_IMPLAUSIBLE_DELIVERY_DAYS
else:
    from data_quality_report_formatters import MAX_IMPLAUSIBLE_DELIVERY_DAYS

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


def build_data_quality_check(datasets, source_dir, dataset_filenames):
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
