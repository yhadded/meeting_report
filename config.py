from pathlib import Path


MODEL = "qwen2.5:7b"
NUM_CTX = 32768
KEEP_ALIVE = "30m"


BASE = Path(__file__).resolve().parent
PASSAGES_DIR = BASE / "data" / "passages"
OUTPUT_DIR = BASE / "outputs"
TRACE_DIR = BASE / "traces"
CHECKLIST_DIR = BASE / "checklists"

MAX_CALLS = 5
MAX_RESULTS = 5
MAX_QUERY_CHARS = 200
MAX_REPORT_CHARS = 20000
