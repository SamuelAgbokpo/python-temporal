from temporalio import activity
from helpers.mongodb_handler import MongoDBHandler
from typing import List

class UtilAggregationResult:
    def __init__(self, service: str, totalAmount: float, totalCommission: float, count: int):
        self.service = service
        self.totalAmount = totalAmount
        self.totalCommission = totalCommission
        self.count = count

    def to_dict(self):
        return {
            "service": self.service,
            "totalAmount": self.totalAmount,
            "totalCommission": self.totalCommission,
            "count": self.count
        }

@activity.defn(name="aggregate_by_util")
class AggregateByUtilActivity:
    def __init__(self):
        pass

    @activity.run
    async def run(self, uri: str, db_name: str, collection_name: str):
        pipeline = [
            {"$match": {"status": "fulfilled"}},
            {"$group": {
                "_id": "$util",
                "totalAmount": {"$sum": {"$convert": {"input": "$amount", "to": "double", "onError": 0, "onNull": 0}}},
                "totalCommission": {"$sum": {"$convert": {"input": {"$ifNull": ["$commission_amount", "0"]}, "to": "double", "onError": 0, "onNull": 0}}},
                "count": {"$sum": 1}
            }},
            {"$project": {
                "_id": 0,
                "service": "$_id",
                "totalAmount": 1,
                "totalCommission": 1,
                "count": 1
            }}
        ]
        handler = MongoDBHandler(uri, db_name)
        try:
            results = handler.aggregate(collection_name, pipeline)
            model_results: List[UtilAggregationResult] = []
            for r in results:
                model_results.append(
                    UtilAggregationResult(
                        service=r.get("service"),
                        totalAmount=r.get("totalAmount", 0.0),
                        totalCommission=r.get("totalCommission", 0.0),
                        count=r.get("count", 0)
                    )
                )
            return [m.to_dict() for m in model_results]
        finally:
            handler.close()
