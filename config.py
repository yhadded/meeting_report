from pathlib import Path

MODEL = "qwen2.5:7b"
NUM_CTX = 32768
KEEP_ALIVE = "30m"
NUM_THREAD = 4


BASE = Path(__file__).resolve().parent
LOGO = BASE / "data" / "minutes_logo.png"


FACULTY_FILE = BASE / "meeting" / "faculty.json"

UNITS = [
    {"name": "Computer Science", "title": "Computer Science Department Meeting", "chair_role": "Chair Computer Science"},
    {"name": "Comp. & Info. Eng.", "title": "Computer and Information Engineering Department Meeting",
     "chair_role": "Chair Computer and Information Engineering"},
    {"name": "Mathematics", "title": "Mathematics Department Meeting", "chair_role": "Chair Mathematics"},
]
