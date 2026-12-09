'''Renders the project report sections and assembles them into HTML.

Inputs:
    A structured quality report, source datasets, and optional output links.
Outputs:
    A complete HTML document containing relationship, quality, order-level,
    and customer-experience tabs.
'''

import html
import json
import logging
import math
import pandas as pd

if __package__:
    from .data_quality_report_formatters import _format_issue_example
else:
    from data_quality_report_formatters import _format_issue_example


logger = logging.getLogger(__name__)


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


def _render_relationship_coverage(coverage_rows):
    '''Renders relationship match coverage as accessible progress bars.

    Args:
        coverage_rows: Matched and total counts for each relationship.

    Returns:
        HTML markup for the relationship coverage bars.
    '''
    logger.info("Rendering relationship coverage.")
    sections = [
        "<h3>Relationship match coverage</h3>",
        '<p class="muted">Each bar shows matched records out of the relationship-specific total.</p>',
        '<div class="coverage-list">',
    ]
    for label, matched, total in coverage_rows:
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


def build_relationships_report(relationship_analysis):
    '''Renders the dataset relationship overview as an HTML table.

    Args:
        relationship_analysis: Output from establish_dataset_relationships.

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
            _render_relationship_coverage(relationship_analysis["coverage_rows"]),
            _html_table(
                ["Relationship", "How records connect", "Observed in this dataset"],
                relationship_analysis["relationship_rows"],
            ),
        ]
    )


def build_order_level_report(order_level_dataset, order_columns, dataset_link):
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


REPORT_STYLES = """<style>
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
.analysis-controls { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 14px; align-items: end; margin: 18px 0; }
.analysis-control { display: grid; gap: 6px; color: #4b5563; font-size: 0.82rem; font-weight: 600; }
.analysis-control select { width: 100%; min-width: 0; padding: 10px 12px; border: 1px solid #cbd5e1; border-radius: 7px; background: white; color: #1f2937; font: inherit; font-size: 0.95rem; }
.analysis-download { display: inline-flex; min-height: 40px; align-items: center; justify-content: center; padding: 0 14px; border-radius: 7px; background: #2563eb; color: white; font-weight: 600; text-decoration: none; }
.analysis-overall { margin: 12px 0; padding: 12px 14px; border: 1px solid #dbeafe; border-radius: 8px; background: #eff6ff; }
.analysis-chart-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin: 16px 0; }
.analysis-chart-panel { min-width: 0; padding: 16px; border: 1px solid #e5e7eb; border-radius: 8px; background: white; }
.analysis-chart-panel h3 { margin: 0 0 8px; }
.analysis-chart-row { display: grid; grid-template-columns: minmax(130px, 190px) minmax(80px, 1fr) minmax(70px, auto); gap: 10px; align-items: center; min-height: 54px; border-radius: 6px; }
.analysis-chart-row:focus-visible { outline: 3px solid #93c5fd; outline-offset: 2px; }
.analysis-group-name { display: block; overflow-wrap: anywhere; font-size: 0.86rem; font-weight: 600; }
.analysis-group-count { display: block; margin-top: 3px; color: #6b7280; font-size: 0.75rem; }
.analysis-chart-track { position: relative; height: 14px; overflow: hidden; border-radius: 999px; background: #eef1f5; }
.analysis-chart-bar { position: absolute; top: 0; height: 100%; border-radius: inherit; }
.analysis-chart-bar.high { background: #d94d4d; }
.analysis-chart-bar.low { background: #168a78; }
.analysis-zero-line, .analysis-benchmark-line { position: absolute; top: -3px; bottom: -3px; width: 0; border-left: 1px solid #d1d5db; }
.analysis-benchmark-line { z-index: 1; border-left: 2px dashed #42526b; }
.analysis-chart-value { white-space: nowrap; text-align: right; font-size: 0.85rem; font-weight: 700; }
.analysis-chart-axis { display: flex; justify-content: space-between; margin: 8px 76px 0 200px; color: #6b7280; font-size: 0.72rem; }
.analysis-chart-empty { padding: 24px 8px; color: #6b7280; text-align: center; }
.analysis-chart-tooltip { position: fixed; z-index: 1000; max-width: 320px; padding: 10px 12px; border-radius: 8px; background: #142238; color: white; box-shadow: 0 8px 24px #0f172a33; font-size: 0.82rem; line-height: 1.5; pointer-events: none; white-space: pre-line; }
.analysis-chart-tooltip[hidden] { display: none; }
.analysis-chart-legend { display: flex; flex-wrap: wrap; gap: 16px; align-items: center; margin: 8px 0; color: #6b7280; font-size: 0.82rem; }
.analysis-legend-line { display: inline-block; width: 28px; margin-right: 6px; border-top: 2px dashed #42526b; vertical-align: middle; }
.association-visualization { margin: 16px 0 24px; padding: 16px; border: 1px solid #e5e7eb; border-radius: 8px; background: white; }
.association-visualization h4 { margin: 0 0 8px; }
.association-visual-control { display: grid; max-width: 420px; gap: 6px; margin: 12px 0; color: #4b5563; font-size: 0.86rem; font-weight: 600; }
.association-visual-control select { width: 100%; padding: 9px 11px; border: 1px solid #cbd5e1; border-radius: 7px; background: white; color: #1f2937; font: inherit; }
.association-chart-legend { display: flex; flex-wrap: wrap; gap: 14px; align-items: center; margin: 10px 0; color: #6b7280; font-size: 0.8rem; }
.association-legend-bar { display: inline-block; width: 15px; height: 10px; margin-right: 5px; border-radius: 3px; background: #4c78a8; vertical-align: middle; }
.association-legend-ci { display: inline-block; width: 20px; margin-right: 5px; border-top: 2px solid #142238; vertical-align: middle; }
.association-legend-benchmark { display: inline-block; height: 13px; margin-right: 7px; border-left: 2px dashed #d94d4d; vertical-align: middle; }
.association-rate-chart { display: grid; gap: 5px; }
.association-rate-row { display: grid; grid-template-columns: minmax(130px, 210px) minmax(90px, 1fr) minmax(56px, auto); gap: 12px; align-items: center; min-height: 48px; }
.association-rate-label { display: block; overflow-wrap: anywhere; font-size: 0.86rem; font-weight: 600; }
.association-rate-count { display: block; margin-top: 3px; color: #6b7280; font-size: 0.74rem; }
.association-rate-track { position: relative; height: 17px; overflow: visible; border-radius: 999px; background: #eef1f5; }
.association-rate-bar { position: absolute; top: 0; left: 0; height: 100%; border-radius: inherit; background: #4c78a8; }
.association-rate-ci { position: absolute; z-index: 2; top: 50%; height: 2px; background: #142238; transform: translateY(-50%); }
.association-rate-ci::before, .association-rate-ci::after { position: absolute; top: -3px; height: 8px; border-left: 1px solid #142238; content: ""; }
.association-rate-ci::before { left: 0; }
.association-rate-ci::after { right: 0; }
.association-rate-benchmark { position: absolute; z-index: 3; top: -4px; bottom: -4px; border-left: 2px dashed #d94d4d; }
.association-rate-value { white-space: nowrap; text-align: right; font-size: 0.85rem; font-weight: 700; }
.association-rate-axis { display: grid; grid-template-columns: minmax(130px, 210px) minmax(90px, 1fr) minmax(56px, auto); gap: 12px; margin-top: 7px; color: #6b7280; font-size: 0.72rem; }
.association-rate-axis-values { display: flex; justify-content: space-between; }
.association-chart-empty { padding: 18px 8px; color: #6b7280; }
.association-adjusted-summary { margin-top: 18px; padding: 12px 14px; border: 1px solid #dbeafe; border-radius: 8px; background: #eff6ff; }
.association-adjusted-summary p { margin: 5px 0; }
.association-adjusted-detail { color: #4b5563; font-size: 0.82rem; }
.error { color: #991b1b; font-weight: bold; }
.warning { color: #92400e; font-weight: bold; }
@media (max-width: 760px) { .coverage-row { grid-template-columns: 1fr; } .coverage-value { text-align: left; } }
@media (max-width: 520px) { .metric-visualization { grid-template-columns: 1fr; } .metric-donut { margin: 0 auto 12px; } }
@media (max-width: 860px) { .analysis-chart-grid { grid-template-columns: 1fr; } .analysis-chart-axis { margin-left: min(200px, 30vw); } }
@media (max-width: 520px) { .analysis-chart-row { grid-template-columns: minmax(90px, 1fr) minmax(60px, 1.2fr) auto; gap: 7px; } .analysis-chart-axis { margin-left: 30%; margin-right: 54px; } }
@media (max-width: 600px) { .association-rate-row, .association-rate-axis { grid-template-columns: minmax(90px, 1fr) minmax(70px, 1.2fr) auto; gap: 7px; } }
@media (max-width: 600px) { main { padding: 18px 10px; } section { padding: 10px; } }
</style>"""


def build_data_quality_report(report):
    '''Builds the HTML content for the data-quality report tab.

    Args:
        report: Structured findings and profiles from build_data_quality_check.

    Returns:
        HTML markup for the data-quality section.
    '''
    logger.info("Rendering the data-quality report section.")
    summary = report["summary"]
    sections = [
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
    return "".join(sections)


def render_project_report_html(
    report,
    datasets,
    relationship_analysis,
    order_level_dataset,
    order_level_dataset_link,
    customer_experience_summary=None,
    customer_experience_metrics_link=None,
    customer_experience_analysis=None,
    customer_experience_analysis_link=None,
    customer_experience_associations=None,
    customer_experience_associations_link=None,
):
    '''Assembles the four report sections into the project HTML report.

    Args:
        report: Structured data-quality findings and profiles.
        datasets: Mapping of source table names to their DataFrames.
        relationship_analysis: Output from establish_dataset_relationships.
        order_level_dataset: One-row-per-order analytical DataFrame.
        order_level_dataset_link: Relative link to the order-level CSV.
        customer_experience_summary: Optional list of metric results.
        customer_experience_metrics_link: Optional relative link to the metrics CSV.
        customer_experience_analysis: Optional grouped metric analysis results.
        customer_experience_analysis_link: Optional relative link to the analysis CSV.
        customer_experience_associations: Optional low-review association results.
        customer_experience_associations_link: Optional relative link to the
            association analysis CSV.

    Returns:
        A complete HTML document as a string.
    '''
    logger.info("Rendering the combined project HTML report.")
    sections = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>Olist Customer Experience Report</title>",
        REPORT_STYLES,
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
        'onclick="showReportTab(\'customer-metrics-panel\', this)">Customer Experience</button>',
        "</div>",
        '<section id="relationships-panel" class="tab-panel" role="tabpanel" '
        'aria-labelledby="relationships-tab">',
        build_relationships_report(relationship_analysis),
        "</section>",
        '<section id="quality-panel" class="tab-panel" role="tabpanel" '
        'aria-labelledby="quality-tab" hidden>',
        build_data_quality_report(report),
        "</section>",
        '<section id="order-level-panel" class="tab-panel" role="tabpanel" '
        'aria-labelledby="order-level-tab" hidden>',
        build_order_level_report(
            order_level_dataset,
            datasets["orders"].columns,
            order_level_dataset_link,
        ),
        "</section>",
        '<section id="customer-metrics-panel" class="tab-panel" role="tabpanel" '
        'aria-labelledby="customer-metrics-tab" hidden>',
        build_customer_metrics_report(
            customer_experience_summary or [],
            customer_experience_metrics_link or "",
        ),
        (
            build_customer_experience_analysis_report(
                customer_experience_analysis,
                customer_experience_analysis_link or "",
            )
            if customer_experience_analysis is not None
            else ""
        ),
        (
            build_customer_experience_association_report(
                customer_experience_associations,
                customer_experience_associations_link or "",
            )
            if customer_experience_associations is not None
            else ""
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
    return "\n".join(sections)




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
    '''Renders an accessible two-part SVG donut chart with population counts.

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
    circumference = 2 * math.pi * 48
    primary_arc = circumference * proportion
    secondary_arc = circumference - primary_arc
    safe_id = html.escape(chart_id, quote=True)
    safe_title = html.escape(title)
    safe_primary_label = html.escape(primary_label)
    safe_secondary_label = html.escape(secondary_label)
    display_percent = f"{proportion * 100:.2f}%" if denominator else "N/A"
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
        formatted_value = _format_metric_value(metric)
        fill_percent = min(max(value / scale_maximum * 100, 0), 100)

    if metric["numerator"] is not None and metric["denominator"] is not None:
        population_count = (
            f'{metric["numerator"]:,} / {metric["denominator"]:,} '
            f"{population_label}"
        )
    elif metric["sample_size"] is not None:
        population_count = f'{metric["sample_size"]:,} {population_label}'
    else:
        population_count = f"No eligible {population_label}"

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


