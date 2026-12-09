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

# Import needed to reference a class within its own class method.
# https://stackoverflow.com/a/33533514
"""NDB models for feature review gates, votes, activities, and API owners."""

from __future__ import annotations

import collections
import datetime
import logging
from typing import Optional

from google.cloud import ndb  # type: ignore

from framework import cache_invalidation, rediscache
from internals.core_models import FeatureEntry


class OwnersFile(ndb.Model):
    """Describes the properties to store raw API_OWNERS content."""

    url = ndb.StringProperty(required=True)
    raw_content = ndb.TextProperty(required=True)
    created_on = ndb.DateTimeProperty(auto_now_add=True)

    def add_owner_file(self):
        """Add the owner file's content in ndb and delete all other entities."""
        # Delete all other entities.
        ndb.delete_multi(
            OwnersFile.query(OwnersFile.url == self.url).fetch(keys_only=True)
        )
        return self.put()

    @classmethod
    def get_raw_owner_file(cls, url) -> OwnersFile | None:
        """Retrieve raw the owner file's content, if it is created with an hour."""
        q = cls.query()
        q = q.filter(cls.url == url)
        owners_file_list = q.fetch(1)
        if not owners_file_list:
            logging.info(
                'API_OWNERS content does not exist for URL %s.' % (url)
            )
            return None

        return owners_file_list[0]

    def is_fresh(self) -> bool:
        """Check if it was created within the past hour."""
        an_hour_before = datetime.datetime.now() - datetime.timedelta(hours=1)
        return self.created_on > an_hour_before


class GateDef(ndb.Model):
    """Configuration for a review gate."""

    gate_type = ndb.IntegerProperty(required=True)
    approvers = ndb.StringProperty(repeated=True)
    rotation_url = ndb.StringProperty()

    # TODO(jrobbins): Use these and phase out approval_devs.ApprovalFieldDef.
    name = ndb.StringProperty()
    description = ndb.StringProperty()
    rule = ndb.StringProperty()
    team_name = ndb.StringProperty()
    slo_initial_response = ndb.IntegerProperty()

    @classmethod
    def get_gate_def(cls, gate_type: int) -> GateDef:
        """Load an existing GateDef and or create a new one."""
        query: ndb.Query = GateDef.query(GateDef.gate_type == gate_type)
        gate_defs = query.fetch(1)
        if gate_defs:
            gate_def = gate_defs[0]
        else:
            logging.info(f'Creating empty GateDef for {gate_type}')
            gate_def = GateDef(gate_type=gate_type)
            gate_def.put()

        return gate_def


class Vote(ndb.Model):
    """One approver's vote on what the state of a gate should be."""

    # Not used: PREPARING = 0
    NA = 1
    REVIEW_REQUESTED = 2
    REVIEW_STARTED = 3
    NEEDS_WORK = 4
    APPROVED = 5
    DENIED = 6
    NO_RESPONSE = 7
    INTERNAL_REVIEW = 8
    NA_REQUESTED = 9
    NA_SELF = 10
    NA_VERIFIED = 11
    VOTE_VALUES = {
        # Not used: PREPARING: 'preparing',
        NA: 'na',
        REVIEW_REQUESTED: 'review_requested',
        REVIEW_STARTED: 'review_started',
        NEEDS_WORK: 'needs_work',
        APPROVED: 'approved',
        DENIED: 'denied',
        NO_RESPONSE: 'no_response',
        INTERNAL_REVIEW: 'internal_review',
        NA_REQUESTED: 'na_requested',
        NA_SELF: 'na (self-certified)',
        NA_VERIFIED: 'na (verified)',
    }

    REQUESTING_STATES = [REVIEW_REQUESTED, NA_REQUESTED, NA_SELF]
    RESPONSE_STATES = [
        NA,
        APPROVED,
        DENIED,
        REVIEW_STARTED,
        NEEDS_WORK,
        INTERNAL_REVIEW,
        NA_SELF,
    ]

    feature_id = ndb.IntegerProperty(required=True)
    gate_id = ndb.IntegerProperty(required=True)
    gate_type = ndb.IntegerProperty()
    state = ndb.IntegerProperty(required=True)
    set_on = ndb.DateTimeProperty(required=True)
    set_by = ndb.StringProperty(required=True)

    @classmethod
    def get_votes(
        cls,
        feature_id: Optional[int] = None,
        gate_id: Optional[int] = None,
        states: Optional[list[int]] = None,
        set_by: Optional[str] = None,
        limit=None,
    ) -> list[Vote]:
        """Return the requested approvals."""
        query: ndb.Query = Vote.query().order(Vote.set_on)
        if feature_id is not None:
            query = query.filter(Vote.feature_id == feature_id)
        if gate_id is not None:
            query = query.filter(Vote.gate_id == gate_id)
        if states is not None:
            query = query.filter(Vote.state.IN(states))
        if set_by is not None:
            query = query.filter(Vote.set_by == set_by)
        logging.info('query is %r', query)
        # Query with STRONG consistency because ndb defaults to
        # EVENTUAL consistency and we run this query immediately after
        # saving the user's change that we want included in the query.
        votes: list[Vote] = query.fetch(limit, read_consistency=ndb.STRONG)
        logging.info('found %r Votes', len(votes))
        return votes

    @classmethod
    def is_valid_state(cls, new_state: int) -> bool:
        """Return true if new_state is valid."""
        return new_state in cls.VOTE_VALUES

    # Votes affect cached search results (e.g., sorting by review date),
    # but not the cached data for individual features.
    def _post_put_hook(self, future) -> None:
        """Invalidate cached search results that depend on votes."""
        if future.exception() is None:
            ndb.get_context().call_on_commit(
                FeatureEntry.invalidate_search_cache
            )

    @classmethod
    def _post_delete_hook(cls, key, future) -> None:
        """Invalidate cached search results that depend on votes."""
        if future.exception() is None:
            ndb.get_context().call_on_commit(
                FeatureEntry.invalidate_search_cache
            )

    # Note: set_vote() moved to approval_defs.py


