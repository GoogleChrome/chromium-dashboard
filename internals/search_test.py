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

"""Tests for the core search functionality and query parsing module."""

import testing_config  # isort: split

import datetime
from unittest import mock

from framework import rediscache
from internals import core_enums, notifier, search, search_queries
from internals.core_models import FeatureEntry, MilestoneSet, Stage
from internals.review_models import Gate, Vote
from internals.search_queries import Interval


class SearchRETest(testing_config.CustomTestCase):
    """Tests for search regular expressions."""

    # Note: User queries will always have a space appended before parsing.

    def test_empty_query(self):
        """An empty user query string should yield zero serach terms."""
        self.assertEqual([], search.TERM_RE.findall(''))
        self.assertEqual([], search.TERM_RE.findall('   '))

    def test_structured_query_terms(self):
        """We can parse operator terms."""
        self.assertEqual(
            [('', 'field', '=', 'value', '')],
            search.TERM_RE.findall('field=value '),
        )
        self.assertEqual(
            [('', 'field', '>', 'value', '')],
            search.TERM_RE.findall('field>value '),
        )
        self.assertEqual(
            [('', 'flag_name', '=', 'version', '')],
            search.TERM_RE.findall('flag_name=version '),
        )
        self.assertEqual(
            [('', 'flag_name', '=', 'enable-super-stuff', '')],
            search.TERM_RE.findall('flag_name=enable-super-stuff '),
        )
        self.assertEqual(
            [('', 'flag_name', '=', '"enable super stuff"', '')],
            search.TERM_RE.findall('flag_name="enable super stuff" '),
        )

    def test_structured_query_terms__complex(self):
        """We can parse complex operator terms."""
        self.assertEqual(
            [('-', 'field', '=', 'value', '')],
            search.TERM_RE.findall('-field=value '),
        )
        self.assertEqual(
            [('OR ', 'field', '>', 'value', '')],
            search.TERM_RE.findall('OR field>value '),
        )
        self.assertEqual(
            [('-', 'flag_name', '=', 'version', '')],
            search.TERM_RE.findall('-flag_name=version '),
        )
        self.assertEqual(
            [('OR ', 'flag_name', '=', 'enable-super-stuff', '')],
            search.TERM_RE.findall('OR flag_name=enable-super-stuff '),
        )

    def test_structured_query_terms__quick_or(self):
        """We can parse queries that use quick-OR syntax for multiple values."""
        self.assertEqual(
            [('', 'field', '=', 'value1,value2,value3', '')],
            search.TERM_RE.findall('field=value1,value2,value3 '),
        )
        self.assertEqual(
            [('', 'field', '=', '1,2,3', '')],
            search.TERM_RE.findall('field=1,2,3 '),
        )
        self.assertEqual(
            [('', 'field', '=', '"one","two","three"', '')],
            search.TERM_RE.findall('field="one","two","three" '),
        )
        self.assertEqual(
            [('', 'field', '=', '"enum one","enum two","enum three"', '')],
            search.TERM_RE.findall('field="enum one","enum two","enum three" '),
        )

    def test_structured_query_terms__interval(self):
        """We can parse queries that use interval syntax for paired inequalities."""
        self.assertEqual(
            [('', 'field', '=', '1..7', '')],
            search.TERM_RE.findall('field=1..7 '),
        )
        self.assertEqual(
            [('', 'field', '=', '2024-01-01..2024-04-01', '')],
            search.TERM_RE.findall('field=2024-01-01..2024-04-01 '),
        )
        self.assertEqual(
            [('', 'field', '=', '"one".."three"', '')],
            search.TERM_RE.findall('field="one".."three" '),
        )

    def test_text_terms(self):
        """We can parse text terms."""
        self.assertEqual(
            [('', '', '', '', 'hello')], search.TERM_RE.findall('hello ')
        )
        self.assertEqual(
            [('', '', '', '', '"hello there people"')],
            search.TERM_RE.findall('"hello there people" '),
        )
        self.assertEqual(
            [('', '', '', '', '"memory location $0x25"')],
            search.TERM_RE.findall('"memory location $0x25" '),
        )

    def test_text_terms__complex(self):
        """We can parse complex text terms."""
        self.assertEqual(
            [('-', '', '', '', 'hello')], search.TERM_RE.findall('-hello ')
        )
        self.assertEqual(
            [('-', '', '', '', '"hello there people"')],
            search.TERM_RE.findall('-"hello there people" '),
        )
        self.assertEqual(
            [('OR ', '', '', '', '"memory location $0x25"')],
            search.TERM_RE.findall('OR "memory location $0x25" '),
        )

    def test_malformed(self):
        """Malformed queries are treated like full text, junk ignored."""
        self.assertEqual([], search.TERM_RE.findall(':: = == := > >> >>> '))
        self.assertEqual(
            [('', '', '', '', 'word')], search.TERM_RE.findall('=word ')
        )
        self.assertEqual(
            [('', '', '', '', '1,2..3')],
            search.TERM_RE.findall('field=1,2..3 '),
        )
        self.assertEqual(
            [('', '', '', '', '1..2..3')],
            search.TERM_RE.findall('field=1..2..3 '),
        )


