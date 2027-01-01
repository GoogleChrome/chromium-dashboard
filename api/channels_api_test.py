# Copyright 2020 Google Inc.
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

"""Tests for the channels_api module, verifying Chrome release channel data retrieval."""

from unittest import mock

import flask
import werkzeug.exceptions  # Flask HTTP stuff.

import testing_config  # Must be imported first
from api import channels_api
from framework import rediscache

test_app = flask.Flask(__name__)


class ChannelsAPITest(testing_config.CustomTestCase):
    """Tests for the Channels API."""

    def setUp(self):
        """Set up the test."""
        self.handler = channels_api.ChannelsAPI()
        self.request_path = '/api/v0/channels'

    @mock.patch('internals.fetchchannels.fetch_chrome_release_info')
    @mock.patch('internals.fetchchannels.get_omaha_data')
    def test_construct_chrome_channels_details(
        self, mock_get_omaha_data, mock_fetch_chrome_release_info
    ):
        """Test construct_chrome_channels_details."""
        win_data = {
            'os': 'win',
            'versions': [
                {
                    'branch_commit': 'c83a...',
                    'version': '81.0.4041.1',
                    'channel': 'canary_asan',
                },
                {
                    'branch_commit': '865b...',
                    'version': '81.0.4041.3',
                    'channel': 'canary',
                },
                {
                    'branch_commit': '223c...',
                    'version': '81.0.4040.5',
                    'channel': 'dev',
                },
                {
                    'branch_commit': '07a4...',
                    'version': '80.0.3987.66',
                    'channel': 'beta',
                },
                {
                    'branch_commit': '1624...',
                    'version': '79.0.3945.130',
                    'channel': 'stable',
                },
            ],
        }
        mock_get_omaha_data.return_value = [win_data, {'os': 'other OS...'}]
        mstone_data = {
            'earliest_beta': '2020-02-13T00:00:00',
            'mstone': 'fake milestone number',
        }

        def fcri(version):
            result = mstone_data.copy()
            return result

        mock_fetch_chrome_release_info.side_effect = fcri

        actual = channels_api.construct_chrome_channels_details()

        expected = {
            'canary_asan': {
                'version': 81,
                'earliest_beta': '2020-02-13T00:00:00',
                'mstone': 'fake milestone number',
            },
            'canary': {
                'version': 81,
                'earliest_beta': '2020-02-13T00:00:00',
                'mstone': 'fake milestone number',
            },
            'dev': {
                'version': 81,
                'earliest_beta': '2020-02-13T00:00:00',
                'mstone': 'fake milestone number',
            },
            'beta': {
                'version': 80,
                'earliest_beta': '2020-02-13T00:00:00',
                'mstone': 'fake milestone number',
            },
            'stable': {
                'version': 79,
                'earliest_beta': '2020-02-13T00:00:00',
                'mstone': 'fake milestone number',
            },
        }
        self.maxDiff = None
        self.assertEqual(expected, actual)

    @mock.patch('internals.fetchchannels.fetch_chrome_release_info')
    @mock.patch('internals.fetchchannels.get_omaha_data')
    def test_construct_chrome_channels_details__beta_promotion(
        self, mock_get_omaha_data, mock_fetch_chrome_release_info
    ):
        """Test construct_chrome_channels_details for beta promotion."""
        win_data = {
            'os': 'win',
            'versions': [
                {
                    'branch_commit': '223c...',
                    'version': '81.0.4040.5',
                    'channel': 'dev',
                },
                {
                    'branch_commit': '07a4...',
                    'version': '79.0.3987.66',
                    'channel': 'beta',
                },
                {
                    'branch_commit': '1624...',
                    'version': '79.0.3945.130',
                    'channel': 'stable',
                },
            ],
        }
        mock_get_omaha_data.return_value = [win_data, {'os': 'other OS...'}]
        mstone_data = {
            'earliest_beta': '2020-02-13T00:00:00',
            'mstone': 'fake milestone number',
        }

        def fcri(version):
            result = mstone_data.copy()
            return result

        mock_fetch_chrome_release_info.side_effect = fcri

        actual = channels_api.construct_chrome_channels_details()

        expected = {
            'beta': {
                'version': 80,
                'earliest_beta': '2020-02-13T00:00:00',
                'mstone': 'fake milestone number',
            },
            'stable': {
                'version': 79,
                'earliest_beta': '2020-02-13T00:00:00',
                'mstone': 'fake milestone number',
            },
            'dev': {
                'version': 81,
                'earliest_beta': '2020-02-13T00:00:00',
                'mstone': 'fake milestone number',
            },
        }
        self.maxDiff = None
        self.assertEqual(expected, actual)

    @mock.patch('internals.fetchchannels.fetch_chrome_release_info')
    @mock.patch('internals.fetchchannels.get_omaha_data')
    def test_construct_chrome_channels_details__dev_promotion(
        self, mock_get_omaha_data, mock_fetch_chrome_release_info
    ):
        """Test construct_chrome_channels_details for dev promotion."""
        win_data = {
            'os': 'win',
            'versions': [
                {
                    'branch_commit': '223c...',
                    'version': '80.0.4040.5',
                    'channel': 'dev',
                },
                {
                    'branch_commit': '07a4...',
                    'version': '80.0.3987.66',
                    'channel': 'beta',
                },
                {
                    'branch_commit': '1624...',
                    'version': '79.0.3945.130',
                    'channel': 'stable',
                },
            ],
        }
        mock_get_omaha_data.return_value = [win_data, {'os': 'other OS...'}]
        mstone_data = {
            'earliest_beta': '2020-02-13T00:00:00',
            'mstone': 'fake milestone number',
        }

        def fcri(version):
            result = mstone_data.copy()
            return result

        mock_fetch_chrome_release_info.side_effect = fcri

        actual = channels_api.construct_chrome_channels_details()

        expected = {
            'beta': {
                'version': 80,
                'earliest_beta': '2020-02-13T00:00:00',
                'mstone': 'fake milestone number',
            },
            'dev': {
                'version': 81,
                'earliest_beta': '2020-02-13T00:00:00',
                'mstone': 'fake milestone number',
            },
            'stable': {
                'version': 79,
                'earliest_beta': '2020-02-13T00:00:00',
                'mstone': 'fake milestone number',
            },
        }
        self.maxDiff = None
        self.assertEqual(expected, actual)

    @mock.patch('internals.fetchchannels.fetch_chrome_release_info')
    def test_construct_specified_milestones_details(
        self, mock_fetch_chrome_release_info
    ):
        """Test construct_specified_milestones_details."""
        mstone_data = {
            'earliest_beta': '2020-02-13T00:00:00',
            'mstone': 'fake milestone number',
        }

        def fcri(version):
            result = mstone_data.copy()
            return result

        mock_fetch_chrome_release_info.side_effect = fcri

        actual = channels_api.construct_specified_milestones_details(1, 4)

        expected = {
            1: {
                'earliest_beta': '2020-02-13T00:00:00',
                'mstone': 'fake milestone number',
            },
            2: {
                'earliest_beta': '2020-02-13T00:00:00',
                'mstone': 'fake milestone number',
            },
            3: {
                'earliest_beta': '2020-02-13T00:00:00',
                'mstone': 'fake milestone number',
            },
            4: {
                'earliest_beta': '2020-02-13T00:00:00',
                'mstone': 'fake milestone number',
            },
        }
        self.maxDiff = None
        self.assertEqual(expected, actual)

    def test_do_get__simple(self):
        """Test do_get with simple request."""
        with test_app.test_request_context(self.request_path):
            actual_response = self.handler.do_get()

        self.assertEqual(channels_api.TEST_CHANNEL_DATA, actual_response)

    def test_do_get__error(self):
        """Test do_get with error."""
        with test_app.test_request_context(
            self.request_path + '?start=2&end=1'
        ):
            with self.assertRaises(werkzeug.exceptions.BadRequest) as cm:
                self.handler.do_get()
            self.assertEqual(400, cm.exception.code)
            self.assertEqual(
                'start is greater than end',
                cm.exception.description,
            )

    def test_do_get__zero_milestone(self):
        """Test do_get rejects milestone zero, which does not exist."""
        for query in ('?start=0&end=0', '?start=0&end=5', '?start=5&end=0'):
            with test_app.test_request_context(self.request_path + query):
                with self.assertRaises(werkzeug.exceptions.BadRequest) as cm:
                    self.handler.do_get()
                self.assertEqual(400, cm.exception.code)
                self.assertEqual(
                    'milestone numbers must be greater than zero',
                    cm.exception.description,
                )

    @mock.patch('settings.UNIT_TEST_MODE', False)
    @mock.patch('api.channels_api.construct_specified_milestones_details')
    def test_do_get__start_and_end(self, mock_call):
        """Test do_get with start and end parameters."""
        expected = {
            1: '123',
        }
        mock_call.return_value = expected

        with test_app.test_request_context(
            self.request_path + '?start=1&end=2'
        ):
            actual_response = self.handler.do_get()

        self.assertEqual(expected, actual_response)

    def test_do_get__range_too_large(self):
        """Test do_get rejects milestone ranges wider than MAX_MILESTONE_RANGE."""
        too_wide = channels_api.MAX_MILESTONE_RANGE + 1
        with test_app.test_request_context(
            f'{self.request_path}?start=1&end={too_wide}'
        ):
            with self.assertRaises(werkzeug.exceptions.BadRequest) as cm:
                self.handler.do_get()
            self.assertEqual(400, cm.exception.code)
            self.assertIn('exceeds maximum', cm.exception.description)

    def test_do_get__range_at_limit(self):
        """Test do_get accepts a milestone range equal to MAX_MILESTONE_RANGE."""
        at_limit = channels_api.MAX_MILESTONE_RANGE
        with test_app.test_request_context(
            f'{self.request_path}?start=1&end={at_limit}'
        ):
            actual = self.handler.do_get()
        self.assertEqual(at_limit, len(actual))

    @mock.patch('internals.fetchchannels.fetch_chrome_release_info')
    def test_construct_specified_milestones_details__uses_batch_cache(
        self, mock_fetch
    ):
        """Cached milestones are read via get_multi; only misses are fetched."""
        rediscache.set('chromerelease|10', {'mstone': 10, 'cached': True})
        rediscache.set('chromerelease|12', {'mstone': 12, 'cached': True})
        mock_fetch.side_effect = lambda m: {'mstone': m, 'cached': False}

        actual = channels_api.construct_specified_milestones_details(10, 12)

        self.assertEqual(
            {
                10: {'mstone': 10, 'cached': True},
                11: {'mstone': 11, 'cached': False},
                12: {'mstone': 12, 'cached': True},
            },
            actual,
        )
        mock_fetch.assert_called_once_with(11)
