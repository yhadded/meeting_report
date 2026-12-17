"""The parts of the page that are not Streamlit widgets: the top bar, the step headers of the sidebar, the result of an
upload, and the empty workspace that fills the main area before there is anything to show.

Every piece of text that comes from a file (names, titles) goes through html.escape. The HTML is built on one line, because
a blank line would end the HTML block in markdown."""
import html

import streamlit as st

from ui.icons import svg
from ui.word_page import logo_uri

APP_NAME = "Meeting Notes Helper"


def esc(text):
    return html.escape(str(text or ""))


def show(markup):
    st.markdown(markup, unsafe_allow_html=True)


def topbar():
    """The dark bar over the page: the university logo, and the name of the app."""
    logo = logo_uri()
    mark = f"<img class='mn-logo' src='{logo}' alt='Khalifa University'>" if logo else ""
    return f"<div class='mn-topbar'>{mark}<span class='mn-brand'>{esc(APP_NAME)}</span></div>"


def sidebar_title():
    show("<h2 class='mn-setup'>Meeting setup</h2>")


def step(title):
    """The title at the top of each card of the sidebar: Upload files, Select meeting, Choose output."""
    show(f"<div class='mn-step'><span class='mn-step-title'>{esc(title)}</span></div>")


def status(kind, headline, detail=""):
    """A one-line result of an upload. kind is 'ok'."""
    more = f"<span>{esc(detail)}</span>" if detail else ""
    show(f"<div class='mn-status mn-{kind}'><b>{esc(headline)}</b>{more}</div>")


def empty(icon, title, text, box_title, box_text):
    """What the main area shows before there is a result: what this page is, and the box where the result will appear."""
    show(f"<div class='mn-hero'><div class='mn-hero-icon'>{svg(icon, 28)}</div><h2>{esc(title)}</h2><p>{esc(text)}</p></div>"
         f"<div class='mn-box'><div class='mn-box-head'>{svg('sparkles', 18)}<b>{esc(box_title)}</b></div>"
         f"<p>{esc(box_text)}</p></div>")


def minutes_empty():
    empty("doc", "Your meeting workspace", "Upload your transcript and select a meeting to generate structured meeting minutes.",
          "AI-generated meeting minutes", "Your generated content will appear here.")


def search_empty(button):
    empty("search", "Search the meeting", f"Type what you want to find in the sidebar, then press \u201c{button}\u201d.",
          "Your answer will appear here",
          "The model searches the transcript itself and answers with the lines it found. "
          "A 7B model searches less than it should, so read the answer against the meeting.")
