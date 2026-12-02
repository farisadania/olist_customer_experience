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

The `geolocation` table is used separately for ZIP-prefix coverage in the relationship overview. Only its ZIP-prefix column is read; the full, large lookup is not included in the eight-table quality profile.

## Run the pipeline

From the repository root, create and activate a virtual environment, install the listed dependencies, and run the processing script:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python src\run_customer_experience_pipeline.py
```

The script downloads the dataset if it is not already available in the KaggleHub cache. It builds the quality report and order-level feature dataset from the source tables, then exports the reports and feature CSV.

## Reports and investigation files

The combined, project-wide HTML report is written to `reports\olist_customer_experience_report.html`. Its tabs contain dataset relationships, data quality, and the order-level analytical dataset; later project stages can add their outputs as additional tabs.

Supporting exports are organized under `reports\data_relationships_and_quality\`:

| Path | Contents |
| --- | --- |
| `data_relationships\data_relationships.csv` | Relationship descriptions and observed dataset summaries |
| `data_relationships\relationship_match_coverage.csv` | Matched and total records, with coverage percentage, for each relationship |
| `data_quality\data_relationship_and_quality.txt` | Readable quality report |
| `data_quality\data_relationship_and_quality.json` | Structured quality report data |
| `data_quality\data_quality_findings.csv` | Combined findings export with finding details and affected-record fields |
| `data_quality\duplicate_primary_key.csv` | Original affected rows from the table with duplicate primary keys |
| `data_quality\unmatched_foreign_key.csv` | Original affected rows with unmatched foreign-key values |
| `data_quality\timestamp_order_violation.csv` | Original affected order rows with timestamp-order violations |

The relationship CSVs export the relationship summaries and coverage metrics shown in the HTML report; they do not contain joined source records. The three finding-specific quality CSVs contain only the original source-table columns. They are sorted by the table's primary key: `review_id`, `product_id`, or `order_id`, respectively. The timestamp file combines the affected rows from both timestamp checks without duplicating an order that violates both.

The HTML report's first tab maps the main dataset relationships and shows match-coverage bars, followed by summaries of repeat customers, order items, product-category translations, seller activity, payment behavior, review scores by order status, and customer/seller ZIP-prefix coverage. The second tab contains the quality findings, examples, and dataset profiles. The third tab summarizes the order-level feature dataset, defines its derived fields, and links to the CSV export.

## Order-level analytical dataset

The pipeline creates `data\processed\order_level_features.csv`, with one row per order. It retains the order columns and adds aggregated item, payment, customer-state, and latest-review fields. Item and payment records are aggregated separately before joining to orders to prevent their multiple rows from multiplying each other.

- Item count is the number of item rows; item value and freight are summed; seller and product counts are distinct counts.
- The main product category is the category with the most item rows, with ties resolved by total item value and then alphabetically. English translations are used when available; otherwise the original category name is retained.
- Payment value is summed, maximum installments are retained, and the main payment type is the type with the largest summed value, with alphabetical tie-breaking.
- The latest review is selected by creation date, then answer timestamp; exact ties use source-row order. All selected review fields are prefixed with `latest_`. Review fields are outcomes, so they should not be used as predictors when the target is review score.
- Orders without item or payment records remain in the dataset. Their corresponding counts and totals are zero; missing values within existing source rows remain missing.

The source tables are not modified. The exported table is an analytical feature dataset, not a cleaned replacement for the source data.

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

### What the unmatched product categories show

Thirteen product rows have a non-null `product_category_name` with no matching entry in `category_translation.product_category_name`. The example value in the report is `pc_gamer`. Because the reference table contains English translations, an unmatched value can indicate an untranslated category rather than an invalid product. The product IDs and original category values remain available.

This finding matters for analyses grouped by translated English category: an inner join to the translation table can omit these products, while a left join can leave their translated category blank. Product-level analyses that do not depend on the English translation are not affected by this category lookup mismatch.

### What the timestamp violations show

The report finds 1,359 orders where `order_approved_at` is later than `order_delivered_carrier_date`, and 23 orders where `order_delivered_carrier_date` is later than `order_delivered_customer_date`. Together, these findings appear in 1,382 affected order rows in `timestamp_order_violation.csv`. The timestamps conflict with the expected event sequence, but the finding alone does not establish which timestamp is incorrect.

The affected rows are relevant to calculations of the corresponding elapsed times: approval-to-carrier for the first finding, and carrier-to-customer for the second. They may also affect analyses that require a valid event sequence. Order counts or product-level analyses that do not use these timestamp relationships are not directly affected by these findings. The pipeline preserves the original rows and timestamps without correcting or removing them.

## Project status and next steps

- The quality checks and investigation exports are implemented in [`src/data_quality_report.py`](src/data_quality_report.py).
- Order-level aggregation is implemented in [`src/order_level_features.py`](src/order_level_features.py).
- Dataset loading, report generation, and feature export are implemented in [`src/run_customer_experience_pipeline.py`](src/run_customer_experience_pipeline.py).
- No source rows are removed or corrected; the current findings do not trigger automatic cleaning.
- The source and derived datasets are processed with Pandas; the order-level dataset is exported to `data\processed\order_level_features.csv`.
- The next step is to define a modeling target and validate candidate features, including which review fields are appropriate for the intended prediction task.
