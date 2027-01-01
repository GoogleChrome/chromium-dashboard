# -*- coding: utf-8 -*-
# Copyright 2021 Google Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License")
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Fetches and caches Chrome release channel versions and milestone schedules from external APIs."""

import datetime
import json
import logging
from enum import StrEnum
from typing import TypedDict

import flask
import requests

# Note: this file cannot import core_models because it would be circular.
import settings
from framework import rediscache

OMAHA_URL_TEMPLATE = (
    'https://versionhistory.googleapis.com'
    '/v1/chrome/platforms/win/channels/%s/versions/?pageSize=1'
)


class Channel(StrEnum):
    """Chrome release channel names."""

    STABLE = 'stable'
    BETA = 'beta'
    DEV = 'dev'
    CANARY = 'canary'


class ChannelVersionMapping(TypedDict):
    """Typed dictionary representing a channel version entry in Omaha data."""

    channel: Channel
    version: str


# Expected response for the "stable" channel looks like:
# {
#   "versions": [
#     {
#       "name": "chrome/platforms/win/channels/stable/versions/119.0.6045.160",
#       "version": "119.0.6045.160"
#     }
#   ],
#   "nextPageToken": "652474890"
# }
# We really only need the version string.


def get_channel_version(channel: Channel) -> str:
    """Return the version string that is live on the given channel."""
    if settings.UNIT_TEST_MODE or settings.PLAYWRIGHT_MODE:
        if channel == Channel.STABLE:
            return '147.0.7727.56'
        if channel == Channel.BETA:
            return '148.0.7778.5'
        if channel == Channel.DEV:
            return '149.0.7779.3'

    url = OMAHA_URL_TEMPLATE % channel
    logging.info('fetching %s' % url)
    result = requests.get(url, timeout=60)
    if result.status_code != 200:
        logging.info('Could not fetch channel info for %s', channel)
        return '0.0'
    channel_info = json.loads(result.content)
    logging.info('channel_info is %r', channel_info)
    version = channel_info['versions'][0]['version']
    return version


def get_omaha_data() -> list[dict[str, list[ChannelVersionMapping]]]:
    """Fetch and return the Omaha data, caching it in Redis.

    Returns:
        A list of dictionaries containing channel and version information.
    """
    omaha_data = rediscache.get('omaha_data')

    if omaha_data is None:
        win_versions: list[ChannelVersionMapping] = [
            {
                'channel': Channel.STABLE,
                'version': get_channel_version(Channel.STABLE),
            },
            {
                'channel': Channel.BETA,
                'version': get_channel_version(Channel.BETA),
            },
            {
                'channel': Channel.DEV,
                'version': get_channel_version(Channel.DEV),
            },
        ]
        omaha_info = [{'versions': win_versions}]
        omaha_data = json.dumps(omaha_info)
        rediscache.set('omaha_data', omaha_data, time=86400)  # cache for 24hrs.

    return json.loads(omaha_data)


def get_current_channel_milestone(
    channel: Channel = Channel.STABLE,
) -> int:
    """Return the milestone number that is current on the given channel."""
    cache_attr = f'current_{channel}_milestone'
    if flask.has_app_context() and hasattr(flask.g, cache_attr):
        return getattr(flask.g, cache_attr)

    omaha_data = get_omaha_data()
    version_str = next(
        (
            v['version']
            for v in omaha_data[0]['versions']
            if v['channel'] == channel
        ),
        '0.0',
    )
    milestone = int(version_str.split('.')[0])

    if flask.has_app_context():
        setattr(flask.g, cache_attr, milestone)

    return milestone


def get_current_stable_milestone() -> int:
    """Return the milestone number that is current on the stable channel."""
    return get_current_channel_milestone(Channel.STABLE)


def get_current_beta_milestone() -> int:
    """Return the milestone number that is current on the beta channel."""
    return get_current_channel_milestone(Channel.BETA)


SCHEDULE_CACHE_TIME = 60 * 60  # 1 hour
PAST_SCHEDULE_CACHE_TIME = 24 * 60 * 60  # 24 hours
PAST_MILESTONE_GRACE_DAYS = 60


def chrome_release_cache_key(version: int) -> str:
    """Return the Redis cache key for a Chrome milestone's release schedule."""
    return f'chromerelease|{version}'


def _schedule_cache_ttl(data: dict) -> int:
    """Cache long-shipped milestone schedules for 24 h; others for 1 h."""
    stable_date = data.get('stable_date')
    if isinstance(stable_date, str):
        try:
            shipped = datetime.datetime.fromisoformat(stable_date)
            if shipped.tzinfo is None:
                shipped = shipped.replace(tzinfo=datetime.timezone.utc)
            cutoff = datetime.datetime.now(
                datetime.timezone.utc
            ) - datetime.timedelta(days=PAST_MILESTONE_GRACE_DAYS)
            if shipped < cutoff:
                return PAST_SCHEDULE_CACHE_TIME
        except ValueError:
            pass
    return SCHEDULE_CACHE_TIME


def fetch_chrome_release_info(version):
    """Fetches release information for a specific Chrome version from Omaha."""
    key = chrome_release_cache_key(version)

    data = rediscache.get(key)
    if data is None:
        url = (
            'https://chromiumdash.appspot.com/fetch_milestone_schedule?'
            'mstone=%s' % version
        )
        result = requests.get(url, timeout=60)
        if result.status_code == 200:
            try:
                logging.info(
                    'result.content is:\n%s',
                    result.content[: settings.MAX_LOG_LINE],
                )
                result_json = json.loads(result.content)
                if 'mstones' in result_json:
                    data = result_json['mstones'][0]
                    if 'owners' in data:
                        del data['owners']
                    if 'feature_freeze' in data:
                        del data['feature_freeze']
                    if 'ldaps' in data:
                        del data['ldaps']
                    rediscache.set(key, data, time=_schedule_cache_ttl(data))
            except ValueError:
                pass  # Handled by next statement

        if not data:
            data = {
                'stable_date': None,
                'earliest_beta': None,
                'latest_beta': None,
                'mstone': version,
                'version': version,
            }
            # Note: we don't put placeholder data into redis.

    return data
