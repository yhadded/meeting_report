"""Rebuilds meeting/faculty.json from the People lists of the KU department pages.

Run it by hand, from the repository folder, when the lists change (the app itself never goes on the web):
    pip install requests beautifulsoup4
    python scripts/scrape_faculty.py          # writes meeting/faculty.json
    python scripts/scrape_faculty.py --show   # only prints what it found

On the department pages each person is a link to /college-people/<name>, and its text is the name with the title,
then the role line. Check the result before you commit it: the pages are not always consistent (a link text that
differs from the name, lower-case names). Add the other departments of the college to PAGES."""
import json
import re
import sys
from pathlib import Path

import requests
from bs4 import BeautifulSoup

PAGES = {
    "Computer Science": "https://www.ku.ac.ae/department/department-of-computer-science/",
    "Mathematics": "https://www.ku.ac.ae/department/department-of-mathematics/",
}
OUT = Path(__file__).resolve().parent.parent / "meeting" / "faculty.json"
ROLE_START = re.compile(r"\s+(?=(?:Associate Professor|Assistant Professor|Professor|Senior Lecturer|Lecturer|"
                        r"Senior Lab Engineer|Lab Engineer|Administrative Assistant|Chair|Dean|Visiting|Adjunct)\b)")


def tidy(name):
    """'Dr. mohamed jouini' -> 'Dr. Mohamed Jouini' (a word that is all lower case gets a capital)."""
    return " ".join(w.capitalize() if w.islower() else w for w in name.split())


def read_page(department, url):
    html = requests.get(url, timeout=30, headers={"User-Agent": "meeting-notes-helper (faculty list)"}).text
    people, seen = [], set()
    for link in BeautifulSoup(html, "html.parser").select('a[href*="/college-people/"]'):
        text = " ".join(link.get_text(" ", strip=True).split())
        if not text:
            continue
        parts = ROLE_START.split(text, maxsplit=1)
        name, role = tidy(parts[0]), (parts[1] if len(parts) > 1 else "")
        if name and name.lower() not in seen:
            seen.add(name.lower())
            people.append({"name": name, "role": role, "department": department})
    return people


def main():
    people = []
    for department, url in PAGES.items():
        found = read_page(department, url)
        print(f"{department}: {len(found)} people")
        people += found
    if "--show" in sys.argv:
        for p in people:
            print(" ", p["name"], "|", p["role"], "|", p["department"])
        return
    OUT.write_text(json.dumps({"about": "People of the College of Computing and Mathematical Sciences, made by "
                               "scripts/scrape_faculty.py.", "people": people}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("written", OUT)


if __name__ == "__main__":
    main()
