'''Writes report files and structured data-quality and relationship findings.

Inputs:
    The quality report, source datasets, order-level data, metric summaries, and paths.
Outputs:
    JSON, text, HTML, and CSV files, plus their paths.
'''

import csv
import json
import logging
import os
from pathlib import Path
import pandas as pd

if __package__:
    from .data_quality import PRIMARY_KEYS
    from .data_quality_report_formatters import _format_issue_example
    from .html_report_renderer import render_project_report_html
else:
    from data_quality import PRIMARY_KEYS
    from data_quality_report_formatters import _format_issue_example
    from html_report_renderer import render_project_report_html


logger = logging.getLogger(__name__)


def _write_findings_csv(report, datasets, csv_path, check=None):
    '''Writes every record affected by a finding to an investigation-ready CSV.

    Args:
        report: Quality report dictionary produced by build_data_quality_check.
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
        report: Quality report dictionary produced by build_data_quality_check.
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


def _write_relationship_csvs(relationship_analysis, output_dir):
    '''Writes relationship summaries and match coverage to separate CSV files.

    Args:
        relationship_analysis: Output returned by establish_dataset_relationships.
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
        writer.writerows(relationship_analysis["relationship_rows"])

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
        for label, matched, total in relationship_analysis["coverage_rows"]:
            percentage = round(matched / total * 100, 2) if total else 0
            writer.writerow([label, matched, total, percentage])

    return relationships_path, coverage_path


def write_report_files(
    report,
    output_dir,
    datasets,
    relationship_analysis,
    order_level_dataset,
    order_level_dataset_path,
    customer_experience_summary=None,
    customer_experience_metrics_path=None,
    customer_experience_analysis=None,
    customer_experience_analysis_path=None,
    customer_experience_associations=None,
    customer_experience_associations_path=None,
):
    '''Writes the project HTML report and organized relationship and quality outputs.

    Args:
        report: Quality report dictionary produced by build_data_quality_check.
        output_dir: Root reports directory.
        datasets: Mapping of table names to the source DataFrames.
        relationship_analysis: Output returned by establish_dataset_relationships.
        order_level_dataset: One-row-per-order analytical DataFrame.
        order_level_dataset_path: Path where the order-level CSV is written.
        customer_experience_summary: Optional metric results for the customer-experience tab.
        customer_experience_metrics_path: Optional path where the order-level metrics CSV is written.
        customer_experience_analysis: Optional grouped customer-experience results.
        customer_experience_analysis_path: Optional path to the grouped analysis CSV.
        customer_experience_associations: Optional low-review association results.
        customer_experience_associations_path: Optional path to the associations CSV.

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
    customer_experience_analysis_link = (
        Path(os.path.relpath(customer_experience_analysis_path, reports_dir)).as_posix()
        if customer_experience_analysis_path is not None
        else ""
    )
    customer_experience_associations_link = (
        Path(
            os.path.relpath(customer_experience_associations_path, reports_dir)
        ).as_posix()
        if customer_experience_associations_path is not None
        else ""
    )
    csv_path = quality_dir / "data_quality_findings.csv"
    check_csv_paths = {
        "duplicate_primary_key": quality_dir / "duplicate_primary_key.csv",
        "unmatched_foreign_key": quality_dir / "unmatched_foreign_key.csv",
        "timestamp_order_violation": quality_dir / "timestamp_order_violation.csv",
    }
    relationship_csv_paths = _write_relationship_csvs(
        relationship_analysis,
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
        render_project_report_html(
            report,
            datasets,
            relationship_analysis,
            order_level_dataset,
            order_level_dataset_link,
            customer_experience_summary,
            customer_experience_metrics_link,
            customer_experience_analysis,
            customer_experience_analysis_link,
            customer_experience_associations,
            customer_experience_associations_link,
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