class SurveyAnswers(ndb.Model):
    """Surveys allow for self-certification of some gates."""

    # Questions from the privacy team.
    is_language_polyfill = ndb.BooleanProperty(default=False)
    is_api_polyfill = ndb.BooleanProperty(default=False)
    is_same_origin_css = ndb.BooleanProperty(default=False)

    # Questions from the test team.
    covers_existence = ndb.BooleanProperty(default=False)
    covers_common_cases = ndb.BooleanProperty(default=False)
    covers_errors = ndb.BooleanProperty(default=False)
    covers_invalidation = ndb.BooleanProperty(default=False)
    covers_integration = ndb.BooleanProperty(default=False)

    # Questions from the adoption team.
    adoption_fields_up_to_date = ndb.BooleanProperty(default=False)
    adoption_style_aligned = ndb.BooleanProperty(default=False)
    adoption_lead_time = ndb.BooleanProperty(default=False)
    adoption_mdn_drafted = ndb.BooleanProperty(default=False)
    adoption_mwg_drafted = ndb.BooleanProperty(default=False)

    # Questions that are potentially useful to several teams.
    launch_or_contact = ndb.StringProperty()  # URL or email for more info.
    explanation = ndb.StringProperty()  # Explain why you chose those answers.


class Gate(ndb.Model):
    """Gates regulate the completion of a stage."""

    PREPARING = 0
    PENDING_STATES = [
        Vote.REVIEW_REQUESTED,
        Vote.REVIEW_STARTED,
        Vote.NEEDS_WORK,
        Vote.INTERNAL_REVIEW,
        Vote.NA_REQUESTED,
    ]
    REVIEW_STATES = [
        Vote.REVIEW_REQUESTED,
        Vote.REVIEW_STARTED,
        Vote.INTERNAL_REVIEW,
        Vote.NA_REQUESTED,
    ]
    FINAL_STATES = [
        Vote.NA,
        Vote.APPROVED,
        Vote.DENIED,
        Vote.NA_SELF,
        Vote.NA_VERIFIED,
    ]
    APPROVED_STATES = [Vote.NA, Vote.APPROVED, Vote.NA_SELF, Vote.NA_VERIFIED]

    feature_id = ndb.IntegerProperty(required=True)
    stage_id = ndb.IntegerProperty(required=True)
    gate_type = ndb.IntegerProperty(required=True)  # copy from field_id

    # Calculated from Vote states.  Can be one of Vote states or PREPARING.
    state = ndb.IntegerProperty(required=True)
    # The datetime of the first vote on this gate.
    requested_on = ndb.DateTimeProperty()
    # The first comment or vote on this gate from a reviewer after the request.
    responded_on = ndb.DateTimeProperty()
    # The time at which the gate first enters a final state.
    resolved_on = ndb.DateTimeProperty()
    # The time at which the gate most recently entered the NEEDS_WORK state.
    needs_work_started_on = ndb.DateTimeProperty()
    # The cumulative number of weekdays spent in the NEEDS_WORK state.
    # It can add up if the the review is sent back multiple times.
    needs_work_elapsed = ndb.IntegerProperty()

    assignee_emails = ndb.StringProperty(repeated=True)
    next_action = ndb.DateProperty()
    additional_review = ndb.BooleanProperty(default=False)

    survey_answers = ndb.StructuredProperty(SurveyAnswers)

    @classmethod
    def get_feature_gates(cls, feature_id: int) -> dict[int, list[Gate]]:
        """Return a dictionary of stages associated with a given feature."""
        gates: list[Gate] = Gate.query(Gate.feature_id == feature_id).fetch()
        gates_dict = collections.defaultdict(list)
        for gate in gates:
            gates_dict[gate.gate_type].append(gate)
        return gates_dict

    # Cache of each feature's Gate entities, used by the gates read APIs.
    # Only the raw entities are cached: anything derived from them that can
    # change independently (permissions, SLO days remaining, approvers,
    # self-certify eligibility) is still computed on every request. Every
    # put or delete of a Gate invalidates its feature's entry (see the hooks
    # below), and the TTL bounds staleness from any write/read race.
    FEATURE_GATES_CACHE_KEY = 'FeatureGates'
    FEATURE_GATES_CACHE_TTL = 60 * 60  # 1 hour, like search.SEARCH_CACHE_TTL.

    @classmethod
    def feature_gates_cache_key(cls, feature_id: int) -> str:
        """Return the cache key for one feature's list of gates."""
        return FeatureEntry.feature_cache_key(
            cls.FEATURE_GATES_CACHE_KEY, feature_id
        )

    @classmethod
    def invalidate_feature_gates_cache(cls, feature_id: int | None) -> None:
        """Invalidate one feature's cached list of gates.

        Inside a request, the deletion is deferred until the request ends.
        """
        if feature_id is not None:
            cache_invalidation.invalidate(
                keys=[cls.feature_gates_cache_key(feature_id)]
            )

    @classmethod
    def get_gates_for_feature(cls, feature_id: int) -> list[Gate]:
        """Return all gates of the given feature, using the cache if possible."""
        return cls.get_gates_for_features([feature_id])[feature_id]

    @classmethod
    def get_gates_for_features(
        cls, feature_ids: list[int]
    ) -> dict[int, list[Gate]]:
        """Return a dict of feature ID to that feature's gates.

        Cached lists are read in one round trip, and features that are not
        cached are queried concurrently and then cached.
        """
        if not feature_ids:
            return {}
        cache_keys = {
            fid: cls.feature_gates_cache_key(fid) for fid in feature_ids
        }
        cached = rediscache.get_multi(list(cache_keys.values())) or {}

        result: dict[int, list[Gate]] = {}
        futures = {}
        for fid, cache_key in cache_keys.items():
            gates = cached.get(cache_key)
            if gates is not None:
                result[fid] = gates
            else:
                futures[fid] = Gate.query(Gate.feature_id == fid).fetch_async()

        to_cache = {}
        for fid, future in futures.items():
            gates = future.get_result()
            result[fid] = gates
            to_cache[cache_keys[fid]] = gates
        if to_cache:
            rediscache.set_multi(to_cache, time=cls.FEATURE_GATES_CACHE_TTL)
        return result

    # Gates affect cached search results and release notes (e.g., enterprise
    # approvals), and each feature's cached list of gates, but not the cached
    # data for individual features.
    def _post_put_hook(self, future) -> None:
        """Invalidate cached data that depends on gates."""
        if future.exception() is None:
            feature_id = self.feature_id
            context = ndb.get_context()
            context.call_on_commit(FeatureEntry.invalidate_search_cache)
            context.call_on_commit(
                lambda: Gate.invalidate_feature_gates_cache(feature_id)
            )

    @classmethod
    def _pre_delete_hook(cls, key) -> None:
        """Invalidate the cached gates of the feature that owns this gate."""
        # The feature ID is only available before the gate is deleted.
        gate = key.get()
        feature_id = gate.feature_id if gate else None
        ndb.get_context().call_on_commit(
            lambda: Gate.invalidate_feature_gates_cache(feature_id)
        )

    @classmethod
    def _post_delete_hook(cls, key, future) -> None:
        """Invalidate cached search results that depend on gates."""
        if future.exception() is None:
            ndb.get_context().call_on_commit(
                FeatureEntry.invalidate_search_cache
            )