def _format_metric_value(metric):
    '''Formats one metric result with the unit used in its summary record.

    Args:
        metric: Summary metric record.

    Returns:
        A formatted value suitable for HTML display.
    '''
    logger.info("Formatting report value for %s.", metric["metric"])
    value = metric["value"]
    if value is None:
        return "N/A"
    if metric["unit"] == "percent":
        return f"{value:.2f}%"
    if metric["unit"] == "days":
        return f"{value:.2f} days"
    return f"{value:.2f} / 5"


def _render_distribution_visualizations(summary_by_name):
    '''Builds the delivery-timeliness and review-outcome donut charts.

    Args:
        summary_by_name: Summary metric records indexed by metric name.

    Returns:
        HTML markup for available distribution charts.
    '''
    logger.info("Rendering metric distribution charts.")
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
    return "".join(visualizations)


def _render_additional_metric_visualizations(summary_by_name):
    '''Builds unit-scaled bar cards for the remaining customer metrics.

    Args:
        summary_by_name: Summary metric records indexed by metric name.

    Returns:
        HTML markup for any additional metric bar cards.
    '''
    logger.info("Rendering additional customer-experience metric charts.")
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
        ("Repeat-order rate", 100, "0-100%", "#059669", "unique customer IDs"),
    ]
    bars = [
        _render_metric_bar(
            summary_by_name[metric_name],
            scale_maximum,
            scale_label,
            color,
            population_label,
        )
        for metric_name, scale_maximum, scale_label, color, population_label in bar_specs
        if metric_name in summary_by_name
    ]
    return "".join(bars)


