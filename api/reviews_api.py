# ruff: noqa: D205
# -*- coding: utf-8 -*-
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

"""API endpoints for managing review votes and gates for feature approvals."""

import logging
from datetime import datetime
from typing import Any

from chromestatus_openapi.models import (
    GetGateResponse,
    GetVotesResponse,
    PatchGateRequest,
    SuccessMessage,
)
from google.cloud import ndb
from google.cloud.ndb.tasklets import Future  # for type checking only

from api import converters
from framework import basehandlers, permissions
from framework.users import User
from framework.utils import chunk_list
from internals import approval_defs, core_enums, notifier_helpers, self_certify
from internals.core_models import FeatureEntry, Stage
from internals.review_models import Activity, Amendment, Gate, Vote


class VotesAPI(basehandlers.APIHandler):
    """Users may see the set of votes on a feature, and add their own,
    if allowed.
    """

    def do_get(self, **kwargs) -> dict[str, list[dict[str, Any]]]:
        """Return a list of all vote values for a given feature."""
        feature = self.get_specified_feature(**kwargs)
        gate_id = kwargs.get('gate_id', None)
        votes = Vote.get_votes(
            feature_id=feature.key.integer_id(), gate_id=gate_id
        )
        dicts = [converters.vote_value_to_json_dict(v) for v in votes]
        return GetVotesResponse.from_dict({'votes': dicts}).to_dict()

    def do_post(self, **kwargs) -> dict[str, str]:
        """Set a user's vote value for the specified feature and gate."""
        user: User = self.get_current_user(required=True)
        fe, gate = self.get_specified_feature_and_gate(**kwargs)
        feature_id = fe.key.integer_id()
        gate_id = gate.key.integer_id()
        new_state = self.get_int_param('state', validator=Vote.is_valid_state)

        existing_votes = Vote.get_votes(feature_id=feature_id, gate_id=gate_id)
        old_votes = [v for v in existing_votes if v.set_by == user.email()]
        old_state = old_votes[0].state if old_votes else Vote.NO_RESPONSE
        self.require_permissions(user, fe, gate, new_state)
        self.check_voting_rules(gate, new_state, existing_votes=existing_votes)

        old_gate_state = gate.state
        new_gate_state = approval_defs.set_vote(
            feature_id, None, new_state, user.email(), gate_id, gate=gate
        )
        fe.updated = datetime.now()
        fe.put()

        # Send any notifications necessary if the gate is newly approved.
        recently_approved = (
            old_gate_state not in Gate.APPROVED_STATES
            and new_gate_state in Gate.APPROVED_STATES
        )
        if recently_approved:
            stage = Stage.get_by_id(gate.stage_id)
            notifier_helpers.notify_approvals(fe, stage, gate)

        if new_state in (Vote.REVIEW_REQUESTED, Vote.NA_REQUESTED):
            old_assignees = gate.assignee_emails[:]
            approval_defs.auto_assign_reviewer(gate)
            new_assignees = gate.assignee_emails[:]
            if old_assignees != new_assignees:
                amendment = Amendment(
                    field_name='review_assignee',
                    old_value=', '.join(old_assignees),
                    new_value=', '.join(new_assignees),
                )
                activity = Activity(
                    log_type=Activity.USER_CHANGE,
                    feature_id=fe.key.integer_id(),
                    gate_id=gate_id,
                    author=user.email(),
                    amendments=[amendment],
                )
                activity.put()
                # Note: We don't notify assignee about autoassignment, because they
                # will get a notification of review state change anyway.

            notifier_helpers.notify_approvers_of_reviews(
                fe, gate, new_state, user.email()
            )
        else:
            notifier_helpers.notify_subscribers_of_vote_changes(
                fe, gate, user.email(), new_state, old_state
            )

        # Callers don't use the JSON response for this API call.
        return SuccessMessage(message='Done').to_dict()

    def require_permissions(self, user, feature, gate, new_state):
        """Abort the request if the user lacks permission to set this vote."""
        is_requesting_review = new_state in (
            Vote.REVIEW_REQUESTED,
            Vote.NA_REQUESTED,
        )
        is_approving = new_state in Gate.APPROVED_STATES
        is_editor = permissions.can_edit_feature(user, feature)
        approvers = approval_defs.get_approvers(gate.gate_type)
        is_approver = permissions.can_review_gate(
            user, feature, gate, approvers
        )

        if is_requesting_review and is_editor:
            return

        if (
            is_approving
            and is_editor
            and self_certify.is_eligible(gate, feature=feature)
        ):
            return

        if is_approver:
            return

        if is_requesting_review:
            self.abort(403, msg='User may not request a review')
        else:
            self.abort(403, msg='User is not an approver')

    def check_voting_rules(
        self,
        gate,
        new_state,
        existing_votes: list[Vote] | None = None,
    ):
        """Abort the request if the user casts a vote that we cannot accept."""
        if new_state == Vote.NA_VERIFIED:
            if existing_votes is not None:
                existing_na_votes = [
                    v
                    for v in existing_votes
                    if v.state in (Vote.NA_SELF, Vote.NA_VERIFIED)
                ]
            else:
                existing_na_votes = Vote.get_votes(
                    feature_id=gate.feature_id,
                    gate_id=gate.key.integer_id(),
                    states=[Vote.NA_SELF, Vote.NA_VERIFIED],
                )
            if not existing_na_votes:
                self.abort(
                    400,
                    msg='User may not verify when gate has no self-certifications',
                )


