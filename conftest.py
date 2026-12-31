"""pytest set-up. The guard comes first, before any project import."""

import testguard  # noqa: I001 - must stay first

import pytest


def pytest_configure(config):
    # Not at import: pytest is still working out where the tests are then.
    testguard.move_in()


@pytest.hookimpl(wrapper=True)
def pytest_pyfunc_call(pyfuncitem):
    """Several test files are also plain scripts, whose tests report failure by
    returning False. pytest would count that as a pass."""
    test = pyfuncitem.obj

    def checked(*args, **kwargs):
        assert test(*args, **kwargs) is not False, 'the test returned False'

    pyfuncitem.obj = checked
    try:
        return (yield)
    finally:
        pyfuncitem.obj = test