class SearchParsingTest(testing_config.CustomTestCase):
    """Tests for parsing search queries."""

    def test_parse_query_value__dates(self):
        """Tests parsing of query values that represent dates."""
        d = datetime.datetime
        context = search.QueryContext(
            now=d(2024, 5, 15), current_stable_milestone=0
        )  # noqa: E501
        self.assertEqual(
            d(2024, 5, 15), search.parse_query_value('now', context)
        )
        self.assertEqual(
            d(2024, 5, 13), search.parse_query_value('now-2d', context)
        )  # noqa: E501
        self.assertEqual(
            d(2024, 5, 18), search.parse_query_value('now+3d', context)
        )  # noqa: E501
        self.assertEqual(
            d(2024, 4, 10), search.parse_query_value('now-5w', context)
        )  # noqa: E501
        self.assertEqual(
            d(2024, 6, 5), search.parse_query_value('now+3w', context)
        )
        self.assertEqual(
            'now+1000000000d',
            search.parse_query_value('now+1000000000d', context),
            'Overflow should fall back to a string.',
        )
        self.assertEqual(
            d(2023, 7, 8), search.parse_query_value('2023-07-08', context)
        )  # noqa: E501
        self.assertEqual(
            d(2023, 7, 8), search.parse_query_value('2023-7-8', context)
        )  # noqa: E501

        # And some cases that shouldn't parse:
        self.assertEqual('nows', search.parse_query_value('nows', context))
        self.assertEqual(
            'now-2days', search.parse_query_value('now-2days', context)
        )  # noqa: E501
        self.assertEqual(
            'now + 2d', search.parse_query_value('now + 2d', context)
        )
        self.assertEqual(
            'now-5weeks', search.parse_query_value('now-5weeks', context)
        )  # noqa: E501
        self.assertEqual(
            '2023-13-8', search.parse_query_value('2023-13-8', context)
        )  # noqa: E501
        self.assertEqual(
            '2023/07/08', search.parse_query_value('2023/07/08', context)
        )  # noqa: E501

    def test_parse_query_value__milestones(self):
        """Tests parsing of query values that represent milestones."""
        context = search.QueryContext(
            now=datetime.datetime(1, 1, 1), current_stable_milestone=123
        )
        self.assertEqual(
            123, search.parse_query_value('current_stable', context)
        )
        self.assertEqual(
            122, search.parse_query_value('current_stable-1', context)
        )
        self.assertEqual(
            128, search.parse_query_value('current_stable+5', context)
        )

        # And some cases that shouldn't parse:
        self.assertEqual(
            'current_stable_m',
            search.parse_query_value('current_stable_m', context),
        )
        self.assertEqual(
            'current_stable+2m',
            search.parse_query_value('current_stable+2m', context),  # noqa: E501
        )

    def test_parse_query_value__intervals(self):
        """Tests parsing interval values."""
        context = search.QueryContext(
            now=datetime.datetime(2024, 5, 15), current_stable_milestone=0
        )
        self.assertEqual(
            [Interval(1, 5)], search.parse_query_value_list('1..5', context)
        )  # noqa: E501
        self.assertEqual(
            [
                Interval(
                    datetime.datetime(2023, 1, 1), datetime.datetime(2024, 1, 1)
                )
            ],
            search.parse_query_value_list('2023-01-01..2024-01-01', context),
        )
        # This parses, but it's excluded by the regex and isn't converted into an efficient query.  # noqa: E501
        self.assertEqual(
            [1, Interval(2, 3)],
            search.parse_query_value_list('1,2..3', context),
        )

        self.assertEqual(
            ['1..2..3'],
            search.parse_query_value_list('1..2..3', context),
            "Don't get confused by funny syntax",
        )