class GatesAPI(basehandlers.APIHandler):
    """Get gates for a feature."""

    def do_get(self, **kwargs) -> dict[str, Any]:
        """Return a list of all gates associated with the given feature."""
        fe: FeatureEntry = self.get_specified_feature(**kwargs)
        feature_id = fe.key.integer_id()
        gates: list[Gate] = Gate.query(Gate.feature_id == feature_id).fetch()

        dicts = [
            converters.gate_value_to_json_dict(g, feature=fe) for g in gates
        ]
        for g in dicts:
            approvers = approval_defs.get_approvers(g['gate_type'])
            g['possible_assignee_emails'] = approvers

        return GetGateResponse.from_dict(
            {
                'gates': dicts,
            }
        ).to_dict()

    # TODO(jrobbins): phase out do_post here because it should have been patch.
    def do_post(self, **kwargs) -> dict[str, str]:
        """Handle POST requests."""
        return self.do_patch(**kwargs)

    def do_patch(self, **kwargs) -> dict[str, str]:
        """Set the assignees for a gate."""
        user: User = self.get_current_user(required=True)
        fe, gate = self.get_specified_feature_and_gate(**kwargs)
        request = PatchGateRequest.from_dict(self.get_json_param_dict())
        changes: list[str] = []
        new_assignees = request.assignees
        new_answers = request.survey_answers

        self.require_permissions(user, fe, gate)

        if new_assignees is not None:
            self.validate_assignees(new_assignees, fe, gate)
            old_assignees = gate.assignee_emails
            gate.assignee_emails = new_assignees
            notifier_helpers.notify_assignees(
                fe, gate, user.email(), old_assignees, new_assignees
            )
            changes.append('assignees')

        if new_answers is not None:
            self_certify.update_survey_answers(gate, new_answers)
            # Note: these changes don't generate notifications or activities.
            changes.append('answers')

        if changes:
            gate.put()

        # Callers don't use the JSON response for this API call.
        message = 'Changed: %s' % (', '.join(changes) or None)
        return SuccessMessage(message=message).to_dict()

    def require_permissions(self, user, feature, gate):
        """Abort the request if the user lacks permission to set assignees."""
        is_editor = permissions.can_edit_feature(user, feature)
        approvers = approval_defs.get_approvers(gate.gate_type)
        is_approver = permissions.can_review_gate(
            user, feature, gate, approvers
        )

        if not is_editor and not is_approver:
            self.abort(403, msg='User lacks permission to assign reviews')

    def validate_assignees(self, assignees, fe, gate):
        """Each assignee must have permission to review."""
        approvers = approval_defs.get_approvers(gate.gate_type)
        for email in assignees:
            reviewer = User(email=email)
            is_approver = permissions.can_review_gate(
                reviewer, fe, gate, approvers
            )
            if not is_approver:
                self.abort(400, 'Assignee is not a reviewer')


class GatesBatchAPI(basehandlers.APIHandler):
    """Get the gates for several features in one request."""

    # Keeps the request line well under gunicorn's 4094-byte limit,
    # since feature IDs are 16 digits long.
    MAX_FEATURE_IDS = 100
    # Datastore integer IDs must be positive 64-bit integers.
    MAX_DATASTORE_ID = 2**63 - 1

    def get_feature_ids(self) -> list[int]:
        """Parse the comma-separated feature_ids query parameter."""
        if 'feature_ids' not in self.request.args:
            self.abort(400, msg='Missing parameter feature_ids')
        raw_ids = self.request.args['feature_ids']
        try:
            feature_ids = [
                int(fid) for fid in raw_ids.split(',') if fid.strip()
            ]
        except ValueError:
            self.abort(400, msg='feature_ids must be comma-separated integers')
        if any(not 1 <= fid <= self.MAX_DATASTORE_ID for fid in feature_ids):
            self.abort(400, msg='feature_ids must be positive 64-bit integers')
        # Remove duplicates while keeping the requested order.
        feature_ids = list(dict.fromkeys(feature_ids))
        if len(feature_ids) > self.MAX_FEATURE_IDS:
            self.abort(
                400,
                msg=f'At most {self.MAX_FEATURE_IDS} feature_ids are allowed',
            )
        return feature_ids

    def do_get(self, **kwargs) -> dict[str, Any]:
        """Return the gates of each requested feature that the user can view.

        Features that do not exist or that the user cannot view are skipped.
        Unlike GatesAPI, possible_assignee_emails is not computed (null).
        """
        feature_ids = self.get_feature_ids()
        user = self.get_current_user()
        features: list[FeatureEntry | None] = ndb.get_multi(
            [ndb.Key('FeatureEntry', fid) for fid in feature_ids]
        )
        viewable_features = [
            fe
            for fe in features
            if fe is not None and permissions.can_view_feature(user, fe)
        ]
        gate_futures = [
            Gate.query(Gate.feature_id == fe.key.integer_id()).fetch_async()
            for fe in viewable_features
        ]
        dicts = []
        for fe, gate_future in zip(viewable_features, gate_futures):
            for gate in gate_future.get_result():
                dicts.append(
                    converters.gate_value_to_json_dict(gate, feature=fe)
                )
        return GetGateResponse.from_dict({'gates': dicts}).to_dict()


