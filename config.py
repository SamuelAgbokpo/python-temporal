# config
import os
from dotenv import load_dotenv

# Load env file
env_path = os.path.join(os.path.dirname(__file__), ".env")
load_dotenv(env_path, override=True)

REQUIRED_ENVS = ["MONGO_URI", "MONGO_DB", "MONGO_COLLECTION", "gcp_cred_path", "GOOGLE_APPLICATION_CREDENTIALS"]

def get_envs() -> dict:
    missing = [e for e in REQUIRED_ENVS if not os.getenv(e)]
    if missing:
        raise ValueError(f"Missing required env vars: {', '.join(missing)}")
    return {e: os.getenv(e) for e in REQUIRED_ENVS}
