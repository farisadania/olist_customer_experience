'''Calculates descriptive summaries of links between source datasets.

Inputs:
    Source DataFrames and, optionally, known geolocation ZIP prefixes.
Outputs:
    Relationship summaries and matched-record coverage counts for reports and CSVs.
'''

import logging
import pandas as pd


logger = logging.getLogger(__name__)


def establish_dataset_relationships(datasets, geolocation_zip_prefixes=None):
    '''Summarizes the loaded table links and their match coverage.

    Args:
        datasets: Mapping of source table names to their DataFrames.
        geolocation_zip_prefixes: Optional set of ZIP prefixes in the lookup table.

    Returns:
        A dictionary containing relationship descriptions and coverage counts.
    '''
    logger.info("Establishing relationships between source datasets.")
    return {
        "relationship_rows": relationship_rows(
            datasets,
            geolocation_zip_prefixes,
        ),
        "coverage_rows": relationship_coverage_rows(
            datasets,
            geolocation_zip_prefixes,
        ),
    }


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


def relationship_rows(datasets, geolocation_zip_prefixes=None):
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


def relationship_coverage_rows(datasets, geolocation_zip_prefixes=None):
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
