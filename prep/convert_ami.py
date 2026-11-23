import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

NITE = "{http://nite.sourceforge.net/}"
HREF = re.compile(r"^(?P<file>[^#]+)#id\((?P<first>[^)]+)\)(?:\.\.id\((?P<last>[^)]+)\))?$")
SOURCE = (
    "AMI Meeting Corpus, manual annotations v1.6.2, AMI Consortium, "
    "https://groups.inf.ed.ac.uk/ami/corpus/, CC BY 4.0. "
    "Converted by convert_ami.py from NXT XML (words + segments)."
)
NOTE = (
    "One utterance = one AMI segment. All speakers are merged by segment start time, so "
    "the order is approximate where speech overlaps. Only <w> words are kept (punctuation "
    "is attached to the previous word); vocal sounds and segments without words are dropped."
)


def load_words(path, tag_counts):
    root = ET.parse(path).getroot()
    elements = []
    for el in root.iter():
        if el is root:
            continue
        tag_counts[el.tag] += 1
        elements.append({
            "id": el.get(NITE + "id"),
            "tag": el.tag,
            "text": (el.text or "").strip(),
            "punc": el.get("punc") == "true",
        })
    return elements, {e["id"]: i for i, e in enumerate(elements)}


def utterance_text(elements, index, fname, first, last):
    for word_id in (first, last):
        if word_id and word_id not in index:
            raise ValueError(f"id {word_id} not found in {fname}")
    start = index[first]
    end = index[last] if last else start
    if end < start:
        raise ValueError(f"range {first}..{last} runs backwards in {fname}")

    words = []
    for el in elements[start:end + 1]:
        if el["tag"] != "w" or not el["text"]:
            continue
        if el["punc"] and words:
            words[-1] += el["text"]
        else:
            words.append(el["text"])
    return " ".join(words)


def convert_meeting(ami_root, meeting):
    words_dir = ami_root / "words"
    seg_files = sorted((ami_root / "segments").glob(f"{meeting}.*.segments.xml"))
    if not seg_files:
        sys.exit(f"No segment files for {meeting} in {ami_root / 'segments'}")

    cache, tag_counts = {}, Counter()
    utterances, empty = [], 0
    for seg_path in seg_files:
        speaker = seg_path.name.split(".")[1]
        for seg in ET.parse(seg_path).getroot().iter("segment"):
            parts = []
            for child in seg.iter(NITE + "child"):
                match = HREF.match(child.get("href", ""))
                if not match:
                    raise ValueError(f"unexpected href in {seg_path.name}: {child.get('href')}")
                fname = match["file"]
                if fname not in cache:
                    cache[fname] = load_words(words_dir / fname, tag_counts)
                elements, index = cache[fname]
                parts.append(utterance_text(elements, index, fname, match["first"], match["last"]))
            text = " ".join(p for p in parts if p)
            if not text:
                empty += 1
                continue
            utterances.append({
                "speaker": speaker,
                "start": float(seg.get("transcriber_start")),
                "end": float(seg.get("transcriber_end")),
                "text": text,
            })

    utterances.sort(key=lambda u: (u["start"], u["end"], u["speaker"]))
    for number, u in enumerate(utterances, 1):
        u.update(meeting_id=meeting, line_id=f"L{number:04d}")
    return utterances, empty, tag_counts


def write_outputs(meeting, utterances, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{meeting}_full.json"
    txt_path = out_dir / f"{meeting}_full.txt"
    data = {"meeting_id": meeting, "source": SOURCE, "note": NOTE, "utterances": utterances}
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    with open(txt_path, "w", encoding="utf-8") as f:
        for u in utterances:
            f.write(f"{u['line_id']} [{u['speaker']} {u['start']:.1f}-{u['end']:.1f}] {u['text']}\n")
    return json_path, txt_path


def main():
    ap = argparse.ArgumentParser(description="Convert one AMI meeting from NXT XML to JSON and text.")
    ap.add_argument("ami_root", type=Path, help="extracted ami_public_manual_1.6.2 folder")
    ap.add_argument("meeting", help="meeting id, for example ES2008a")
    ap.add_argument("--out", type=Path, default=Path("data/passages"))
    args = ap.parse_args()

    utterances, empty, tag_counts = convert_meeting(args.ami_root, args.meeting)
    json_path, txt_path = write_outputs(args.meeting, utterances, args.out)

    speakers = sorted({u["speaker"] for u in utterances})
    print(f"{args.meeting}: {len(utterances)} utterances from speakers {speakers}")
    print(f"skipped {empty} segments without words")
    print(f"element types seen in the words files: {dict(tag_counts)}")
    print(f"wrote {json_path}")
    print(f"wrote {txt_path}\n")
    for u in utterances[:8]:
        print(f"{u['line_id']} [{u['speaker']} {u['start']:.1f}-{u['end']:.1f}] {u['text'][:100]}")


if __name__ == "__main__":
    main()