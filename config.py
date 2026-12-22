from pathlib import Path

MODEL = "qwen2.5:7b"
NUM_CTX = 32768
KEEP_ALIVE = "30m"
NUM_THREAD = 4   # CPU cores the model may use: fewer is slower but cooler. None lets Ollama decide


BASE = Path(__file__).resolve().parent
LOGO = BASE / "data" / "minutes_logo.png"   # the college logo, in the page and in the Word file


FACULTY_FILE = BASE / "meeting" / "faculty.json"   # made by scripts/scrape_faculty.py

# The departments, labs and committees the minutes can be made for. "name" is what the list shows (keep it under about
# 19 characters, or the sidebar cuts it off), "title" is the title of the meeting and "chair_role" is the role written next
# to the chair. To add one, copy a line. The first one is chosen when the app starts.
UNITS = [
    {"name": "Computer Science", "title": "Computer Science Department Meeting", "chair_role": "Chair Computer Science"},
    {"name": "Comp. & Info. Eng.", "title": "Computer and Information Engineering Department Meeting",
     "chair_role": "Chair Computer and Information Engineering"},
    {"name": "Mathematics", "title": "Mathematics Department Meeting", "chair_role": "Chair Mathematics"},
]
