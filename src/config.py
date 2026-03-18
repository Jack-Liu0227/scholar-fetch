import os
from dotenv import load_dotenv

load_dotenv()

SPRINGER_META_API_KEY = os.getenv("SPRINGER_META_API_KEY") or os.getenv("SPRINGER_API_KEY", "")
SPRINGER_OA_API_KEY = os.getenv("SPRINGER_OA_API_KEY") or os.getenv("SPRINGER_OPENACCESS_API_KEY", "") or os.getenv("SPRINGER_API_KEY", "")
ELSEVIER_API_KEY = os.getenv("ELSEVIER_API_KEY", "")
WILEY_TDM_CLIENT_TOKEN = os.getenv("WILEY_TDM_CLIENT_TOKEN", "")
