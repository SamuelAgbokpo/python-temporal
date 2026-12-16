from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Union

from pymongo.collection import Collection

from mongo_to_bigquery_etl.utils import parse_dt


class MongoExtractor:
    def __init__(self, collection: Collection) -> None:
        self.collection = collection

    @staticmethod
    def _sync_ts(doc: Dict[str, Any], date_field: str) -> Optional[datetime]:
        return parse_dt(doc.get(date_field))

    def extract_in_batches(
        self,
        start_ts: datetime,
        end_ts: datetime,
        batch_size: int,
        date_field: str = "createdAt",
        hint: Optional[Union[str, list]] = None,
    ) -> Iterable[List[Dict[str, Any]]]:
        last_date_val: Optional[datetime] = None
        last_id: Optional[Any] = None

        while True:
            if last_date_val is None:
                query: Dict[str, Any] = {
                    date_field: {"$gt": start_ts, "$lte": end_ts}
                }
            else:
                query = {
                    date_field: {"$gt": start_ts, "$lte": end_ts},
                    "$or": [
                        {date_field: {"$gt": last_date_val}},
                        {date_field: last_date_val, "_id": {"$gt": last_id}},
                    ],
                }

            cursor = self.collection.find(query)
            if hint:
                cursor = cursor.hint(hint)
            docs = list(cursor.limit(batch_size))
            if not docs:
                break

            docs.sort(key=lambda d: (self._sync_ts(d, date_field) or start_ts, d.get("_id")))

            yield docs

            tail = docs[-1]
            last_date_val = self._sync_ts(tail, date_field)
            last_id = tail.get("_id")
            if last_date_val is None:
                break

    def extract_full_scan_in_batches(self, batch_size: int) -> Iterable[List[Dict[str, Any]]]:
        last_id: Optional[Any] = None
        while True:
            query: Dict[str, Any] = {}
            if last_id is not None:
                query = {"_id": {"$gt": last_id}}

            docs = list(
                self.collection.find(query).sort([("_id", 1)]).limit(batch_size)
            )
            if not docs:
                break

            yield docs
            last_id = docs[-1].get("_id")
