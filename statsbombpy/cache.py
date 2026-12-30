import hashlib
import os
from tempfile import mkdtemp

from requests_cache import CachedSession, create_key

from statsbombpy.config import CACHED_CALLS_SECS

# The cache lives in a new directory for every process, so its keys can differ too.
_SALT = os.urandom(16)


def _key_per_login(request, **kwargs) -> str:
    """The default cache key, plus a digest of the login the request was sent with.

    requests-cache leaves the Authorization header out of its keys, so a second set of
    credentials would be answered with the data of the first. The digest is salted, so the
    login cannot be guessed from a cache file left on disk.
    """
    key = create_key(request, **kwargs)
    login = request.headers.get("Authorization")
    if not login:
        return key
    if isinstance(login, str):
        login = login.encode()
    return f"{key}-{hashlib.sha256(_SALT + login).hexdigest()}"


# Cache statsbombpy's own requests only. requests_cache.install_cache() would
# patch requests for the whole program that imports statsbombpy.
session = CachedSession(
    os.path.join(mkdtemp(), "statsbombpy"),
    backend="sqlite",
    expire_after=CACHED_CALLS_SECS,
    key_fn=_key_per_login,
)
