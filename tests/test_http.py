"""Tests for fries.osm.http."""

import re

import requests_mock

from fries.osm.http import PROJECT_URL, new_session, user_agent

USER_AGENT_SHAPE = re.compile(r"^fries/\S+ \(\+" + re.escape(PROJECT_URL) + r"\)$")


def test_user_agent_names_app_version_and_project_page():
    assert USER_AGENT_SHAPE.match(user_agent())


def test_user_agent_version_comes_from_package_metadata():
    from importlib.metadata import version

    assert user_agent() == f"fries/{version('fries')} (+{PROJECT_URL})"


def test_session_sends_the_user_agent_on_every_request():
    with requests_mock.Mocker() as mocker:
        mocker.get("https://example.test/")
        new_session().get("https://example.test/")
    assert mocker.last_request.headers["User-Agent"] == user_agent()
