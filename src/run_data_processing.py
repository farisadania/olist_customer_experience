'''Downloads Olist datasets, generates quality reports, and registers tables with DuckDB.

Inputs:
    KaggleHub's Olist dataset and its CSV files.
Outputs:
    A processing log, JSON, text, HTML, and CSV quality reports, and DataFrames registered with DuckDB.
'''

import kagglehub
import pandas as pd
import logging
from pathlib import Path
import duckdb
if __package__:
    from .data_quality_report import build_cleaning_report, write_cleaning_report
else:
    from data_quality_report import build_cleaning_report, write_cleaning_report

# Configure a file log for this processing run.
logging.basicConfig(filename='data_processing.log', level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logging.info("===================== Data Processing Starts =====================")

# Download the complete dataset folder from KaggleHub.
path = kagglehub.dataset_download("olistbr/brazilian-ecommerce")
logging.info(f"Path to dataset files: {path}")
dataset_dir = Path(path)

# Load one named CSV from the downloaded dataset folder.
def load_dataset_files(dataset_dir, filename):
    '''Loads a named CSV file from the downloaded KaggleHub dataset directory.

    Args:
        dataset_dir: Path to the directory containing the downloaded dataset files.
        filename: Name of the CSV file to load.

    Returns:
        A pandas DataFrame containing the CSV data.

    Raises:
        FileNotFoundError: If the requested CSV file is not in the dataset directory.
    '''
    file_path = dataset_dir / filename
    if not file_path.is_file():
        raise FileNotFoundError(f"Dataset file not found: {file_path}")
    return pd.read_csv(file_path)
    
# Map each source CSV filename to its logical table name.
dataset_to_name_dict = {
    "olist_orders_dataset.csv": "orders",
    "olist_order_items_dataset.csv": "items",
    "olist_order_payments_dataset.csv": "payments",
    "olist_order_reviews_dataset.csv": "reviews",
    "olist_customers_dataset.csv": "customers",
    "olist_products_dataset.csv": "products",
    "olist_sellers_dataset.csv": "sellers",
    "product_category_name_translation.csv": "category_translation",
}

# Load each source table and retain its filename for the report.
all_datasets = {}
dataset_filenames = {}
for filename, variablename in dataset_to_name_dict.items():
    dataset = load_dataset_files(dataset_dir, filename)
    all_datasets[variablename] = dataset
    dataset_filenames[variablename] = filename
    if dataset.empty:
        logging.warning(f"Dataset file {filename} is empty.")

# Generate quality reports before modifying dates or registering the tables.
report = build_cleaning_report(all_datasets, dataset_dir, dataset_filenames)
report_paths = write_cleaning_report(
    report,
    Path(__file__).resolve().parent.parent / "reports",
    all_datasets,
)
logging.info(f"Data cleaning reports written to {', '.join(str(report_path) for report_path in report_paths)}")
logging.info(
    f"Quality checks found {report['summary']['issues_by_severity']['error']} errors "
    f"and {report['summary']['issues_by_severity']['warning']} warnings."
)

# Convert configured timestamp columns after profiling the original source values.
date_columns = {
    "orders": ["order_purchase_timestamp", "order_approved_at", "order_delivered_carrier_date", "order_delivered_customer_date", "order_estimated_delivery_date"],
    "items": [],
    "payments": [],
    "reviews": ["review_creation_date", "review_answer_timestamp"],
    "customers": [],
    "products": [],
    "sellers": [],
    "category_translation": [],
}

for df_name, date_cols in date_columns.items():
    df = all_datasets[df_name]
    for col in date_cols:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors='coerce')
            if col == 'order_purchase_timestamp':
                min_date = df[col].min()
                logging.info(f"Minimum date in {df_name} for column {col}: {min_date}")
                max_date = df[col].max()
                logging.info(f"Maximum date in {df_name} for column {col}: {max_date}")

# Register the processed DataFrames with DuckDB, then always close the connection.
conn = None
try:
    logging.info("Connecting to DuckDB and creating a database for the datasets.")
    conn = duckdb.connect(database='olist_data.duckdb', read_only=False)

    for df_name, df in all_datasets.items():
        conn.register(df_name, df)
        logging.info(f"Registered {df_name} DataFrame with DuckDB.")
except Exception:
    logging.exception("Error occurred while connecting to DuckDB or registering DataFrames.")
    raise
finally:
    if conn is not None:
        conn.close()

logging.info(f"All dataset files loaded successfully. Total files: {len(all_datasets)}")