class PendingGatesAPI(basehandlers.APIHandler):
    """API for fetching gates pending the current user's approval."""

    def get_stage_ids_of_gates_pending_my_approval(self) -> list[int] | Future:
        """Return a list of stage_id needing approval by current user."""
        user = self.get_current_user()
        if not user:
            return []

        approvable_gate_types = approval_defs.fields_approvable_by(user)
        if not approvable_gate_types:
            logging.info('User has no approvable_gate_types')
            return []
        query = Gate.query(
            Gate.state.IN(Gate.PENDING_STATES),
            Gate.gate_type.IN(approvable_gate_types),
        )
        future_stage_ids = query.fetch_async(projection=['stage_id'])
        return future_stage_ids

    def do_get(self, **kwargs):
        """Return a list of gates on features that have some active gates."""
        # 1. Get the feature IDs of any active gates.  Also, prefetch approvers.
        future_projections = self.get_stage_ids_of_gates_pending_my_approval()
        prefetched_approvers = {
            gate_type: approval_defs.get_approvers(gate_type)
            for gate_type in approval_defs.APPROVAL_FIELDS_BY_ID
        }
        if isinstance(future_projections, list):
            stage_ids = set(future_projections)
        else:
            projections = future_projections.get_result()
            stage_ids = set(proj.stage_id for proj in projections)
        if not stage_ids:
            return GetGateResponse.from_dict({'gates': []}).to_dict()

        # 2. Fetch all the gates on those stages.
        futures = []
        for chunk in chunk_list(list(stage_ids), 30):
            futures.append(Gate.query(Gate.stage_id.IN(chunk)).fetch_async())

        gates: list[Gate] = []
        for f in futures:
            gates.extend(f.get_result())

        # 3. Convert to dicts and add possible assignees.
        dicts = [converters.gate_value_to_json_dict(g) for g in gates]
        for g in dicts:
            g['possible_assignee_emails'] = prefetched_approvers.get(
                g['gate_type'], []
            )

        return GetGateResponse.from_dict({'gates': dicts}).to_dict()


class XfnGatesAPI(basehandlers.APIHandler):
    """API for managing cross-functional gates."""

    def do_get(self, **kwargs):
        """Reject unneeded GET requests without triggering Error Reporting."""
        self.abort(405, valid_methods=['POST'])

    def do_post(self, **kwargs) -> dict[str, str]:
        """Add a full set of cross-functional gates to a stage."""
        fe, stage = self.get_specified_feature_and_stage(**kwargs)
        feature_id = fe.key.integer_id()
        stage_id = stage.key.integer_id()

        user: User = self.get_current_user(required=True)
        is_editor = fe and permissions.can_edit_feature(user, fe)
        is_approver = approval_defs.fields_approvable_by(user)
        if not is_editor and not is_approver:
            self.abort(403, msg='User lacks permission to create gates')

        count = self.create_xfn_gates(feature_id, stage_id)
        return SuccessMessage(message=f'Created {count} gates').to_dict()

    def get_needed_gate_types(self) -> list[int]:
        """Return a list of gate types normally used to ship a new feature."""
        needed_gate_tuples = core_enums.STAGES_AND_GATES_BY_FEATURE_TYPE[
            core_enums.FEATURE_TYPE_INCUBATE_ID
        ]
        for stage_type, gate_types in needed_gate_tuples:
            if stage_type == core_enums.STAGE_BLINK_SHIPPING:
                return gate_types
        raise ValueError('Could not find expected list of gate types')

    def create_xfn_gates(self, feature_id, stage_id) -> int:
        """Create all new incubation gates on a PSA stage."""
        logging.info('Creating xfn gates')
        existing_gates = Gate.query(
            Gate.feature_id == feature_id, Gate.stage_id == stage_id
        ).fetch()
        existing_gate_types = set([eg.gate_type for eg in existing_gates])
        logging.info('Found existing: %r', existing_gate_types)
        new_gates = []
        for gate_type in self.get_needed_gate_types():
            if gate_type not in existing_gate_types:
                logging.info(f'Creating gate type {gate_type}')
                gate = Gate(
                    feature_id=feature_id,
                    stage_id=stage_id,
                    gate_type=gate_type,
                    state=Gate.PREPARING,
                )
                new_gates.append(gate)

        ndb.put_multi(new_gates)
        num_new = len(new_gates)
        logging.info(f'Created {num_new} gates')
        return num_new
