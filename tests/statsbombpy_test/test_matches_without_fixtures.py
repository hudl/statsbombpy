from unittest import mock

import pandas as pd
import pytest

from statsbombpy import sb

CREDS = {"user": "u", "passwd": "p"}


@pytest.mark.parametrize(
    "creds, source",
    [(CREDS, "statsbombpy.api_client.matches"), ({}, "statsbombpy.public.matches")],
)
@pytest.mark.filterwarnings("ignore:credentials were not supplied")
def test_a_season_without_matches(creds, source):
    with mock.patch(source, return_value={}):
        matches = sb.matches(1, 1, creds=creds)
        assert isinstance(matches, pd.DataFrame)
        assert matches.empty
        assert sb.matches(1, 1, fmt="dict", creds=creds) == {}
