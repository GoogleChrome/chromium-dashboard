# Copyright 2022 Google Inc.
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

"""Tests for the FeatureEntry stage helper functions."""

from unittest import mock

import requests

import testing_config  # Must be imported before the module under test.
from internals import core_enums, stage_helpers
from internals.core_models import FeatureEntry, MilestoneSet, Stage


class StageHelpersTest(testing_config.CustomTestCase):
    """Tests for stage helper functions."""

    def setUp(self):
        """Set up test data."""
        self.feature_entry_1 = FeatureEntry(
            id=1,
            name='fe one',
            summary='summary',
            category=1,
            impl_status_chrome=1,
            feature_type=1,
            standard_maturity=1,
            web_dev_views=1,
        )
        self.feature_entry_1.put()
        stage_types = [
            core_enums.STAGE_DEP_PLAN,
            core_enums.STAGE_DEP_DEV_TRIAL,
            core_enums.STAGE_DEP_DEPRECATION_TRIAL,
            core_enums.STAGE_DEP_SHIPPING,
            core_enums.STAGE_DEP_REMOVE_CODE,
        ]
        self.feature_id = self.feature_entry_1.key.integer_id()
        self.feature_type = self.feature_entry_1.feature_type
        for stage_type in stage_types:
            stage = Stage(feature_id=self.feature_id, stage_type=stage_type)
            stage.put()

    def test_get_feature_stages(self):
        """A dictionary with stages relevant to the feature should be present."""
        stage_dict = stage_helpers.get_feature_stages(self.feature_id)
        list_stages = stage_dict.items()
        expected_stage_types = {410, 430, 450, 460, 470}
        # Extension stage type was not created, so it should not appear.
        self.assertIsNone(stage_dict.get(451, None))
        self.assertEqual(len(list_stages), 5)
        for stage_type, stages_list in stage_dict.items():
            self.assertTrue(stage_type in expected_stage_types)
            self.assertEqual(stages_list[0].stage_type, stage_type)
            expected_stage_types.remove(stage_type)

    def test_create_feature_stage(self):
        """A dictionary with stages relevant to the feature should be present."""
        stage_dict = stage_helpers.get_feature_stages(self.feature_id)
        list_stages = stage_dict.items()
        expected_stage_types = {410, 430, 450, 460, 470}
        self.assertEqual(len(list_stages), 5)
        for stage_type, stages_list in stage_dict.items():
            self.assertTrue(stage_type in expected_stage_types)
            self.assertEqual(stages_list[0].stage_type, stage_type)
            expected_stage_types.remove(stage_type)

        stage_helpers.create_feature_stage(
            self.feature_id, self.feature_type, core_enums.STAGE_ENT_ROLLOUT
        )
        stage_helpers.create_feature_stage(
            self.feature_id, self.feature_type, core_enums.STAGE_ENT_SHIPPED
        )
        stage_dict = stage_helpers.get_feature_stages(self.feature_id)
        list_stages = stage_dict.items()
        expected_stage_types = {410, 430, 450, 460, 470, 1061, 1070}
        self.assertEqual(len(list_stages), 7)
        for stage_type, stages_list in stage_dict.items():
            self.assertTrue(stage_type in expected_stage_types)
            self.assertEqual(stages_list[0].stage_type, stage_type)
            expected_stage_types.remove(stage_type)


class StageHelpers_Milestones_Test(testing_config.CustomTestCase):
    """Tests for milestone-specific stage helper functions."""

    def setUp(self):
        """Sets up test data for milestone-specific stage helper tests."""
        self.stage_1_1 = Stage(feature_id=11111, milestones=MilestoneSet())
        self.stage_2_1 = Stage(
            feature_id=22222, milestones=MilestoneSet(desktop_first=123)
        )
        self.stage_2_2 = Stage(
            feature_id=22222,
            milestones=MilestoneSet(desktop_first=121, android_first=120),
        )
        self.stage_2_3 = Stage(feature_id=22222)

    def test_look_up_year__historic(self):
        """We can look up the year in which a milestone shippped."""
        self.assertEqual(2009, stage_helpers.look_up_year(0))
        self.assertEqual(2009, stage_helpers.look_up_year(1))
        self.assertEqual(2009, stage_helpers.look_up_year(3))
        self.assertEqual(2010, stage_helpers.look_up_year(4))
        self.assertEqual(2024, stage_helpers.look_up_year(131))
        self.assertEqual(2024, stage_helpers.look_up_year(132))

    @mock.patch('internals.fetchchannels.fetch_chrome_release_info')
    def test_look_up_year__chromiumdash(self, mock_fetch):
        """We can retrieve the year in which a milestone will ship."""
        mock_fetch.return_value = {'final_beta': '2025-08-20T00:00:00'}
        self.assertEqual(2025, stage_helpers.look_up_year(140))
        mock_fetch.assert_called_once_with(140)

    @mock.patch('internals.fetchchannels.fetch_chrome_release_info')
    def test_look_up_year__missing_or_invalid_date(self, mock_fetch):
        """An incomplete schedule cannot tell us the shipping year."""
        for info in (
            None,
            {},
            {'mstone': 140},
            {'final_beta': None},
            {'final_beta': 'bad'},
        ):
            with self.subTest(info=info):
                mock_fetch.return_value = info
                self.assertIsNone(stage_helpers.look_up_year(140))

    @mock.patch('requests.get', side_effect=requests.Timeout)
    def test_look_up_year__timeout(self, mock_get):
        """A Chromium Dash timeout leaves the shipping year unknown."""
        self.assertIsNone(stage_helpers.look_up_year(140))

    def test_find_earliest_milestone__no_stages(self):
        """An empty list of stages has no earliest milestone."""
        actual = stage_helpers.find_earliest_milestone([])
        self.assertEqual(None, actual)

    def test_find_earliest_milestone__no_milestones(self):
        """A stage with no milestones has no earliest milestone."""
        actual = stage_helpers.find_earliest_milestone([self.stage_1_1])
        self.assertEqual(None, actual)

    def test_find_earliest_milestone__single_stage(self):
        """We find the earliest milestone in a stage."""
        actual = stage_helpers.find_earliest_milestone([self.stage_2_1])
        self.assertEqual(123, actual)

    def test_find_earliest_milestone__multi_stage(self):
        """We find the earliest milestone in a list of stages."""
        actual = stage_helpers.find_earliest_milestone(
            [self.stage_2_1, self.stage_2_2, self.stage_2_3]
        )
        self.assertEqual(120, actual)
