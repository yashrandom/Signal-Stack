import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / '.env')
DATA = Path(os.getenv('SIGNAL_DATA_DIR', str(ROOT / 'data')))
DATA.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA / 'signal_stack.sqlite3'
OLLAMA_URL = os.getenv('OLLAMA_URL', 'http://127.0.0.1:11434').rstrip('/')
OLLAMA_MODEL = os.getenv('OLLAMA_MODEL', 'qwen2.5:3b')
AI_MODE = os.getenv('AI_MODE', 'auto')
USER_AGENT = os.getenv('CRAWLER_USER_AGENT', 'SignalStackResearch/1.0')
TIMEOUT = float(os.getenv('HTTP_TIMEOUT', '15'))
MAX_BYTES = 2_000_000
MAX_UPLOAD = 10_000_000
MAX_ITEMS = 20
# Only for controlled environments whose outbound proxy independently blocks private networks.
TRUSTED_EGRESS_PROXY = os.getenv('TRUSTED_EGRESS_PROXY', '0') == '1'
