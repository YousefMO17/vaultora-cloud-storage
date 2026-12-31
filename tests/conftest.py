import pytest
from lab import Lab


@pytest.fixture(scope="module")
def lab():
    """Start one isolated stack per test module and always remove it."""
    stack = Lab()
    try:
        stack.up()
        yield stack
    finally:
        stack.destroy()