class Amendment(ndb.Model):
    """Activity log entries can record changes to fields."""

    field_name = ndb.StringProperty()  # from QUERIABLE_FIELDS
    old_value = ndb.TextProperty()
    new_value = ndb.TextProperty()


class Activity(ndb.Model):
    """An activity log entry (comment + amendments) on a gate or feature."""

    # Log types (stored in NDB as integer properties for backward compatibility).
    USER_CHANGE = 1
    MILESTONE_RESET = 2
    USER_COMMENT = 3
    SYSTEM_CHANGE = 4
    # Editorial bypass audit log types. Created when an editor bypasses or reverts
    # review/summary requirements, enabling clear audit trails in activity feeds
    # (`get_activities`). Stored as integers to maintain direct compatibility with
    # the existing `log_type` IntegerProperty without database schema migrations.
    BYPASS_APPLIED = 5
    BYPASS_REVERTED = 6

    feature_id = ndb.IntegerProperty(required=True)
    gate_id = (
        ndb.IntegerProperty()
    )  # The gate commented on, or general comment.
    log_type = ndb.IntegerProperty()
    created = ndb.DateTimeProperty(auto_now_add=True)
    author = ndb.StringProperty()
    content = ndb.TextProperty()
    deleted_by = ndb.StringProperty()

    amendments = ndb.StructuredProperty(Amendment, repeated=True)

    @classmethod
    def get_activities(
        cls,
        feature_id: int,
        gate_id: Optional[int] = None,
        comments_only: bool = False,
    ) -> list[Activity]:
        """Return all actitivies for a feature, or a specific gate."""
        query = Activity.query().order(Activity.created)
        query = query.filter(Activity.feature_id == feature_id)
        if gate_id:
            query = query.filter(Activity.gate_id == gate_id)
        acts = query.fetch(None)
        if comments_only:
            return [act for act in acts if act.content]
        return acts
