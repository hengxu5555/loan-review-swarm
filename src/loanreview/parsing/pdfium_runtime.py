"""One process-wide mutex for every native PDFium object lifecycle.

PDFium is not thread-safe even when threads operate on different documents:
https://pypdfium2.readthedocs.io/en/stable/python_api.html#incompatibility-with-threading

Use an RLock because rendering calls the same preflight routine while holding it.
Close all native handles before releasing this lock; do not return live handles.
"""

from threading import RLock

PDFIUM_LOCK = RLock()
