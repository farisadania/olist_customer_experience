'''Profiles dataset tables, checks data quality, and writes CSV, text, JSON, and HTML reports.

Inputs:
    A mapping of table names to DataFrames, the source directory, and source filenames.
Outputs:
    A quality report dictionary and CSV, JSON, text, and HTML report files in the requested output directory.
'''

import csv
import html
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd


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

ISSUE_DESCRIPTIONS = {
    "empty_dataset": "No rows were loaded from this file. Check that the source file contains data.",
    "duplicate_rows": "These rows match across every column, so the same complete record appears more than once.",
    "primary_key_columns_missing": "The expected ID column is missing, so rows in this table cannot be reliably identified.",
    "null_primary_key": "Some rows are missing a value that should identify them.",
    "duplicate_primary_key": "A value that should identify one row appears in multiple rows.",
    "date_column_missing": "An expected date column is missing, so its timeline cannot be checked.",
    "invalid_date_values": "Some non-empty values could not be read as dates.",
    "foreign_key_column_missing": "A relationship column is missing, so the link between these tables cannot be checked.",
    "unmatched_foreign_key": "Some values do not have a matching record in the referenced table.",
    "numeric_check_column_missing": "A numeric column needed for a value check is missing.",
    "invalid_numeric_values": "Some non-empty values could not be read as numbers.",
    "numeric_value_out_of_range": "Some numbers are outside the expected range.",
    "timestamp_order_violation": "The two dates are present, but their order conflicts with the expected event sequence.",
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
        sample_group_size: Total number of rows matching the example duplicate key.
        foreign_key_example: Optional unmatched foreign-key value and its reference.
        timestamp_example: Optional values demonstrating an unexpected date order.
        affected_row_indices: Optional zero-based row positions for every affected record.

    Returns:
        None. The issues list is updated in place.
    '''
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
    if duplicate_key_example is not None:
        issue["duplicate_key_example"] = duplicate_key_example
        issue["sample_group_size"] = int(sample_group_size)
    if foreign_key_example is not None:
        issue["foreign_key_example"] = foreign_key_example
        issue["sample_group_size"] = int(sample_group_size)
    if timestamp_example is not None:
        issue["timestamp_example"] = timestamp_example
        issue["sample_group_size"] = int(sample_group_size)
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
            "is expected to happen first. Check the dates for the affected records."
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
            "Check the dates for the affected records."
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


def build_cleaning_report(datasets, source_dir, dataset_filenames):
    '''Profiles tables and checks their keys, relationships, value ranges, and dates.

    Args:
        datasets: Mapping of table names to their source DataFrames.
        source_dir: Directory containing the source dataset files.
        dataset_filenames: Mapping of table names to their source filenames.

    Returns:
        A dictionary containing dataset profiles, quality findings, and summary counts.
    '''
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
            invalid_count = int((dataframe[column].notna() & parsed.isna()).sum())
            parsed_dates[(table, column)] = parsed
            non_null_dates = parsed.dropna()
            dataset_reports[table].setdefault("date_ranges", {})[column] = {
                "min": non_null_dates.min().isoformat() if not non_null_dates.empty else None,
                "max": non_null_dates.max().isoformat() if not non_null_dates.empty else None,
                "invalid_count": invalid_count,
            }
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


def _render_html_report(report):
    '''Renders the quality report as a complete, browser-viewable HTML document.

    Args:
        report: Quality report dictionary produced by build_cleaning_report.

    Returns:
        A complete HTML document as a string.
    '''
    # Start the document with metadata, a mobile-friendly layout, and styling.
    summary = report["summary"]
    sections = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>Data Cleaning Report</title>",
        """<style>
            :root { color-scheme: light; font-family: Arial, sans-serif; color: #1f2937; }
            body { margin: 0; background: #f3f4f6; }
            main { max-width: 1200px; margin: 0 auto; padding: 28px 20px; }
            h1, h2, h3 { color: #111827; }
            h1 { margin-bottom: 8px; }
            h2 { margin-top: 32px; border-bottom: 1px solid #d1d5db; padding-bottom: 8px; }
            .meta, .muted { color: #6b7280; overflow-wrap: anywhere; }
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
            .error { color: #991b1b; font-weight: bold; }
            .warning { color: #92400e; font-weight: bold; }
            @media (max-width: 600px) { main { padding: 18px 10px; } section { padding: 10px; } }
        </style>""",
        "</head>",
        "<body><main>",
        "<h1>Data Cleaning Report</h1>",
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

        # Include date ranges when the dataset has configured date columns.
        date_rows = [
            [column, date_range["min"] or "N/A", date_range["max"] or "N/A", date_range["invalid_count"]]
            for column, date_range in details.get("date_ranges", {}).items()
        ]
        if date_rows:
            sections.append("<h3>Date ranges</h3>")
            sections.append(_html_table(["Column", "Minimum", "Maximum", "Invalid"], date_rows))
        sections.append("</section>")

    # Close the document and return the complete HTML string.
    sections.extend(["</main></body>", "</html>"])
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


def write_cleaning_report(report, output_dir, datasets):
    '''Writes the completed report as CSV, JSON, readable text, and browser-viewable HTML.

    Args:
        report: Quality report dictionary produced by build_cleaning_report.
        output_dir: Directory where the report files will be written.
        datasets: Mapping of table names to the source DataFrames.

    Returns:
        A tuple containing JSON, text, HTML, combined CSV, and check-specific CSV paths.
    '''
    # Create the output folder and define all report file paths.
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "data_cleaning_report.json"
    text_path = output_dir / "data_cleaning_report.txt"
    html_path = output_dir / "data_cleaning_report.html"
    csv_path = output_dir / "data_quality_findings.csv"
    check_csv_paths = {
        "duplicate_primary_key": output_dir / "duplicate_primary_key.csv",
        "unmatched_foreign_key": output_dir / "unmatched_foreign_key.csv",
        "timestamp_order_violation": output_dir / "timestamp_order_violation.csv",
    }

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
        "DATA CLEANING REPORT",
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
        for column, date_range in details.get("date_ranges", {}).items():
            lines.append(
                f"  {column} date range: {date_range['min']} to {date_range['max']}; "
                f"invalid={date_range['invalid_count']:,}"
            )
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
    html_path.write_text(_render_html_report(report), encoding="utf-8")
    for check, check_csv_path in check_csv_paths.items():
        _write_original_finding_rows_csv(report, datasets, check_csv_path, check)
    _write_findings_csv(report, datasets, csv_path)
    return json_path, text_path, html_path, csv_path, *check_csv_paths.values()
