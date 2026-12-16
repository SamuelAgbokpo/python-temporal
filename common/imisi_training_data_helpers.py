import re
import json
import hashlib
from typing import Any, Dict, List, Optional


SUPPORTED_INTENTS = [
    "buy_electricity", "buy_airtime", "buy_data", "buy_tv", "flight", "conversation"
]

INTENT_ENTITY_CONFIG = {
    "buy_electricity": {
        "required": ["meter_number", "amount", "provider", "phone_number"],
        "optional": ["meter_type", "email", "customer_name"],
    },
    "buy_airtime": {
        "required": ["phone_number", "amount", "network_provider"],
        "optional": ["email"],
    },
    "buy_data": {
        "required": ["phone_number", "network_provider"],
        "optional": ["data_plan", "amount"],
    },
    "buy_tv": {
        "required": ["tv_provider", "iuc_number", "phone_number"],
        "optional": ["amount", "email"],
    },
    "retrieve_token": {
        "required": ["meter_number"],
        "optional": ["phone_number", "meter_type", "provider", "phone_number"],
    }
}

PHONE_PATTERN = re.compile(r"\+?\d[\d\s\-]{8,14}\d")

MESSAGES_COLLECTION = "whatsapp_callback_messages"
USER_PROFILES_COLLECTION = "imisi_user_profiles"
BENEFICIARIES_COLLECTION = "imisi_beneficiaries"
TRANSACTION_RECORDS_COLLECTION = "imisi_transaction_records"


def hash_sender_id(sender_id: str) -> str:
    return hashlib.sha256(sender_id.encode()).hexdigest()[:16]


def strip_phone_numbers(text: str) -> str:
    return PHONE_PATTERN.sub("[PHONE]", text)


def find_entity_spans(text: str, entities: Dict[str, Any]) -> List[Dict]:
    spans = []
    if not text or not entities:
        return spans
    text_lower = text.lower()
    for entity_name, value in entities.items():
        if value is None:
            continue
        str_value = str(value).lower()
        start = text_lower.find(str_value)
        if start >= 0:
            spans.append({
                "entity": entity_name,
                "value": str(value),
                "start": start,
                "end": start + len(str_value),
            })
    return spans



def get_user_text(msg: Dict) -> str:
    """Extract user text from a MongoDB message document."""
    body = msg.get("body_content")
    if isinstance(body, str):
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                return (parsed.get("text") or "").strip()
            return body.strip()
        except (json.JSONDecodeError, TypeError):
            return body.strip()
    if isinstance(body, dict):
        return (body.get("text") or "").strip()
    return ""


def _get_bot_response(msg: Dict) -> Dict:
    bot = msg.get("bot_response")
    if not isinstance(bot, dict):
        return {}
    return bot


def get_bot_text(msg: Dict) -> str:
    bot = _get_bot_response(msg)
    return (bot.get("text") or "").strip()


def get_bot_intent(msg: Dict) -> str:
    bot = _get_bot_response(msg)
    return bot.get("intent") or ""


def get_bot_entities(msg: Dict) -> Dict:
    bot = _get_bot_response(msg)
    return bot.get("entities") or {}


def get_bot_language(msg: Dict) -> str:
    bot = _get_bot_response(msg)
    return bot.get("language", "English")


def strip_mongo_id(doc: Dict) -> Dict:
    """Remove _id field from a MongoDB document for clean JSONL output."""
    if doc and "_id" in doc:
        doc = {k: v for k, v in doc.items() if k != "_id"}
    return doc


def build_transaction_outcomes(transactions: List[Dict]) -> Dict[str, str]:
    """Build intent-to-outcome map from transaction records."""
    outcomes: Dict[str, str] = {}
    for txn in transactions:
        intent = txn.get("intent", "")
        status = txn.get("payment_status", "")
        if status == "success":
            outcomes[intent] = "fulfilled"
        elif status in ("failed", "cancelled"):
            outcomes.setdefault(intent, "cancelled")
        else:
            outcomes.setdefault(intent, "pending")
    return outcomes


def extract_intent_samples(
    messages: List[Dict],
    sender_hash: str,
    anonymize: bool,
    transaction_outcomes: Dict[str, str],
) -> List[Dict]:
    """Extract one intent sample per message that has an intent label."""
    samples = []
    for idx, msg in enumerate(messages):
        intent = get_bot_intent(msg)
        user_input = get_user_text(msg)
        if not user_input or not intent:
            continue

        text = strip_phone_numbers(user_input) if anonymize else user_input

        context_turns = []
        start = max(0, idx - 4)
        for prev in messages[start:idx]:
            prev_user = get_user_text(prev)
            prev_bot = get_bot_text(prev)
            if anonymize:
                prev_user = strip_phone_numbers(prev_user)
                prev_bot = strip_phone_numbers(prev_bot)
            if prev_user:
                context_turns.append(f"USER: {prev_user}")
            if prev_bot:
                context_turns.append(f"BOT: {prev_bot}")

        samples.append({
            "text": text,
            "label": intent,
            "sub_intent": None,
            "context_turns": context_turns,
            "outcome": transaction_outcomes.get(intent, "unknown"),
            "language": get_bot_language(msg),
            "sender_id_hash": sender_hash,
            "timestamp": msg.get("created_at"),
        })

    return samples


