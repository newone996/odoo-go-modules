# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
"""QR codes as inline SVG, generated on the server (no external service, no new dependency).

The module matrix comes from reportlab's QR encoder, which every Odoo 17-20 installation already has (Odoo itself
renders QR codes with it at /report/barcode). Only the drawing is done here."""
from reportlab.graphics.barcode import qrencoder

QUIET_ZONE = 4  # modules of white border required by the QR specification


def qr_matrix(text, level="M"):
    """List of rows of booleans (True = dark) for ``text`` at error-correction ``level`` (L, M, Q, H)."""
    ecl = getattr(qrencoder.QRErrorCorrectLevel, level)
    code = qrencoder.QRCode(None, ecl)  # None: smallest version that fits
    code.addData(text)
    code.make()
    count = code.getModuleCount()
    return [[bool(code.isDark(row, col)) for col in range(count)] for row in range(count)]


def qr_svg(text, size=None, level="M", dark="#000000", light="#ffffff", title=None):
    """An ``<svg>`` element (str) drawing ``text`` as a QR code. One ``<path>`` (a unit square per dark module),
    crisp edges, a white quiet zone; ``size`` (px) sets width/height, otherwise it scales to its container."""
    matrix = qr_matrix(text, level)
    n = len(matrix) + 2 * QUIET_ZONE
    parts = []
    for r, row in enumerate(matrix):
        c = 0
        while c < len(row):
            if row[c]:
                start = c
                while c < len(row) and row[c]:
                    c += 1
                parts.append("M%d %dh%dv1h-%dz" % (start + QUIET_ZONE, r + QUIET_ZONE, c - start, c - start))
            else:
                c += 1
    dims = ' width="%d" height="%d"' % (size, size) if size else ""
    label = '<title>%s</title>' % _xml(title) if title else ""
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d"%s shape-rendering="crispEdges" '
            'role="img">%s<rect width="%d" height="%d" fill="%s"/><path fill="%s" d="%s"/></svg>'
            % (n, n, dims, label, n, n, light, dark, "".join(parts)))


def _xml(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))
