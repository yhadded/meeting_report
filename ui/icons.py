"""The few icons of the page, drawn as line icons (24 x 24, 1.8 stroke). `svg` puts one in the HTML; `mask_url` is the same
icon as a CSS mask, so a rule can paint it in any colour."""
from urllib.parse import quote

PATHS = {
    "doc": "<path d='M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z'/><path d='M14 3v5h5M9 13h6M9 17h6'/>",
    "search": "<circle cx='11' cy='11' r='7'/><path d='m21 21-4.3-4.3'/>",
    "upload": "<path d='M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4'/><path d='m17 8-5-5-5 5M12 3v12'/>",
    "calendar": "<path d='M8 2v4M16 2v4'/><rect width='18' height='18' x='3' y='4' rx='2'/><path d='M3 10h18M12 13v5M9.5 15.5h5'/>",
    "sparkles": "<path d='M9.9 15.5A2 2 0 0 0 8.5 14.1l-6.1-1.6a.5.5 0 0 1 0-1l6.1-1.6A2 2 0 0 0 9.9 8.5l1.6-6.1a.5.5 0 0 1 1 0l1.6 6.1a2 2 0 0 0 1.4 1.4l6.1 1.6a.5.5 0 0 1 0 1l-6.1 1.6a2 2 0 0 0-1.4 1.4l-1.6 6.1a.5.5 0 0 1-1 0z'/>",
}


def _svg(name, color, width):
    return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='{color}' stroke-width='{width}' "
            f"stroke-linecap='round' stroke-linejoin='round'>{PATHS[name]}</svg>")


def svg(name, size=20, width=1.8):
    """The icon as inline HTML; it takes the text colour of the place it is put in."""
    return _svg(name, "currentColor", width).replace("<svg ", f"<svg width='{size}' height='{size}' ", 1)


def mask_url(name):
    """The icon as the value of a CSS mask-image."""
    return "url(\"data:image/svg+xml," + quote(_svg(name, "black", 1.8), safe="/:=' ,.-_()") + "\")"