def extract_entity_samples(
    messages: List[Dict], sender_hash: str, anonymize: bool
) -> List[Dict]:
    """Extract entity samples with accumulated entities per intent."""
    samples = []
    accumulated_entities: Dict[str, Dict[str, Any]] = {}

    for msg in messages:
        intent = get_bot_intent(msg)
        user_input = get_user_text(msg)
        msg_entities = get_bot_entities(msg)

        config = INTENT_ENTITY_CONFIG.get(intent)
        if not config or not user_input:
            continue

        if intent not in accumulated_entities:
            accumulated_entities[intent] = {}
        for k, v in msg_entities.items():
            if v is not None:
                accumulated_entities[intent][k] = v

        all_entities = accumulated_entities[intent]

        text = strip_phone_numbers(user_input) if anonymize else user_input
        required = config["required"]
        optional = config.get("optional", [])
        present = {
            k: v for k, v in all_entities.items()
            if v is not None and k in required + optional
        }
        missing = [e for e in required if e not in present or present.get(e) is None]

        spans = find_entity_spans(user_input, present) if not anonymize else []

        samples.append({
            "text": text,
            "intent": intent,
            "entities": present,
            "entity_spans": spans,
            "required_entities": required,
            "missing_entities": missing,
            "language": get_bot_language(msg),
            "sender_id_hash": sender_hash,
            "timestamp": msg.get("created_at"),
        })

    return samples


def extract_dialogue_turns(
    messages: List[Dict],
    sender_hash: str,
    anonymize: bool,
    transaction_outcomes: Dict[str, str],
) -> List[Dict]:
    """Extract dialogue turns in OpenAI chat-completion format."""
    samples = []
    total_turns = len(messages)

    for idx, msg in enumerate(messages):
        intent = get_bot_intent(msg)
        user_input = get_user_text(msg)
        bot_text = get_bot_text(msg)

        if not user_input or not bot_text:
            continue

        if anonymize:
            user_input = strip_phone_numbers(user_input)
            bot_text = strip_phone_numbers(bot_text)

        chat_messages = []
        start = max(0, idx - 6)
        for prev in messages[start:idx]:
            prev_user = get_user_text(prev)
            prev_bot = get_bot_text(prev)
            if anonymize:
                prev_user = strip_phone_numbers(prev_user)
                prev_bot = strip_phone_numbers(prev_bot)
            if prev_user:
                chat_messages.append({"role": "user", "content": prev_user})
            if prev_bot:
                chat_messages.append({"role": "assistant", "content": prev_bot})

        chat_messages.append({"role": "user", "content": user_input})
        chat_messages.append({"role": "assistant", "content": bot_text})

        samples.append({
            "messages": chat_messages,
            "intent": intent,
            "turn_position": idx,
            "total_turns": total_turns,
            "outcome": transaction_outcomes.get(intent, "unknown"),
            "sender_id_hash": sender_hash,
            "timestamp": msg.get("created_at"),
        })

    return samples


def extract_recommendation_features(
    profile: Optional[Dict],
    beneficiaries: List[Dict],
    transactions: List[Dict],
    messages: List[Dict],
    sender_hash: str,
) -> Optional[Dict]:
    """Extract user-level features for recommendation models."""
    usage = {}
    if profile:
        usage = profile.get("usage_patterns") or {}

    if not usage and not messages:
        return None

    intent_sequence = []
    seen_consecutive = None
    for msg in messages:
        intent = get_bot_intent(msg)
        if intent and intent != seen_consecutive:
            intent_sequence.append(intent)
            seen_consecutive = intent

    beneficiary_count = len(beneficiaries)

    verified = {}
    if profile:
        vd = profile.get("verified_details") or {}
        for service in ["electricity", "airtime", "data", "tv"]:
            verified[f"has_verified_{service}"] = bool(vd.get(service))

    service_counts = usage.get("service_counts", {})
    if not service_counts:
        for txn in transactions:
            intent = txn.get("intent", "")
            service_counts[intent] = service_counts.get(intent, 0) + 1

    return {
        "sender_id_hash": sender_hash,
        "most_used_service": usage.get("most_used_service"),
        "service_counts": service_counts,
        "average_amounts": usage.get("average_amounts", {}),
        "peak_hours": usage.get("peak_hours", []),
        "peak_days": usage.get("peak_days", []),
        "transaction_count": usage.get("transaction_count", len(transactions)),
        "beneficiary_count": beneficiary_count,
        "intent_sequence": intent_sequence,
        **verified,
    }


class JsonlWriter:
    def __init__(self, filepath: str):
        self.filepath = filepath
        self.file = open(filepath, "w", encoding="utf-8")
        self.count = 0

    def write(self, record: Dict):
        self.file.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        self.count += 1

    def close(self):
        self.file.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
