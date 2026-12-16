from typing import Dict

from mongo_to_bigquery_etl.plugins.adept_account_items import AdeptAccountItemsPlugin
from mongo_to_bigquery_etl.plugins.base import CollectionPlugin
from mongo_to_bigquery_etl.plugins.bill_payment_transaction_items import BillPaymentTransactionItemsPlugin
from mongo_to_bigquery_etl.plugins.cashier_remittance_items import CashierRemittanceItemsPlugin


PLUGINS: Dict[str, CollectionPlugin] = {
    "bill_payment_transaction_items": BillPaymentTransactionItemsPlugin(),
    "adept_account_items": AdeptAccountItemsPlugin(),
    "cashier_remittance_items": CashierRemittanceItemsPlugin(),
}


def get_plugin(collection_name: str) -> CollectionPlugin:
    plugin = PLUGINS.get(collection_name)
    if plugin is None:
        available = ", ".join(sorted(PLUGINS.keys()))
        raise ValueError(
            f"No plugin registered for collection '{collection_name}'. Available plugins: {available}"
        )
    return plugin
