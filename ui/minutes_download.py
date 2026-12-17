"""The Word download of the edited minutes.

The page hands its new text to the app when the user pauses or leaves a box. Leaving it and pressing Download are one
movement, so a file prepared when the page was drawn would miss the last edit. The file is therefore made at the moment
of the click, after the page has taken in what was typed."""
import threading
import time

import streamlit as st

from minutes.docx_export import minutes_docx_bytes
from minutes.edit import edited_minutes

GATE_KEY = "minutes_gate"
SETTLE = 0.2      # seconds to let a page update that the same click set off begin
PATIENCE = 4.0    # longest wait for that update to end


class Gate:
    """Tells the download thread whether the page is being redrawn: the script marks when a draw starts and when it ends.
    A draw can sit inside another (the editing page redraws alone when the user types), so draws are counted."""

    def __init__(self):
        self.depth = 0
        self.lock = threading.Lock()

    def begin(self):
        with self.lock:
            self.depth += 1

    def end(self):
        with self.lock:
            self.depth = max(0, self.depth - 1)

    def busy(self):
        return self.depth > 0


def file_builder(minutes, state, gate, settle=None, patience=None):
    """The function that makes the Word file when the download is clicked, from the newest edits."""
    def build():
        time.sleep(SETTLE if settle is None else settle)
        deadline = time.monotonic() + (PATIENCE if patience is None else patience)
        while gate.busy() and time.monotonic() < deadline:
            time.sleep(0.05)
        return minutes_docx_bytes(edited_minutes(minutes, state))
    return build


def download_button(label, builder, fallback, file_name, mime, icon=None):
    """A download button whose file is made when it is clicked. If this Streamlit cannot do that, the file made while the
    page was drawn (`fallback()`) is used, as before."""
    options = dict(file_name=file_name, mime=mime, type="primary", width="stretch")
    if icon:
        options["icon"] = icon
    try:
        return st.download_button(label, data=builder, **options)
    except TypeError:
        options.pop("icon", None)
        return _download_without_icon(label, builder, fallback, options)
    except Exception:
        return st.download_button(label, data=fallback(), **options)


def _download_without_icon(label, builder, fallback, options):
    try:
        return st.download_button(label, data=builder, **options)
    except Exception:
        return st.download_button(label, data=fallback(), **options)
