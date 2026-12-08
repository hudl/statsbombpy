import os
from tempfile import mkdtemp

from requests_cache import CachedSession

from statsbombpy.config import CACHED_CALLS_SECS

# Cache statsbombpy's own requests only. requests_cache.install_cache() would
# patch requests for the whole program that imports statsbombpy.
session = CachedSession(
    os.path.join(mkdtemp(), "statsbombpy"),
    backend="sqlite",
    expire_after=CACHED_CALLS_SECS,
)


def reset_connection_pools():
    """Discard inherited connections when a competition worker starts."""
    # Keep the session configuration and cached responses, but never share a
    # live HTTP connection between the parent and a forked worker.
    for adapter in session.adapters.values():
        adapter.close()
