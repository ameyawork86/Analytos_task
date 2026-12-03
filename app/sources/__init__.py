# Importing the modules registers the connectors.
from app.sources import adzuna, ashby, edgar, gnews, greenhouse, jsearch, lever  # noqa: F401,E402
from app.sources.base import REGISTRY, ScanRequest, SourceConnector  # noqa: F401
