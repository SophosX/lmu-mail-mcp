"""Zugriff auf PDFs ueber PDFium (pypdfium2) - immer nur EIN Zugriff gleichzeitig.

PDFium vertraegt keine gleichzeitigen Aufrufe aus mehreren Threads, auch nicht fuer verschiedene Dateien. Der Server
fuehrt Werkzeuge in Threads aus; fragt ein Assistent mehrere Seiten auf einmal ab, geht der gemeinsame Zustand der
Bibliothek kaputt: Danach scheitert JEDE Datei mit "Data format error" bis zum Neustart, oder der Prozess stuerzt ab.

Deshalb nirgends sonst pypdfium2 direkt benutzen, sondern:

    with offen(pfad_oder_bytes) as doc:      # Sperre gilt fuer den ganzen Block
        ...

Laenger dauernde Arbeit (Texterkennung) nicht in den Block legen, sonst warten alle anderen Abrufe.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager

SPERRE = threading.RLock()


@contextmanager
def offen(src):
    """PDF (Pfad oder Bytes) oeffnen und am Ende schliessen; waehrenddessen hat dieser Thread PDFium fuer sich."""
    with SPERRE:
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(src if isinstance(src, (bytes, bytearray)) else str(src))
        try:
            yield doc
        finally:
            doc.close()          # schliesst auch noch offene Seiten und Textebenen