def _render_metrics_table(summary):
    '''Renders metric values, sample counts, and definitions as an HTML table.

    Args:
        summary: Summary metric records.

    Returns:
        HTML table markup.
    '''
    logger.info("Rendering the customer-experience metrics table.")
    table_rows = []
    for metric in summary:
        if metric["numerator"] is not None and metric["denominator"] is not None:
            records_used = f'{metric["numerator"]:,} / {metric["denominator"]:,}'
        else:
            records_used = f'{metric["sample_size"]:,} records'
        table_rows.append(
            "<tr>"
            f"<td>{html.escape(metric['metric'])}</td>"
            f"<td>{html.escape(_format_metric_value(metric))}</td>"
            f"<td>{html.escape(records_used)}</td>"
            f"<td>{html.escape(metric['definition'])}</td>"
            "</tr>"
        )
    return (
        '<div class="table-scroll"><table><thead><tr>'
        "<th>Metric</th><th>Result</th><th>Numerator / denominator or records used</th>"
        f"<th>Definition</th></tr></thead><tbody>{''.join(table_rows)}</tbody></table></div>"
    )


def build_customer_metrics_report(summary, metrics_dataset_link):
    '''Renders the customer-experience metrics tab for the project HTML report.

    Args:
        summary: Summary metric records produced by build_customer_experience_metrics.
        metrics_dataset_link: Relative path to the metrics CSV, if available.

    Returns:
        HTML markup for the customer-experience metrics tab.
    '''
    logger.info("Rendering the customer-experience metrics tab.")
    summary_by_name = {metric["metric"]: metric for metric in summary}
    distributions = _render_distribution_visualizations(summary_by_name)
    additional_visualizations = _render_additional_metric_visualizations(
        summary_by_name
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
    if distributions:
        sections.extend(
            [
                "<h3>Delivery and review distributions</h3>",
                '<div class="metric-visualizations">',
                distributions,
                "</div>",
            ]
        )
    if additional_visualizations:
        sections.extend(
            [
                "<h3>Additional customer-experience metrics</h3>",
                '<p class="muted">Each bar uses a scale appropriate to its unit. '
                "The two delivery-time averages share a days scale, while percentage "
                "metrics and review scores use separate scales.</p>",
                '<div class="metric-bar-grid">',
                additional_visualizations,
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
            _render_metrics_table(summary),
            '<p class="muted">The downloadable order-level metrics table supports analysis; '
            "it is not a prediction-ready dataset.</p>",
        ]
    )
    return "".join(sections)


def build_customer_experience_analysis_report(analysis, analysis_dataset_link):
    '''Renders an interactive grouped comparison chart in the customer-experience area.

    Args:
        analysis: Group summary rows, overall metrics, and dimension definitions.
        analysis_dataset_link: Relative link to the downloadable analysis CSV.

    Returns:
        HTML markup with metric and dimension selectors, chart, and hover details.
    '''
    logger.info("Rendering the interactive customer-experience comparison chart.")
    metrics = [
        {
            "key": "low_review_rate_percent",
            "label": "Low-review rate (scores 1-2)",
            "unit": "percent",
            "bounded": True,
            "numerator_key": "low_review_count",
            "denominator_key": "reviewed_delivered_orders",
            "population_label": "eligible delivered orders",
        },
        {
            "key": "average_review_score",
            "label": "Average review score",
            "unit": "score",
            "numerator_key": None,
            "denominator_key": "reviewed_delivered_orders",
            "population_label": "reviewed delivered orders",
        },
        {
            "key": "on_time_rate_percent",
            "label": "On-time delivery rate",
            "unit": "percent",
            "bounded": True,
            "numerator_key": "on_time_orders",
            "denominator_key": "delivery_comparison_orders",
            "population_label": "delivered orders with both timestamps",
        },
        {
            "key": "late_delivery_rate_percent",
            "label": "Late-delivery rate",
            "unit": "percent",
            "bounded": True,
            "numerator_key": "late_orders",
            "denominator_key": "delivery_comparison_orders",
            "population_label": "delivered orders with both timestamps",
        },
        {
            "key": "cancellation_rate_percent",
            "label": "Cancellation rate",
            "unit": "percent",
            "bounded": True,
            "numerator_key": "cancelled_orders",
            "denominator_key": "known_status_orders",
            "population_label": "orders with known status",
        },
        {
            "key": "average_delay_days",
            "label": "Average delivery delay",
            "unit": "days",
            "numerator_key": None,
            "denominator_key": "late_orders_with_valid_delay",
            "population_label": "late delivered orders",
        },
        {
            "key": "average_delivery_time_days",
            "label": "Delivery time from purchase to arrival",
            "unit": "days",
            "numerator_key": None,
            "denominator_key": "delivered_orders_with_timestamps",
            "population_label": "delivered orders with both timestamps",
        },
        {
            "key": "average_freight_share_percent",
            "label": "Freight value share of order value",
            "unit": "percent",
            "bounded": False,
            "numerator_key": None,
            "denominator_key": "orders_with_valid_freight_values",
            "population_label": "orders with valid item and freight values",
        },
        {
            "key": "repeat_customer_rate_percent",
            "label": "Repeat-customer rate",
            "unit": "percent",
            "numerator_key": "repeat_customers",
            "denominator_key": "customers",
            "population_label": "eligible customers",
        },
    ]
    chart_data = {
        "summary_rows": analysis["summary_rows"],
        "overall_summary": analysis["overall_summary"],
        "dimension_definitions": analysis["dimension_definitions"],
        "metrics": metrics,
    }
    chart_data_json = json.dumps(
        chart_data,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    # Keep data-derived labels inside the JSON script element, not executable JavaScript.
    chart_data_json = (
        chart_data_json.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    dimension_options = "".join(
        f'<option value="{html.escape(item["dimension"], quote=True)}">'
        f'{html.escape(item["dimension"])}</option>'
        for item in analysis["dimension_definitions"]
    )
    metric_options = "".join(
        f'<option value="{html.escape(metric["key"], quote=True)}">'
        f'{html.escape(metric["label"])}</option>'
        for metric in metrics
    )
    sections = [
        "<h2>Descriptive Comparisons</h2>",
        '<p class="muted">Select a grouping and metric to compare the five highest and '
        "five lowest groups. Hover over or focus a bar to see its eligible population "
        "and the overall benchmark. Results are descriptive associations, not evidence of causes.</p>",
        '<div class="analysis-controls">',
        '<label class="analysis-control" for="analysis-dimension-select">Group by',
        '<select id="analysis-dimension-select" aria-label="Group by">',
        dimension_options,
        "</select></label>",
        '<label class="analysis-control" for="analysis-metric-select">Metric',
        '<select id="analysis-metric-select" aria-label="Metric">',
        metric_options,
        "</select></label>",
        '<label class="analysis-control" for="analysis-minimum-select">Minimum eligible sample',
        '<select id="analysis-minimum-select" aria-label="Minimum eligible sample">',
        '<option value="0">No minimum</option>',
        '<option value="30" selected>30 eligible</option>',
        '<option value="50">50 eligible</option>',
        '<option value="100">100 eligible</option>',
        "</select></label>",
    ]
    if analysis_dataset_link:
        sections.append(
            f'<a class="analysis-download" href="{html.escape(analysis_dataset_link, quote=True)}" download>'
            "Download full CSV</a>"
        )
    return _append_interactive_analysis_chart(sections, chart_data_json)


def _render_customer_experience_association_visualization(associations):
    '''Renders selector-driven low-review rates and plain-language model findings.'''
    logger.info("Rendering interactive association visualization.")
    comparison_rows_by_factor = {}
    for row in associations["comparison_rows"]:
        comparison_rows_by_factor.setdefault(row["factor"], []).append(row)
    model_rows_by_factor = {}
    for row in associations["model_rows"]:
        model_rows_by_factor.setdefault(row["factor"], []).append(row)

    factors = []
    for factor in associations["factor_summaries"]:
        chart_groups = [
            {
                "group": str(row["group"]),
                "low_reviews": int(row["low_review_orders"]),
                "orders": int(row["eligible_orders"]),
                "rate": float(row["low_review_rate_percent"]),
                "ci_lower": float(row["rate_ci_lower_percent"]),
                "ci_upper": float(row["rate_ci_upper_percent"]),
            }
            for row in comparison_rows_by_factor.get(factor["factor"], [])
            if row["eligible_orders"] >= 30
        ]
        adjusted_estimates = [
            {
                "group": str(row["group"]),
                "reference": str(row["reference_group"]),
                "odds_ratio": float(row["adjusted_odds_ratio"]),
                "ci_lower": float(row["odds_ratio_ci_lower"]),
                "ci_upper": float(row["odds_ratio_ci_upper"]),
                "q_value": float(row["q_value"]),
            }
            for row in model_rows_by_factor.get(factor["factor"], [])
        ]
        factors.append(
            {
                "key": factor["key"],
                "name": factor["factor"],
                "definition": factor["definition"],
                "groups": chart_groups,
                "adjusted": adjusted_estimates,
            }
        )

    chart_data = {
        "overall_rate": float(
            associations["overall_low_review_rate_percent"]
        ),
        "factors": factors,
    }
    chart_data_json = json.dumps(
        chart_data,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    chart_data_json = (
        chart_data_json.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    factor_options = "".join(
        f'<option value="{html.escape(factor["key"], quote=True)}">'
        f'{html.escape(factor["name"])}</option>'
        for factor in factors
    )
    sections = [
        '<div class="association-visualization">',
        "<h4>Visual overview: low-review rates by group</h4>",
        '<p class="muted">Each bar shows the share of eligible delivered orders '
        "with a low review (score 1–2). The dashed line marks the overall rate; "
        "whiskers show a 95% confidence interval. These observed rates are not "
        "adjusted for other factors.</p>",
        '<label class="association-visual-control" for="association-factor-select">',
        "Choose a factor",
        '<select id="association-factor-select" aria-label="Choose a factor">',
        factor_options,
        "</select></label>",
        '<p id="association-factor-definition" class="muted" aria-live="polite"></p>',
        '<div class="association-chart-legend" aria-label="Chart legend">',
        '<span><i class="association-legend-bar"></i>Low-review rate</span>',
        '<span><i class="association-legend-ci"></i>95% confidence interval</span>',
        '<span><i class="association-legend-benchmark"></i>Overall rate</span>',
        "</div>",
        '<div id="association-rate-chart" class="association-rate-chart" '
        'role="list" aria-live="polite"></div>',
        '<div id="association-rate-axis" class="association-rate-axis" '
        'aria-hidden="true"></div>',
        '<p id="association-overall-rate" class="association-adjusted-detail"></p>',
        '<p id="association-chart-empty" class="association-chart-empty" hidden></p>',
        '<div id="association-adjusted-summary" class="association-adjusted-summary" '
        'aria-live="polite"></div>',
        '<p class="muted">To keep the chart readable, factors with more than ten '
        "groups show the five highest and five lowest observed rates (at least "
        "30 eligible orders per group). The full results remain in the CSV.</p>",
        '<script type="application/json" id="association-chart-data">'
        f"{chart_data_json}</script>",
        """<script>
(() => {
    const data = JSON.parse(document.getElementById("association-chart-data").textContent);
    const factorSelect = document.getElementById("association-factor-select");
    const definition = document.getElementById("association-factor-definition");
    const chart = document.getElementById("association-rate-chart");
    const axis = document.getElementById("association-rate-axis");
    const overallRate = document.getElementById("association-overall-rate");
    const emptyMessage = document.getElementById("association-chart-empty");
    const adjustedSummary = document.getElementById("association-adjusted-summary");

    function clamp(value, minimum, maximum) {
        return Math.max(minimum, Math.min(maximum, value));
    }

    function formatQValue(value) {
        return value < 0.001 ? "<0.001" : value.toFixed(3);
    }

    function describeOddsRatio(value) {
        if (value >= 1.5) {
            return `${value.toFixed(1)} times the odds`;
        }
        if (value >= 1) {
            return `${Math.round((value - 1) * 100)}% higher odds`;
        }
        return `${Math.round((1 - value) * 100)}% lower odds`;
    }

    function renderAdjustedSummary(factor) {
        adjustedSummary.textContent = "";
        const heading = document.createElement("strong");
        heading.textContent = "Adjusted comparison";
        adjustedSummary.appendChild(heading);

        if (!factor.adjusted.length) {
            const message = document.createElement("p");
            message.textContent = "No adjusted estimate is available for this factor.";
            adjustedSummary.appendChild(message);
            return;
        }

        const significant = factor.adjusted.filter((estimate) =>
            estimate.q_value < 0.05
        );
        if (!significant.length) {
            const message = document.createElement("p");
            message.textContent = (
                "No group comparison for this factor showed clear evidence after "
                + "accounting for the other factors and adjusting for multiple comparisons."
            );
            adjustedSummary.appendChild(message);
            const closest = factor.adjusted.slice().sort(
                (left, right) => left.q_value - right.q_value
            )[0];
            const detail = document.createElement("p");
            detail.className = "association-adjusted-detail";
            detail.textContent = (
                `Closest estimate: ${closest.group} vs ${closest.reference}; `
                + `adjusted odds ratio ${closest.odds_ratio.toFixed(2)}, `
                + `FDR q ${formatQValue(closest.q_value)}.`
            );
            adjustedSummary.appendChild(detail);
            return;
        }

        const higher = significant
            .filter((estimate) => estimate.odds_ratio > 1)
            .sort((left, right) => right.odds_ratio - left.odds_ratio)[0];
        const lower = significant
            .filter((estimate) => estimate.odds_ratio < 1)
            .sort((left, right) => left.odds_ratio - right.odds_ratio)[0];
        const highlights = [];
        if (higher) {
            highlights.push(higher);
        }
        if (lower && (!higher || lower.group !== higher.group)) {
            highlights.push(lower);
        }
        if (!highlights.length) {
            highlights.push(significant[0]);
        }

        highlights.forEach((estimate) => {
            const statement = document.createElement("p");
            statement.textContent = (
                `After adjustment, ${estimate.group} had `
                + `${describeOddsRatio(estimate.odds_ratio)} of a low review `
                + `compared with ${estimate.reference}.`
            );
            adjustedSummary.appendChild(statement);
            const detail = document.createElement("p");
            detail.className = "association-adjusted-detail";
            detail.textContent = (
                `Adjusted odds ratio ${estimate.odds_ratio.toFixed(2)} `
                + `(95% CI ${estimate.ci_lower.toFixed(2)}–`
                + `${estimate.ci_upper.toFixed(2)}); `
                + `FDR q ${formatQValue(estimate.q_value)}.`
            );
            adjustedSummary.appendChild(detail);
        });
    }

    function renderChart() {
        const factor = data.factors.find(
            (item) => item.key === factorSelect.value
        );
        chart.textContent = "";
        axis.textContent = "";
        emptyMessage.hidden = true;
        adjustedSummary.textContent = "";
        if (!factor) {
            return;
        }
        definition.textContent = factor.definition;

        const orderedGroups = factor.groups.slice().sort(
            (left, right) =>
                left.rate - right.rate || left.group.localeCompare(right.group)
        );
        let visibleGroups = orderedGroups;
        if (orderedGroups.length > 10) {
            const selectedGroups = new Set([
                ...orderedGroups.slice(0, 5),
                ...orderedGroups.slice(-5),
            ]);
            visibleGroups = orderedGroups.filter((group) =>
                selectedGroups.has(group)
            );
        }
        if (!visibleGroups.length) {
            emptyMessage.textContent = (
                "No groups meet the minimum sample-size requirement for this chart."
            );
            emptyMessage.hidden = false;
        }

        visibleGroups.forEach((group) => {
            const row = document.createElement("div");
            row.className = "association-rate-row";
            row.setAttribute("role", "listitem");
            row.setAttribute(
                "aria-label",
                `${group.group}: ${group.rate.toFixed(1)}% low reviews, `
                + `${group.low_reviews} of ${group.orders} eligible orders; `
                + `95% confidence interval ${group.ci_lower.toFixed(1)}% to `
                + `${group.ci_upper.toFixed(1)}%.`
            );

            const label = document.createElement("div");
            const groupName = document.createElement("span");
            groupName.className = "association-rate-label";
            groupName.textContent = group.group;
            const count = document.createElement("span");
            count.className = "association-rate-count";
            count.textContent = (
                `${group.low_reviews.toLocaleString()} low reviews of `
                + `${group.orders.toLocaleString()} eligible orders`
            );
            label.append(groupName, count);

            const track = document.createElement("div");
            track.className = "association-rate-track";
            track.setAttribute("aria-hidden", "true");
            const bar = document.createElement("span");
            bar.className = "association-rate-bar";
            bar.style.width = `${clamp(group.rate, 0, 100)}%`;
            const confidenceInterval = document.createElement("span");
            confidenceInterval.className = "association-rate-ci";
            confidenceInterval.style.left = `${clamp(group.ci_lower, 0, 100)}%`;
            confidenceInterval.style.width = (
                `${clamp(group.ci_upper, 0, 100) - clamp(group.ci_lower, 0, 100)}%`
            );
            const benchmark = document.createElement("span");
            benchmark.className = "association-rate-benchmark";
            benchmark.style.left = `${clamp(data.overall_rate, 0, 100)}%`;
            track.append(bar, confidenceInterval, benchmark);

            const value = document.createElement("span");
            value.className = "association-rate-value";
            value.textContent = `${group.rate.toFixed(1)}%`;
            row.append(label, track, value);
            chart.appendChild(row);
        });

        const blankStart = document.createElement("span");
        const values = document.createElement("div");
        values.className = "association-rate-axis-values";
        [0, 25, 50, 75, 100].forEach((tick) => {
            const label = document.createElement("span");
            label.textContent = `${tick}%`;
            values.appendChild(label);
        });
        const blankEnd = document.createElement("span");
        axis.append(blankStart, values, blankEnd);

        overallRate.textContent = (
            `Overall low-review rate: ${data.overall_rate.toFixed(1)}%.`
        );
        renderAdjustedSummary(factor);
    }

    factorSelect.addEventListener("change", renderChart);
    renderChart();
})();
</script>""",
        "</div>",
    ]
    return "".join(sections)


def build_customer_experience_association_report(
    associations,
    associations_dataset_link,
):
    '''Renders exploratory low-review comparisons and adjusted model estimates.'''
    logger.info("Rendering potential low-review root-cause analysis.")
    model_summary = associations["model_summary"]
    overall_ci_lower, overall_ci_upper = associations[
        "overall_low_review_ci_percent"
    ]
    sections = [
        '<div id="customer-experience-associations">',
        "<h2>Investigating Potential Root Causes</h2>",
        '<p class="muted">This section tests whether low reviews (scores 1-2) are '
        "associated with order and delivery factors. These are observational results, "
        "not proof of causes; other factors may explain the patterns. Review response "
        "delay occurs after a review is created and cannot explain its original score.</p>",
        '<div class="analysis-overall">Overall low-review rate: '
        f'{associations["overall_low_review_rate_percent"]:.2f}% '
        f'(95% Wilson CI {overall_ci_lower:.2f}%–{overall_ci_upper:.2f}%). '
        f'{model_summary["target_low_review_orders"]:,} low reviews among '
        f'{model_summary["target_orders"]:,} eligible delivered orders.</div>',
        "<h3>Analysis methods and coverage</h3>",
        '<p class="muted">Rates include orders with the needed factor data and show '
        "95% Wilson confidence intervals. The report displays groups with at least "
        "30 eligible orders; the CSV includes all groups. The adjusted logistic "
        "regression compares each group with its reference while accounting for the "
        "other listed factors and uses customer-clustered standard errors based on "
        "customer_unique_id. Odds ratios above 1 indicate higher odds of a low "
        "review; q-values are adjusted for multiple comparisons.</p>",
        '<p class="muted">The complete-case model uses '
        f'{model_summary["model_orders"]:,} of '
        f'{model_summary["target_orders"]:,} eligible orders across '
        f'{model_summary["customer_clusters"]:,} customers; '
        f'{model_summary["excluded_orders"]:,} were excluded because one or more '
        "factor values or stable customer identities were unavailable or invalid. "
        "Product categories (including sparse missing-category rows) with fewer "
        f"than {model_summary['category_minimum_orders']} eligible orders are "
        "combined as “Other” in the adjusted model only.</p>",
        _render_customer_experience_association_visualization(associations),
        "<h3>Factor comparisons and adjusted estimates</h3>",
    ]

    comparison_rows_by_factor = {}
    for row in associations["comparison_rows"]:
        comparison_rows_by_factor.setdefault(row["factor"], []).append(row)
    model_rows_by_factor = {}
    for row in associations["model_rows"]:
        model_rows_by_factor.setdefault(row["factor"], []).append(row)

    def format_p_value(value):
        return "<0.001" if value < 0.001 else f"{value:.3f}"

    for factor in associations["factor_summaries"]:
        factor_name = factor["factor"]
        factor_comparisons = comparison_rows_by_factor.get(factor_name, [])
        eligible_groups = [
            row for row in factor_comparisons if row["eligible_orders"] >= 30
        ]
        ordered_high = sorted(
            eligible_groups,
            key=lambda row: (
                -row["low_review_rate_percent"],
                row["group"],
            ),
        )
        ordered_low = sorted(
            eligible_groups,
            key=lambda row: (
                row["low_review_rate_percent"],
                row["group"],
            ),
        )
        if len(eligible_groups) <= 10:
            highest_count = (len(eligible_groups) + 1) // 2
            highest_rows = ordered_high[:highest_count]
            lowest_rows = sorted(
                ordered_high[highest_count:],
                key=lambda row: (
                    row["low_review_rate_percent"],
                    row["group"],
                ),
            )
        else:
            highest_rows = ordered_high[:5]
            lowest_rows = ordered_low[:5]

        selected_groups = []
        seen_groups = set()
        for label, rows in (
            ("Highest", highest_rows),
            ("Lowest", lowest_rows),
        ):
            for row in rows:
                if row["group"] not in seen_groups:
                    selected_groups.append((label, row))
                    seen_groups.add(row["group"])

        sections.extend(
            [
                '<details class="sample-block">',
                f'<summary><strong>{html.escape(factor_name)}</strong> — '
                f'{factor["eligible_orders"]:,} eligible orders</summary>',
                f'<p class="muted">{html.escape(factor["definition"])}</p>',
            ]
        )
        if selected_groups:
            raw_table = [
                [
                    label,
                    row["group"],
                    f'{row["low_review_orders"]:,} / {row["eligible_orders"]:,}',
                    (
                        f'{row["low_review_rate_percent"]:.2f}% '
                        f'(95% CI {row["rate_ci_lower_percent"]:.2f}%–'
                        f'{row["rate_ci_upper_percent"]:.2f}%)'
                    ),
                ]
                for label, row in selected_groups
            ]
            sections.extend(
                [
                    "<h4>Unadjusted low-review rates</h4>",
                    _html_table(
                        [
                            "Relative low-review rate",
                            "Group",
                            "Low reviews / eligible orders",
                            "Low-review rate (95% CI)",
                        ],
                        raw_table,
                    ),
                ]
            )
        else:
            sections.append(
                '<p class="muted">No groups meet the 30-order display threshold.</p>'
            )

        model_rows = model_rows_by_factor.get(factor_name, [])
        if model_rows:
            model_table = [
                [
                    f'{row["group"]} vs {row["reference_group"]}',
                    f'{row["adjusted_odds_ratio"]:.2f} '
                    f'(95% CI {row["odds_ratio_ci_lower"]:.2f}–'
                    f'{row["odds_ratio_ci_upper"]:.2f})',
                    (
                        f'{row["low_review_orders"]:,} / '
                        f'{row["eligible_orders"]:,}'
                    ),
                    format_p_value(row["q_value"]),
                ]
                for row in sorted(
                    model_rows,
                    key=lambda row: row["q_value"],
                )
            ]
            sections.extend(
                [
                    "<h4>Adjusted odds ratios</h4>",
                    '<p class="muted">Compared with the reference group while '
                    "adjusting for the other listed factors. Odds ratios above 1 "
                    "indicate higher odds of a low review; q-values are adjusted "
                    "for multiple comparisons.</p>",
                    _html_table(
                        [
                            "Contrast",
                            "Adjusted odds ratio (95% CI)",
                            "Low reviews / eligible orders",
                            "FDR q-value",
                        ],
                        model_table,
                    ),
                ]
            )
        elif factor_name in model_summary["non_estimable_factors"]:
            sections.append(
                '<p class="muted">This factor had only one eligible level in the '
                "adjusted-model sample and could not be estimated.</p>"
            )
        else:
            sections.append(
                '<p class="muted">No adjusted estimate is available for this factor.</p>'
            )
        sections.append("</details>")

    if associations_dataset_link:
        sections.append(
            f'<p><a href="{html.escape(associations_dataset_link, quote=True)}" download>'
            "Download full association analysis CSV</a></p>"
        )
    sections.append("</div>")
    return "".join(sections)


def _append_interactive_analysis_chart(sections, chart_data_json):
    '''Adds the selector-driven chart and its standalone JavaScript renderer.'''
    sections.extend(
        [
            "</div>",
            '<p id="analysis-dimension-definition" class="muted"></p>',
            '<p id="analysis-overall-benchmark" class="analysis-overall" aria-live="polite"></p>',
            '<div class="analysis-chart-legend"><span><i class="analysis-legend-line"></i>Overall benchmark</span>'
            "<span>Counts and denominators are metric-specific.</span></div>",
            '<div class="analysis-chart-grid" id="customer-experience-analysis-chart">',
            '<section class="analysis-chart-panel" aria-live="polite">',
            '<h3 id="analysis-high-heading">Highest values</h3>',
            '<div id="analysis-high-groups"></div>',
            '<div id="analysis-high-axis" class="analysis-chart-axis"></div>',
            "</section>",
            '<section class="analysis-chart-panel" aria-live="polite">',
            '<h3 id="analysis-low-heading">Lowest values</h3>',
            '<div id="analysis-low-groups"></div>',
            '<div id="analysis-low-axis" class="analysis-chart-axis"></div>',
            "</section>",
            "</div>",
            '<div id="analysis-chart-tooltip" class="analysis-chart-tooltip" role="tooltip" hidden></div>',
            f'<script type="application/json" id="customer-experience-analysis-data">{chart_data_json}</script>',
            """<script>
(function() {
    const dataElement = document.getElementById("customer-experience-analysis-data");
    const data = JSON.parse(dataElement.textContent);
    const dimensionSelect = document.getElementById("analysis-dimension-select");
    const metricSelect = document.getElementById("analysis-metric-select");
    const minimumSelect = document.getElementById("analysis-minimum-select");
    const dimensionDescription = document.getElementById("analysis-dimension-definition");
    const overallElement = document.getElementById("analysis-overall-benchmark");
    const tooltip = document.getElementById("analysis-chart-tooltip");
    const highHeading = document.getElementById("analysis-high-heading");
    const lowHeading = document.getElementById("analysis-low-heading");
    const highGroups = document.getElementById("analysis-high-groups");
    const lowGroups = document.getElementById("analysis-low-groups");
    const highAxis = document.getElementById("analysis-high-axis");
    const lowAxis = document.getElementById("analysis-low-axis");

    function formatValue(value, metric) {
        if (value === null || !Number.isFinite(Number(value))) {
            return "N/A";
        }
        const number = Number(value);
        if (metric.unit === "percent") {
            return number.toFixed(2) + "%";
        }
        if (metric.unit === "score") {
            return number.toFixed(2) + " / 5";
        }
        return number.toFixed(2) + " days";
    }

    function sampleCount(row, metric) {
        return Number(row[metric.denominator_key]) || 0;
    }

    function populationText(row, metric) {
        const denominator = sampleCount(row, metric).toLocaleString();
        if (metric.numerator_key) {
            const numerator = Number(row[metric.numerator_key] || 0).toLocaleString();
            return numerator + " / " + denominator + " " + metric.population_label;
        }
        return "n = " + denominator + " " + metric.population_label;
    }

    function chartScale(values, metric) {
        if (metric.unit === "score") {
            return { minimum: 0, maximum: 5 };
        }
        if (metric.unit === "percent" && metric.bounded) {
            const maximumValue = Math.max(0, ...values);
            return {
                minimum: 0,
                maximum: Math.min(100, Math.max(10, Math.ceil(maximumValue / 10) * 10))
            };
        }
        if (metric.unit === "percent") {
            const minimumValue = Math.min(0, ...values);
            const maximumValue = Math.max(0, ...values);
            let minimum = minimumValue < 0 ? Math.floor(minimumValue / 10) * 10 : 0;
            let maximum = maximumValue > 0 ? Math.ceil(maximumValue / 10) * 10 : 10;
            if (minimum === maximum) {
                maximum = minimum + 10;
            }
            return { minimum: minimum, maximum: maximum };
        }
        const minimumValue = Math.min(0, ...values);
        const maximumValue = Math.max(0, ...values);
        let minimum = minimumValue < 0 ? Math.floor(minimumValue) : 0;
        let maximum = maximumValue > 0 ? Math.ceil(maximumValue) : 1;
        if (minimum === maximum) {
            maximum = minimum + 1;
        }
        return { minimum: minimum, maximum: maximum };
    }

    function formatAxis(value, metric) {
        if (metric.unit === "percent") {
            return (Math.abs(value) < 10 ? value.toFixed(1) : Math.round(value)) + "%";
        }
        if (metric.unit === "score") {
            return value.toFixed(1);
        }
        return value.toFixed(1) + "d";
    }

    function showTooltip(event, row, dimension, metric, overallValue) {
        const details = [
            dimension + ": " + row.group,
            metric.label + ": " + formatValue(row[metric.key], metric),
            populationText(row, metric),
            "Overall: " + formatValue(overallValue, metric)
        ];
        tooltip.textContent = details.join("\\n");
        tooltip.hidden = false;
        const position = event.type === "focus" || event.type === "blur"
            ? event.currentTarget.getBoundingClientRect()
            : { right: event.clientX, bottom: event.clientY };
        const left = Math.min(position.right + 12, window.innerWidth - 340);
        const top = Math.min(position.bottom + 12, window.innerHeight - 110);
        tooltip.style.left = Math.max(8, left) + "px";
        tooltip.style.top = Math.max(8, top) + "px";
    }

    function appendAxis(axis, scale) {
        while (axis.firstChild) {
            axis.removeChild(axis.firstChild);
        }
        for (let index = 0; index <= 4; index += 1) {
            const tick = document.createElement("span");
            const value = scale.minimum
                + (scale.maximum - scale.minimum) * index / 4;
            tick.textContent = formatAxis(value, scale.metric);
            axis.appendChild(tick);
        }
    }

    function appendGroups(container, axis, rows, color, dimension, metric, scale, overallValue) {
        while (container.firstChild) {
            container.removeChild(container.firstChild);
        }
        if (!rows.length) {
            const empty = document.createElement("p");
            empty.className = "analysis-chart-empty";
            empty.textContent = "No groups meet this metric's eligible-sample filter.";
            container.appendChild(empty);
            axis.textContent = "";
            return;
        }

        const range = scale.maximum - scale.minimum;
        const zeroPosition = (0 - scale.minimum) / range * 100;
        rows.forEach(function(row) {
            const rowElement = document.createElement("div");
            rowElement.className = "analysis-chart-row";
            rowElement.tabIndex = 0;
            const label = document.createElement("span");
            const groupName = document.createElement("span");
            groupName.className = "analysis-group-name";
            groupName.textContent = row.group;
            const groupCount = document.createElement("span");
            groupCount.className = "analysis-group-count";
            groupCount.textContent = populationText(row, metric);
            label.appendChild(groupName);
            label.appendChild(groupCount);

            const track = document.createElement("span");
            track.className = "analysis-chart-track";
            const zeroLine = document.createElement("span");
            zeroLine.className = "analysis-zero-line";
            zeroLine.style.left = zeroPosition + "%";
            track.appendChild(zeroLine);
            if (overallValue !== null && Number.isFinite(Number(overallValue))) {
                const benchmark = document.createElement("span");
                benchmark.className = "analysis-benchmark-line";
                benchmark.style.left = (
                    (Number(overallValue) - scale.minimum) / range * 100
                ) + "%";
                track.appendChild(benchmark);
            }

            const value = Number(row[metric.key]);
            const valuePosition = (value - scale.minimum) / range * 100;
            const bar = document.createElement("span");
            bar.className = "analysis-chart-bar " + color;
            bar.style.left = Math.min(zeroPosition, valuePosition) + "%";
            bar.style.width = Math.abs(valuePosition - zeroPosition) + "%";
            track.appendChild(bar);

            const valueLabel = document.createElement("span");
            valueLabel.className = "analysis-chart-value";
            valueLabel.textContent = formatValue(value, metric);
            rowElement.appendChild(label);
            rowElement.appendChild(track);
            rowElement.appendChild(valueLabel);

            const tooltipLabel = [
                dimension + ": " + row.group,
                metric.label + ": " + formatValue(value, metric),
                populationText(row, metric),
                "Overall: " + formatValue(overallValue, metric)
            ].join("\\n");
            rowElement.setAttribute("aria-label", tooltipLabel);
            rowElement.title = tooltipLabel;
            rowElement.addEventListener("mouseenter", function(event) {
                showTooltip(event, row, dimension, metric, overallValue);
            });
            rowElement.addEventListener("mousemove", function(event) {
                showTooltip(event, row, dimension, metric, overallValue);
            });
            rowElement.addEventListener("mouseleave", function() {
                tooltip.hidden = true;
            });
            rowElement.addEventListener("focus", function(event) {
                showTooltip(event, row, dimension, metric, overallValue);
            });
            rowElement.addEventListener("blur", function() {
                tooltip.hidden = true;
            });
            container.appendChild(rowElement);
        });
        appendAxis(axis, { minimum: scale.minimum, maximum: scale.maximum, metric: metric });
    }

    function renderChart() {
        const dimension = data.dimension_definitions.find(function(item) {
            return item.dimension === dimensionSelect.value;
        });
        const metric = data.metrics.find(function(item) {
            return item.key === metricSelect.value;
        });
        if (!dimension || !metric) {
            return;
        }

        const minimum = Number(minimumSelect.value);
        const candidates = data.summary_rows.filter(function(row) {
            return row.dimension === dimension.dimension
                && row[metric.key] !== null
                && Number(row[metric.denominator_key]) >= minimum;
        });
        const allSorted = candidates.slice().sort(function(left, right) {
            return Number(right[metric.key]) - Number(left[metric.key])
                || left.group.localeCompare(right.group);
        });
        let highest;
        let lowest;
        if (allSorted.length <= 10) {
            const highestCount = Math.ceil(allSorted.length / 2);
            highest = allSorted.slice(0, highestCount);
            lowest = allSorted.slice(highestCount).reverse();
        } else {
            highest = allSorted.slice(0, 5);
            lowest = allSorted.slice(-5).reverse();
        }

        const overallValue = data.overall_summary[metric.key];
        const scaleValues = candidates.map(function(row) {
            return Number(row[metric.key]);
        });
        if (overallValue !== null && Number.isFinite(Number(overallValue))) {
            scaleValues.push(Number(overallValue));
        }
        const scale = chartScale(scaleValues, metric);
        const metricKind = metric.unit === "percent" ? "rate" : "value";
        highHeading.textContent = "Highest " + metricKind + "s (" + highest.length + ")";
        lowHeading.textContent = "Lowest " + metricKind + "s (" + lowest.length + ")";
        dimensionDescription.textContent = dimension.definition;
        overallElement.textContent = "Overall " + metric.label + ": "
            + formatValue(overallValue, metric) + " ("
            + populationText(data.overall_summary, metric) + ")";
        appendGroups(highGroups, highAxis, highest, "high", dimension.dimension, metric, scale, overallValue);
        appendGroups(lowGroups, lowAxis, lowest, "low", dimension.dimension, metric, scale, overallValue);
    }

    dimensionSelect.addEventListener("change", renderChart);
    metricSelect.addEventListener("change", renderChart);
    minimumSelect.addEventListener("change", renderChart);
    renderChart();
})();
</script>""",
        ]
    )
    return "".join(sections)
