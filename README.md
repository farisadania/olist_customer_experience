# Olist Customer Experience

This project downloads the Olist Brazilian E-Commerce dataset with KaggleHub, profiles its tables, checks data quality, and writes reports to help investigate the affected records.

## Data source

The pipeline downloads the dataset `olistbr/brazilian-ecommerce` through KaggleHub. It loads these eight CSV files:

| Report table | Source file |
| --- | --- |
| `orders` | `olist_orders_dataset.csv` |
| `items` | `olist_order_items_dataset.csv` |
| `payments` | `olist_order_payments_dataset.csv` |
| `reviews` | `olist_order_reviews_dataset.csv` |
| `customers` | `olist_customers_dataset.csv` |
| `products` | `olist_products_dataset.csv` |
| `sellers` | `olist_sellers_dataset.csv` |
| `category_translation` | `product_category_name_translation.csv` |

## Run the pipeline

From the repository root, create and activate a virtual environment, install the listed dependencies, and run the processing script:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python src\run_data_processing.py
```

The script downloads the dataset if it is not already available in the KaggleHub cache. It builds the quality report before parsing configured date columns and registering the DataFrames with DuckDB.

## Reports and investigation files

Generated files are written to `reports\`:

| File | Contents |
| --- | --- |
| `data_cleaning_report.html` | Browser-viewable summary, findings, and expandable example rows |
| `data_cleaning_report.txt` | Readable text report |
| `data_cleaning_report.json` | Structured report data |
| `data_quality_findings.csv` | Combined findings export with finding details and affected-record fields |
| `duplicate_primary_key.csv` | Original affected rows from the table with duplicate primary keys |
| `unmatched_foreign_key.csv` | Original affected rows with unmatched foreign-key values |
| `timestamp_order_violation.csv` | Original affected order rows with timestamp-order violations |

The three finding-specific CSVs contain only the original source-table columns. They are sorted by the table's primary key: `review_id`, `product_id`, or `order_id`, respectively. The timestamp file combines the affected rows from both timestamp checks without duplicating an order that violates both.

## Current findings

The latest generated report covers 550,759 rows across eight tables and contains four finding instances: one error and three warnings.

| Severity | Table | Finding | Affected rows | Description |
| --- | --- | --- | ---: | --- |
| Error | `reviews` | Duplicate primary key (`review_id`) | 1,603 | A `review_id` expected to identify one row appears in multiple review records. |
| Warning | `products` | Unmatched foreign key (`product_category_name`) | 13 | Product category values have no match in the category translation table. |
| Warning | `orders` | Timestamp order violation | 1,359 | `order_approved_at` is later than `order_delivered_carrier_date`. |
| Warning | `orders` | Timestamp order violation | 23 | `order_delivered_carrier_date` is later than `order_delivered_customer_date`. |

### What the duplicate review IDs show

The 1,603 affected review rows contain 789 repeated `review_id` values. In the loaded dataset, each repeated ID is associated with different orders and customers. There are no exact duplicate review rows, and no repeated `(review_id, order_id)` pairs. This shows that the repeated IDs identify distinct review records in this dataset, rather than duplicate copies of the same rows.

This finding is useful for distinguishing repeated identifiers from redundant records and for tracing each review to its associated order. The `(review_id, order_id)` pair is unique in the loaded dataset. Reviews are associated with orders, and an order can contain multiple `order_item_id` rows; consequently, joining reviews to order items can repeat review details once per item. That join behavior is separate from the repeated IDs already present in the reviews table. Product IDs and categories from the associated orders provide additional context for investigating the repeated IDs, but do not by themselves establish why the IDs were reused.

The findings are diagnostic: the pipeline reports and exports affected rows but does not remove them. Review the records and choose documented cleaning rules before creating a cleaned dataset.

## Project status and next steps

- The quality checks and investigation exports are implemented in [`src/data_quality_report.py`](src/data_quality_report.py).
- Dataset loading, report generation, date parsing, and DuckDB registration are implemented in [`src/run_data_processing.py`](src/run_data_processing.py).
- No cleaned dataset is created yet; the current findings do not trigger automatic deletion.
- The script registers DataFrames with DuckDB and then closes the connection. Those registrations are connection-scoped, so persistent DuckDB tables still need to be created before they can be used in a later session.
- The next step is to define cleaning rules, create cleaned copies while preserving the original data, rerun the quality checks, and persist the cleaned tables for analysis.
