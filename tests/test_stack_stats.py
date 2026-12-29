import pytest
from stack_stats import to_mib


@pytest.mark.parametrize(
    ("size", "mib"), [("0B", 0), ("512KiB", 0.5), ("622.7MiB", 622.7), ("1.5GiB", 1536)]
)
def test_to_mib(size, mib):
    assert to_mib(size) == pytest.approx(mib)
