from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Protocol, Tuple, Union


SchemaDefinition = List[Tuple[str, str]]


@dataclass(frozen=True)
class CollectionSpec:
    collection_name: str
    merge_key: str
    raw_schema: SchemaDefinition
    curated_schema: SchemaDefinition
    clustering_fields: List[str] = field(default_factory=list)
    mongo_date_field: str = "createdAt"
    mongo_query_hint: Optional[Union[str, List[Tuple[str, int]]]] = None

    @property
    def curated_columns(self) -> List[str]:
        return [name for name, _ in self.curated_schema]

    @property
    def updatable_columns(self) -> List[str]:
        return [name for name in self.curated_columns if name != self.merge_key]


class CollectionPlugin(Protocol):
    spec: CollectionSpec

    def normalize_doc(self, doc: Dict[str, Any], batch_id: str, ingested_at: datetime) -> Dict[str, Any]:
        ...
