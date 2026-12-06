"""Shared XML serialization helpers."""

from lxml import etree

XML_DECLARATION = b'<?xml version="1.0" encoding="UTF-8"?>\n'


def serialize_xml(root: etree._Element) -> bytes:
    """Serialize *root* as UTF-8 with a double-quoted XML declaration.

    lxml's ``xml_declaration=True`` emits single-quoted attributes; the
    declaration is written explicitly so output matches the spec (§34.5).
    """
    return XML_DECLARATION + etree.tostring(root, encoding="UTF-8", pretty_print=True)
