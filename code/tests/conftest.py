# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

import pytest

import main


@pytest.fixture(scope="session")
def result() -> main.Result:
    """The complete calculation, once for all tests."""
    return main.compute()
