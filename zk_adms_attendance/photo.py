"""Helpers to tell real photos from the SVG initials Odoo generates."""


def _as_text(content):
    if isinstance(content, (bytes, bytearray)):
        content = bytes(content).decode('ascii', 'ignore')
    return (content or '').lstrip()


def is_svg(content):
    """Whether base64 `content` is an SVG ("<?xml" / "<svg")."""
    return _as_text(content).startswith(('PD94bW', 'PHN2Z'))


def is_photo(content):
    """Whether base64 `content` is a JPEG or a PNG."""
    return _as_text(content).startswith(('/9j/', 'iVBORw0KGg'))
