import logging
import time
from typing import Callable, Dict, List

from app.core.config import settings

logger = logging.getLogger(__name__)


class ProductCatalogCache:
    """In-memory cache for the product catalog with TTL and stale fallback.

    The cache holds the list of product dictionaries and the timestamp of the
    last refresh. When ``get_products`` is called, it checks whether the cached
    data is older than ``settings.CATALOG_TTL_SECONDS`` (default 3600 s). If the
    cache is stale or empty, it calls ``fetch_func`` to retrieve a fresh list
    from Firestore; if that refresh fails (e.g. Firestore 429 quota exceeded)
    and cached data exists, it keeps serving the stale cache for 60 s before
    retrying.
    """

    _products: List[Dict] = []
    _last_refresh: float = 0.0

    @classmethod
    def get_products(cls, fetch_func: Callable[[], List[Dict]]) -> List[Dict]:
        """Return cached products or refresh if TTL elapsed."""
        now = time.time()
        if not cls._products or (now - cls._last_refresh) > settings.CATALOG_TTL_SECONDS:
            try:
                cls._products = fetch_func()
                cls._last_refresh = now
            except Exception as exc:
                if cls._products:
                    logger.warning("Error refrescando catálogo (%s); usando caché previo.", type(exc).__name__)
                    cls._last_refresh = now - max(0, settings.CATALOG_TTL_SECONDS - 60)
                    return cls._products
                raise
        return cls._products
