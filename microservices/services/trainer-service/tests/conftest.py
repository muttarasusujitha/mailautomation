from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from shared import curriculum_catalog


@pytest.fixture(scope="session", autouse=True)
def curriculum_catalog_snapshot():
    """Exercise the real archive parser and checksum checks with a pinned S3 response."""
    archive = Path(__file__).with_name("fixtures") / "curriculum-catalog.zip"
    client = Mock()
    client.get_object.side_effect = lambda **kwargs: {"Body": BytesIO(archive.read_bytes())}
    with patch.object(curriculum_catalog, "boto3", SimpleNamespace(client=Mock(return_value=client))):
        yield
