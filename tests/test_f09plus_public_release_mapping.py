"""The existing public release label follows the unchanged f0.9+ package."""
from ducky.version import FULL_VERSION, PUBLIC_RELEASE_VERSION, SERVICE_VERSION


def test_existing_public_release_label_maps_to_f09plus_without_version_bump():
    assert SERVICE_VERSION == "0.9.1"
    assert FULL_VERSION == "f0.9.1"
    assert PUBLIC_RELEASE_VERSION == "f0.9+"