class SearchFunctionsTest(testing_config.CustomTestCase):
    """Tests for search execution functions."""

    def setUp(self):
        """Set up test data for search execution tests."""
        self.featureentry_1 = FeatureEntry(
            created=datetime.datetime(2024, 4, 4),
            name='feature 1',
            summary='sum',
            category=1,
            web_dev_views=1,
            impl_status_chrome=3,
        )
        self.featureentry_1.owner_emails = ['owner@example.com']
        self.featureentry_1.editor_emails = ['editor@example.com']
        self.featureentry_1.cc_emailss = ['cc@example.com']
        self.featureentry_1.put()

        self.featureentry_1_shipping_stage = Stage(
            feature_id=self.featureentry_1.key.id(),
            stage_type=core_enums.STAGE_BLINK_SHIPPING,
            milestones=MilestoneSet(desktop_first=123),
        )
        self.featureentry_1_shipping_stage.put()
        self.featureentry_1.active_stage_id = (
            self.featureentry_1_shipping_stage.key.id()
        )  # noqa: E501
        self.featureentry_1.put()

        self.featureentry_2 = FeatureEntry(
            created=datetime.datetime(2024, 3, 4),
            name='feature 2',
            summary='sum',
            category=2,
            web_dev_views=1,
            impl_status_chrome=3,
            accurate_as_of=datetime.datetime(2024, 5, 23),
        )
        self.featureentry_2.owner_emails = ['owner@example.com']
        self.featureentry_2.put()
        notifier.FeatureStar.set_star(
            'starrer@example.com', self.featureentry_1.key.integer_id()
        )
        self.featureentry_3 = FeatureEntry(
            created=datetime.datetime(2024, 2, 4),
            name='feature 3',
            summary='sum',
            category=3,
            web_dev_views=1,
            impl_status_chrome=3,
            unlisted=True,
        )
        self.featureentry_3.owner_emails = ['owner@example.com']
        self.featureentry_3.put()
        self.featureentry_4 = FeatureEntry(
            created=datetime.datetime(2024, 1, 4),
            name='feature 4',
            summary='sum',
            category=4,
            web_dev_views=1,
            impl_status_chrome=4,
            feature_type=core_enums.FEATURE_TYPE_ENTERPRISE_ID,
        )
        self.featureentry_4.owner_emails = ['owner@example.com']
        self.featureentry_4.put()

    def tearDown(self):
        """Tear down test data."""
        notifier.FeatureStar.set_star(
            'starrer@example.com',
            self.featureentry_1.key.integer_id(),
            starred=False,
        )

    @mock.patch('internals.approval_defs.fields_approvable_by')
    def test_process_pending_approval_me_query__none(self, mock_approvable_by):
        """Nothing is pending."""
        testing_config.sign_in('oner@example.com', 111)
        now = datetime.datetime.now()  # noqa: F841
        mock_approvable_by.return_value = set([1, 2, 3])

        future = search.process_pending_approval_me_query()
        feature_ids = search._resolve_promise_to_id_list(future)

        self.assertEqual(0, len(feature_ids))

    @mock.patch('internals.approval_defs.fields_approvable_by')
    def test_process_pending_approval_me_query__some__nonapprover(
        self, mock_approvable_by
    ):
        """It's not a pending approval for you."""
        testing_config.sign_in('visitor@example.com', 111)
        now = datetime.datetime.now()
        mock_approvable_by.return_value = set()
        Gate(
            feature_id=self.featureentry_1.key.integer_id(),
            stage_id=1,
            gate_type=1,
            state=Vote.REVIEW_REQUESTED,
            requested_on=now,
        ).put()

        future = search.process_pending_approval_me_query()
        feature_ids = search._resolve_promise_to_id_list(future)

        self.assertEqual(0, len(feature_ids))

    @mock.patch('internals.approval_defs.fields_approvable_by')
    def test_process_pending_approval_me_query__some__approver(
        self, mock_approvable_by
    ):
        """We can return a list of features pending approval."""
        testing_config.sign_in('owner@example.com', 111)
        time_1 = datetime.datetime.now() - datetime.timedelta(days=4)
        time_2 = datetime.datetime.now()
        mock_approvable_by.return_value = set([1, 2, 3])
        Gate(
            feature_id=self.featureentry_2.key.integer_id(),
            stage_id=1,
            gate_type=1,
            state=Vote.REVIEW_REQUESTED,
            requested_on=time_1,
        ).put()
        Gate(
            feature_id=self.featureentry_1.key.integer_id(),
            stage_id=1,
            gate_type=1,
            state=Vote.REVIEW_REQUESTED,
            requested_on=time_2,
        ).put()

        future = search.process_pending_approval_me_query()
        feature_ids = search._resolve_promise_to_id_list(future)
        self.assertEqual(2, len(feature_ids))
        # Results are not sorted.
        self.assertCountEqual(
            [
                self.featureentry_2.key.integer_id(),
                self.featureentry_1.key.integer_id(),
            ],
            feature_ids,
        )

    @mock.patch('internals.approval_defs.fields_approvable_by')
    def test_process_pending_approval_me_query__mixed__approver(
        self, mock_approvable_by
    ):
        """We can find gates that are pending approval."""
        testing_config.sign_in('owner@example.com', 111)
        time_1 = datetime.datetime.now() - datetime.timedelta(days=4)
        time_2 = datetime.datetime.now()
        mock_approvable_by.return_value = set([1, 2, 3])
        Gate(
            feature_id=self.featureentry_2.key.integer_id(),
            stage_id=1,
            gate_type=1,
            state=Vote.REVIEW_REQUESTED,
            requested_on=time_1,
        ).put()
        Gate(
            feature_id=self.featureentry_1.key.integer_id(),
            stage_id=1,
            gate_type=1,
            state=Vote.APPROVED,
            requested_on=time_2,
        ).put()

        future = search.process_pending_approval_me_query()
        feature_ids = search._resolve_promise_to_id_list(future)
        self.assertEqual(1, len(feature_ids))
        # Results are not sorted.
        self.assertEqual([self.featureentry_2.key.integer_id()], feature_ids)

    def test_process_starred_me_query__anon(self):
        """Anon always has an empty list of starred features."""
        testing_config.sign_out()
        actual = search.process_starred_me_query()
        self.assertEqual(actual, [])

    def test_process_starred_me_query__none(self):
        """We can return a list of features starred by the user."""
        testing_config.sign_in('visitor@example.com', 111)
        actual = search.process_starred_me_query()
        self.assertEqual(actual, [])

    def test_process_starred_me_query__some(self):
        """We can return a list of features starred by the user."""
        testing_config.sign_in('starrer@example.com', 111)
        actual = search.process_starred_me_query()
        self.assertEqual(len(actual), 1)
        self.assertEqual(actual[0], self.featureentry_1.key.integer_id())

    @mock.patch('internals.approval_defs.fields_approvable_by')
    def test_process_recent_reviews_query__none(self, mock_approvable_by):
        """Nothing has been reviewed recently."""
        mock_approvable_by.return_value = set({1, 2, 3})

        future = search.process_recent_reviews_query()
        feature_ids = search._resolve_promise_to_id_list(future)

        self.assertEqual(0, len(feature_ids))

    @mock.patch('internals.approval_defs.fields_approvable_by')
    def test_process_recent_reviews_query__some(self, mock_approvable_by):
        """Some features have been reviewed recently."""
        mock_approvable_by.return_value = set({1, 2, 3})
        time_1 = datetime.datetime.now() - datetime.timedelta(days=4)
        time_2 = datetime.datetime.now()
        time_3 = datetime.datetime.now() - datetime.timedelta(days=100)
        fe_1_id = self.featureentry_1.key.integer_id()
        fe_2_id = self.featureentry_2.key.integer_id()
        gate_1 = Gate(
            feature_id=fe_1_id,
            stage_id=1,
            gate_type=1,
            state=Vote.NA,
            requested_on=time_2,
        )
        gate_1.put()
        vote_1_1 = Vote(
            feature_id=fe_1_id,
            gate_id=gate_1.key.integer_id(),
            state=Vote.NA,
            set_on=time_2,
            set_by='reviewer@example.com',
        )
        vote_1_1.put()
        gate_2 = Gate(
            feature_id=fe_2_id,
            stage_id=1,
            gate_type=1,
            state=Vote.APPROVED,
            requested_on=time_1,
        )
        gate_2.put()
        vote_2_1 = Vote(
            feature_id=fe_2_id,
            gate_id=gate_2.key.integer_id(),
            state=Vote.APPROVED,
            set_on=time_1,
            set_by='reviewer@example.com',
        )
        vote_2_1.put()
        vote_2_2 = Vote(
            feature_id=fe_2_id,
            gate_id=gate_2.key.integer_id(),
            state=Vote.APPROVED,
            set_on=time_3,
            set_by='old@example.com',
        )
        vote_2_2.put()

        future = search.process_recent_reviews_query()
        feature_ids = search._resolve_promise_to_id_list(future)

        # Note: vote_2_2 does not contribute to the list because it is too old.
        self.assertEqual([fe_1_id, fe_2_id], feature_ids)

    def test_sort_by_total_order__empty(self):
        """Sorting an empty list works."""
        feature_ids = set()
        total_order_ids = []
        actual = search._sort_by_total_order(feature_ids, total_order_ids)
        self.assertEqual([], actual)

        total_order_ids = [10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
        actual = search._sort_by_total_order(feature_ids, total_order_ids)
        self.assertEqual([], actual)

    def test_sort_by_total_order__normal(self):
        """We can sort the results according to the total order."""
        feature_ids = {10, 1, 9, 4}
        total_order_ids = [10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
        actual = search._sort_by_total_order(feature_ids, total_order_ids)
        self.assertEqual([10, 9, 4, 1], actual)

    def test_sort_by_total_order__unordered_at_end(self):
        """If the results include features not present in the total order,
        they are put at the end of the list in ID order.
        """  # noqa: D205
        feature_ids = {999, 10, 998, 1, 9, 997, 4}
        total_order_ids = [10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
        actual = search._sort_by_total_order(feature_ids, total_order_ids)
        self.assertEqual([10, 9, 4, 1, 997, 998, 999], actual)

    def test_sort_by_total_order__multiple_items(self):
        """If the sort order is done via join, the total_order could have
        multiple copies of the same feature IDs.  We use the earliest.
        """  # noqa: D205
        feature_ids = {10, 1, 9, 4}
        total_order_ids = [
            10,
            9,
            8,
            7,
            9,
            6,
            10,
            5,
            8,
            4,
            7,
            3,
            9,
            6,
            2,
            1,
            1,
            4,
        ]
        actual = search._sort_by_total_order(feature_ids, total_order_ids)
        self.assertEqual([10, 9, 4, 1], actual)

    def test_make_cache_key(self):
        """We can make a search cache key."""
        self.assertEqual(
            (
                'FeatureSearch||sort_spec=None|show_unlisted=True|'
                'show_deleted=False|show_enterprise=False|'
                'start=0|num=100|name_only=True|user=no_access'
            ),
            search.make_cache_key('', None, True, False, False, 0, 100, True),
        )
        self.assertEqual(
            (
                'FeatureSearch|canvas|sort_spec=created.when|show_unlisted=False|'
                'show_deleted=True|show_enterprise=True|'
                'start=1|num=20|name_only=False|user=no_access'
            ),
            search.make_cache_key(
                'canvas', 'created.when', False, True, True, 1, 20, False
            ),
        )

    def test_is_cacheable(self):
        """We can make a search cache key."""
        self.assertTrue(search.is_cacheable('', True))
        self.assertTrue(search.is_cacheable('canvas', True))
        self.assertTrue(search.is_cacheable('feature_type=4', True))

        self.assertFalse(search.is_cacheable('starred-by:me', True))
        self.assertFalse(search.is_cacheable('owner:me', True))
        self.assertFalse(search.is_cacheable('pending-approval-by:me', True))
        self.assertFalse(search.is_cacheable('pending-review-by:me', True))
        self.assertFalse(search.is_cacheable('awaiting-review-by:me', True))
        self.assertFalse(search.is_cacheable('is:recently-reviewed', True))
        self.assertFalse(search.is_cacheable('created.when<now', True))
        self.assertFalse(search.is_cacheable('shipping>current_stable', True))
        self.assertFalse(search.is_cacheable('canvas', False))

    @mock.patch('internals.search.process_pending_approval_me_query')
    @mock.patch('internals.search.process_pending_review_me_query')
    @mock.patch('internals.search.process_starred_me_query')
    @mock.patch('internals.search_queries.handle_me_query_async')
    @mock.patch('internals.search.process_recent_reviews_query')
    def test_process_query__predefined(
        self,
        mock_recent,
        mock_own_me,
        mock_star_me,
        mock_pend_rev_me,
        mock_pend_me,
    ):  # noqa: E501
        """We can match predefined queries."""
        mock_recent.return_value = [self.featureentry_1.key.integer_id()]
        mock_own_me.return_value = [self.featureentry_2.key.integer_id()]
        mock_star_me.return_value = [self.featureentry_1.key.integer_id()]
        mock_pend_me.return_value = [self.featureentry_2.key.integer_id()]
        mock_pend_rev_me.return_value = [self.featureentry_2.key.integer_id()]

        actual_pending, tc = search.process_query('pending-approval-by:me')
        self.assertEqual(actual_pending[0]['name'], 'feature 2')

        actual_pending_rev, tc = search.process_query('pending-review-by:me')
        self.assertEqual(actual_pending_rev[0]['name'], 'feature 2')

        actual_star_me, tc = search.process_query('starred-by:me')
        self.assertEqual(actual_star_me[0]['name'], 'feature 1')

        actual_own_me, tc = search.process_query('owner:me')
        self.assertEqual(actual_own_me[0]['name'], 'feature 2')

        actual_recent, tc = search.process_query('is:recently-reviewed')
        self.assertEqual(actual_recent[0]['name'], 'feature 1')

    @mock.patch('internals.search.process_pending_approval_me_query')
    @mock.patch('internals.search.process_pending_review_me_query')
    @mock.patch('internals.search.process_starred_me_query')
    @mock.patch('internals.search_queries.handle_me_query_async')
    @mock.patch('internals.search.process_recent_reviews_query')
    def test_process_query__negated_predefined(
        self,
        mock_recent,
        mock_own_me,
        mock_star_me,
        mock_pend_rev_me,
        mock_pend_me,
    ):  # noqa: E501
        """We can match predefined queries."""
        mock_recent.return_value = [self.featureentry_1.key.integer_id()]
        mock_own_me.return_value = [self.featureentry_2.key.integer_id()]
        mock_star_me.return_value = [self.featureentry_1.key.integer_id()]
        mock_pend_me.return_value = [self.featureentry_2.key.integer_id()]
        mock_pend_rev_me.return_value = [self.featureentry_2.key.integer_id()]

        actual_pending, tc = search.process_query('-pending-approval-by:me')
        self.assertEqual(actual_pending[0]['name'], 'feature 1')

        actual_pending_rev, tc = search.process_query('-pending-review-by:me')
        self.assertEqual(actual_pending_rev[0]['name'], 'feature 1')

        actual_star_me, tc = search.process_query('-starred-by:me')
        self.assertEqual(actual_star_me[0]['name'], 'feature 2')

        actual_own_me, tc = search.process_query('-owner:me')
        self.assertEqual(actual_own_me[0]['name'], 'feature 1')

        actual_recent, tc = search.process_query('-is:recently-reviewed')
        self.assertEqual(actual_recent[0]['name'], 'feature 2')

    def test_process_query__single_field(self):
        """We can run single-field queries."""
        actual, tc = search.process_query('')
        self.assertEqual(2, len(actual))
        self.assertCountEqual(
            [f['name'] for f in actual], ['feature 1', 'feature 2']
        )

        actual, tc = search.process_query('category="Web Components"')
        self.assertEqual(1, len(actual))
        self.assertEqual(actual[0]['name'], 'feature 1')

        actual, tc = search.process_query('category=Miscellaneous')
        self.assertEqual(1, len(actual))
        self.assertEqual(actual[0]['name'], 'feature 2')

        actual, tc = search.process_query('category="Miscellaneous"')
        self.assertEqual(1, len(actual))
        self.assertEqual(actual[0]['name'], 'feature 2')

        actual, tc = search.process_query('name="feature 2"')
        self.assertEqual(1, len(actual))
        self.assertEqual(actual[0]['name'], 'feature 2')

        actual, tc = search.process_query(
            'browsers.webdev.view="Strongly positive"'
        )  # noqa: E501
        self.assertEqual(2, len(actual))
        self.assertCountEqual(
            [f['name'] for f in actual], ['feature 1', 'feature 2']
        )

        actual, tc = search.process_query(
            'accurate_as_of=now-3d',
            context=search.QueryContext(
                now=datetime.datetime(2024, 5, 26), current_stable_milestone=0
            ),
        )
        self.assertEqual(1, len(actual))
        self.assertCountEqual([f['name'] for f in actual], ['feature 2'])

    def test_process_query__milestones(self):
        """We can find milestones."""
        actual, tc = search.process_query(
            'browsers.chrome.desktop=current_stable+2',
            context=search.QueryContext(
                now=datetime.datetime(1, 1, 1), current_stable_milestone=121
            ),
        )
        self.assertCountEqual([f['name'] for f in actual], ['feature 1'])

    def test_process_query__confidential_filtering(self):
        """total_count does not leak confidential features."""
        confidential_feature = FeatureEntry(
            created=datetime.datetime(2024, 4, 4),
            name='confidential feature',
            summary='super secret thing',
            category=1,
            confidential=True,
            owner_emails=['owner@example.com'],
        )
        confidential_feature.put()

        # Search by keyword that only matches the confidential feature
        # Sign in as a regular user with no access to the confidential feature
        testing_config.sign_in('regular@example.com', 123456)
        actual, total_count = search.process_query(
            'name="confidential feature"'
        )

        self.assertEqual(len(actual), 0)
        self.assertEqual(total_count, 0)

        # Sign in as the owner
        testing_config.sign_in('owner@example.com', 123456)
        actual, total_count = search.process_query(
            'name="confidential feature"'
        )

        self.assertEqual(len(actual), 1)
        self.assertEqual(total_count, 1)

    def test_process_query__interval(self):
        """We can run interval queries."""
        self.featureentry_3.unlisted = (
            False  # Increase the set of possible results.  # noqa: E501
        )
        self.featureentry_3.put()
        actual, tc = search.process_query('created.when=2024-02-02..2024-04-01')
        self.assertCountEqual(
            [f['name'] for f in actual], ['feature 2', 'feature 3']
        )  # noqa: E501

    def test_process_query__show_deleted_unlisted(self):
        """We can run queries without deleted/unlisted features."""
        actual, tc = search.process_query('', show_deleted=True)
        self.assertEqual(2, len(actual))
        self.assertCountEqual(
            [f['name'] for f in actual], ['feature 1', 'feature 2']
        )

        actual, tc = search.process_query('', show_unlisted=True)
        self.assertEqual(3, len(actual))
        self.assertCountEqual(
            [f['name'] for f in actual], ['feature 1', 'feature 2', 'feature 3']
        )

        actual, tc = search.process_query(
            '', show_unlisted=True, show_deleted=True
        )
        self.assertEqual(3, len(actual))
        self.assertCountEqual(
            [f['name'] for f in actual], ['feature 1', 'feature 2', 'feature 3']
        )

        actual, tc = search.process_query(
            'category="Web Components" category=Security', show_unlisted=True
        )
        self.assertEqual([], actual)

        actual, tc = search.process_query(
            'category="Web Components" OR category=Security', show_unlisted=True
        )
        self.assertEqual(2, len(actual))
        self.assertCountEqual(
            [f['name'] for f in actual], ['feature 1', 'feature 3']
        )

        actual, tc = search.process_query(
            'category="Web Components" OR category=Security', show_deleted=True
        )
        self.assertEqual(1, len(actual))
        self.assertCountEqual([f['name'] for f in actual], ['feature 1'])

    def test_process_query__show_enterprise(self):
        """We can run queries without or without enterprise features."""
        actual, tc = search.process_query('')
        self.assertEqual(2, len(actual))
        self.assertCountEqual(
            [f['name'] for f in actual], ['feature 1', 'feature 2']
        )

        actual, tc = search.process_query('', show_enterprise=True)
        self.assertEqual(3, len(actual))
        self.assertCountEqual(
            [f['name'] for f in actual], ['feature 1', 'feature 2', 'feature 4']
        )

    def test_process_query__negated_single_field(self):
        """We can run single-field queries."""
        actual, tc = search.process_query('-category="Web Components"')
        self.assertEqual(1, len(actual))
        self.assertEqual(actual[0]['name'], 'feature 2')

        actual, tc = search.process_query('-category=Miscellaneous')
        self.assertEqual(1, len(actual))
        self.assertEqual(actual[0]['name'], 'feature 1')

        actual, tc = search.process_query('-category="Miscellaneous"')
        self.assertEqual(1, len(actual))
        self.assertEqual(actual[0]['name'], 'feature 1')

        actual, tc = search.process_query('-name="feature 2"')
        self.assertEqual(1, len(actual))
        self.assertEqual(actual[0]['name'], 'feature 1')

        actual, tc = search.process_query(
            '-browsers.webdev.view="Strongly positive"'
        )  # noqa: E501
        self.assertEqual(0, len(actual))

    def test_process_query__multiple_fields(self):
        """We can run multi-field queries."""
        actual, tc = search.process_query(
            'category="Web Components" category=Miscellaneous'
        )
        self.assertEqual([], actual)

        actual, tc = search.process_query(
            'category="Web Components" OR category=Miscellaneous'
        )
        self.assertEqual(2, len(actual))
        self.assertCountEqual(
            [f['name'] for f in actual], ['feature 1', 'feature 2']
        )

        actual, tc = search.process_query(
            'category="Web Components" -category=Miscellaneous'
        )
        self.assertEqual(1, len(actual))
        self.assertEqual(actual[0]['name'], 'feature 1')

        actual, tc = search.process_query(
            'browsers.webdev.view="Strongly positive" -category=Miscellaneous'
        )
        self.assertEqual(1, len(actual))
        self.assertEqual(actual[0]['name'], 'feature 1')

        actual, tc = search.process_query(
            'browsers.webdev.view="Strongly positive" '
            '-category=Miscellaneous OR category=Miscellaneous'
        )
        self.assertEqual(2, len(actual))
        self.assertCountEqual(
            [f['name'] for f in actual], ['feature 1', 'feature 2']
        )

        actual, tc = search.process_query(
            'browsers.webdev.view="Strongly positive" -category=Miscellaneous '
            'OR category="Web Components" -category=Miscellaneous'
        )
        self.assertEqual(1, len(actual))
        self.assertEqual(actual[0]['name'], 'feature 1')

    @mock.patch('internals.search.fetch_all_feature_ids_set')
    def test_process_query__empty_query_optimization(self, mock_fetch_all):
        """We do not fetch all feature IDs when the user query is empty."""
        actual, tc = search.process_query('')
        mock_fetch_all.assert_not_called()

        # Conversely, if a query consists only of a negation term, it must fetch
        # all IDs initially so it has a complete set to subtract the matches from.
        mock_fetch_all.reset_mock()
        mock_fetch_all.return_value = set(
            [
                self.featureentry_1.key.integer_id(),
                self.featureentry_2.key.integer_id(),
                self.featureentry_3.key.integer_id(),
                self.featureentry_4.key.integer_id(),
            ]
        )
        actual, tc = search.process_query('-owner:me')
        mock_fetch_all.assert_called_once()

    @mock.patch('logging.warning')
    def test_process_query__bad(self, mock_warn):
        """Query terms that are not valid, give warnings."""
        self.assertEqual(search.process_query('any:thing e=lse'), ([], 0))
        self.assertEqual(2, len(mock_warn.mock_calls))

    def test_process_query__base_ids_cached_and_reused(self):
        """The scope and sort-order ID lists are cached and reused."""
        first = search.process_query('')

        self.assertCountEqual(
            [
                self.featureentry_1.key.integer_id(),
                self.featureentry_2.key.integer_id(),
            ],
            rediscache.get(
                search.BASE_IDS_CACHE_KEY
                + '|scope=deleted_unlisted_enterprise=false'
            ),
        )
        self.assertEqual(
            4,
            len(
                rediscache.get(
                    search.BASE_IDS_CACHE_KEY + '|order=-created.when'
                )
            ),
        )

        with (
            mock.patch.object(
                search,
                'process_exclude_deleted_unlisted_enterprise_query',
                wraps=search.process_exclude_deleted_unlisted_enterprise_query,
            ) as mock_scope_query,
            mock.patch.object(
                search_queries,
                'total_order_query_async',
                wraps=search_queries.total_order_query_async,
            ) as mock_order_query,
        ):
            second = search.process_query('')
            sorted_by_name = search.process_query('', sort_spec='name')

        self.assertEqual(first, second)
        mock_scope_query.assert_not_called()
        # Only the new sort spec needed a query.
        mock_order_query.assert_called_once_with('name')
        self.assertEqual(
            ['feature 1', 'feature 2'], [f['name'] for f in sorted_by_name[0]]
        )

    def test_process_query__base_ids_flushed_on_feature_write(self):
        """Writing a FeatureEntry clears the cached ID lists."""
        actual, total_count = search.process_query('')
        self.assertEqual(2, total_count)

        new_feature = FeatureEntry(
            name='feature 5', summary='sum', category=1, impl_status_chrome=3
        )
        new_feature.put()

        actual, total_count = search.process_query('')
        self.assertEqual(3, total_count)
        # The default sort is newest first, so the new feature leads.
        self.assertEqual('feature 5', actual[0]['name'])

    def test_process_query__show_flags_use_separate_scope_caches(self):
        """Each combination of show_* flags is cached separately."""

        def names(**kwargs):
            return [f['name'] for f in search.process_query('', **kwargs)[0]]

        # The second pass is served from the cache.
        for _ in range(2):
            self.assertEqual(['feature 1', 'feature 2'], names())
            self.assertEqual(
                ['feature 1', 'feature 2', 'feature 3'],
                names(show_unlisted=True),
            )
            self.assertEqual(
                ['feature 1', 'feature 2', 'feature 4'],
                names(show_enterprise=True),
            )

    def test_process_query__joined_sort_not_cached(self):
        """Sorts on joined models are recomputed every time."""
        search.process_query('', sort_spec='gate.requested_on')
        self.assertIsNone(
            rediscache.get(
                search.BASE_IDS_CACHE_KEY + '|order=gate.requested_on'
            )
        )

    def test_process_query__confidential_ids_not_cached(self):
        """Confidential IDs are always queried, even with stale cached lists."""
        scope_name = 'scope=deleted_unlisted_enterprise=false'
        testing_config.sign_in('regular@example.com', 123456)
        actual, total_count = search.process_query('')
        self.assertEqual(2, total_count)
        self.assertIsNone(
            rediscache.get(search.BASE_IDS_CACHE_KEY + '|confidential')
        )
        stale_scope_ids = rediscache.get(
            search.BASE_IDS_CACHE_KEY + '|' + scope_name
        )
        self.assertIn(self.featureentry_1.key.integer_id(), stale_scope_ids)

        # Make feature 1 confidential, then put the pre-write scope list back,
        # as if the flush had been missed or raced with a cache fill.
        self.featureentry_1.confidential = True
        self.featureentry_1.put()
        search._set_cached_base_ids(scope_name, stale_scope_ids)

        # A user who cannot view it does not see it or count it.
        actual, total_count = search.process_query('')
        self.assertEqual(1, total_count)
        self.assertEqual(['feature 2'], [f['name'] for f in actual])

        # The owner still does.
        testing_config.sign_in('owner@example.com', 123456)
        actual, total_count = search.process_query('')
        self.assertEqual(2, total_count)

    def test_process_query__sort_cache_key_ignores_case(self):
        """Capitalization variants of a sort share one cached order list."""
        lower = search.process_query('', sort_spec='-created.when')
        mixed = search.process_query('', sort_spec='-Created.When')
        upper = search.process_query('', sort_spec='-CREATED.WHEN')

        self.assertEqual(lower, mixed)
        self.assertEqual(lower, upper)
        self.assertIsNotNone(
            rediscache.get(search.BASE_IDS_CACHE_KEY + '|order=-created.when')
        )
        order_keys = rediscache.redis_client.keys(
            rediscache.add_gae_prefix(search.BASE_IDS_CACHE_KEY + '|order=*')
        )
        self.assertEqual(1, len(order_keys))

    def test_process_query__base_ids_cache_ttl(self):
        """Cached ID lists expire after BASE_IDS_CACHE_TTL."""
        search.process_query('')
        cache_key = rediscache.add_gae_prefix(
            search.BASE_IDS_CACHE_KEY + '|order=-created.when'
        )
        ttl = rediscache.redis_client.ttl(cache_key)
        self.assertTrue(0 < ttl <= search.BASE_IDS_CACHE_TTL)
        self.assertEqual(30 * 60, search.BASE_IDS_CACHE_TTL)

    def test_fetch_all_feature_ids_set__cached(self):
        """All feature IDs are cached and refreshed after a feature write."""
        expected = {
            self.featureentry_1.key.integer_id(),
            self.featureentry_2.key.integer_id(),
            self.featureentry_3.key.integer_id(),
            self.featureentry_4.key.integer_id(),
        }
        self.assertEqual(expected, search.fetch_all_feature_ids_set())

        with mock.patch.object(
            FeatureEntry, 'query', wraps=FeatureEntry.query
        ) as mock_query:
            result = search.fetch_all_feature_ids_set()
        mock_query.assert_not_called()
        self.assertEqual(expected, result)
        # Callers may modify the returned set without changing the cache.
        result.clear()
        self.assertEqual(expected, search.fetch_all_feature_ids_set())

        new_feature = FeatureEntry(name='feature 5', summary='sum', category=1)
        new_feature.put()
        self.assertEqual(
            expected | {new_feature.key.integer_id()},
            search.fetch_all_feature_ids_set(),
        )
