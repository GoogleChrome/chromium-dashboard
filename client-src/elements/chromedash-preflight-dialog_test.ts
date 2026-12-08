/**
 * Copyright 2026 Google LLC
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

import {assert, fixture} from '@open-wc/testing';
import {html} from 'lit';
import sinon from 'sinon';
import '@shoelace-style/shoelace/dist/components/dialog/dialog.js';
import '@shoelace-style/shoelace/dist/components/input/input.js';
import '@shoelace-style/shoelace/dist/components/select/select.js';
import '@shoelace-style/shoelace/dist/components/option/option.js';
import {SlInput, SlSelect} from '@shoelace-style/shoelace';
import {
  ChromeStatusClient,
  Feature,
  StageDict,
  User,
} from '../js-src/cs-client.js';
import {PROGRESS_VOTE_STATE, VOTE_OPTIONS} from './form-field-enums.js';
import {GateDict} from './chromedash-gate-chip.js';
import {
  ChromedashPreflightDialog,
  findOtherGates,
  findPendingGates,
  openPreflightDialog,
  somePendingPrereqs,
} from './chromedash-preflight-dialog.js';
import {
  Action,
  Process,
  ProcessStage,
  ProgressItem,
} from './chromedash-gate-column.js';

describe('preflight functions', () => {
  describe('somePendingPrereqs', () => {
    const action: Action = {
      name: 'Draft Intent to Ship email',
      url: '/intent',
      prerequisites: ['Explainer', 'Spec link'],
    };

    it('returns false when all prerequisites are VERIFIED or NA', () => {
      const progress = {
        Explainer: {
          state: PROGRESS_VOTE_STATE.VERIFIED,
          set_on: '2026-09-23T00:00:00',
          set_by: 'ChromeStatus',
        },
        'Spec link': {
          state: PROGRESS_VOTE_STATE.NA,
          set_on: '2026-09-23T00:00:00',
          set_by: 'reviewer@example.com',
        },
      };
      assert.isFalse(somePendingPrereqs(action, progress));
    });

    it('returns true when a prerequisite is NEEDS_WORK or READY_FOR_REVIEW', () => {
      const progressNeedsWork = {
        Explainer: {
          state: PROGRESS_VOTE_STATE.VERIFIED,
          set_on: '2026-09-23T00:00:00',
          set_by: 'ChromeStatus',
        },
        'Spec link': {
          state: PROGRESS_VOTE_STATE.NEEDS_WORK,
          feedback: 'Broken link',
          set_on: '2026-09-23T00:00:00',
          set_by: 'reviewer@example.com',
        },
      };
      assert.isTrue(somePendingPrereqs(action, progressNeedsWork));

      const progressReadyForReview = {
        Explainer: {
          state: PROGRESS_VOTE_STATE.READY_FOR_REVIEW,
          set_on: '2026-09-23T00:00:00',
          set_by: 'reviewer@example.com',
        },
        'Spec link': {
          state: PROGRESS_VOTE_STATE.VERIFIED,
          set_on: '2026-09-23T00:00:00',
          set_by: 'ChromeStatus',
        },
      };
      assert.isTrue(somePendingPrereqs(action, progressReadyForReview));
    });

    it('returns true when a prerequisite is missing from progress', () => {
      const progress = {
        Explainer: {
          state: PROGRESS_VOTE_STATE.VERIFIED,
          set_on: '2026-09-23T00:00:00',
          set_by: 'ChromeStatus',
        },
      };
      assert.isTrue(somePendingPrereqs(action, progress));
    });
  });

  describe('findOtherGates', () => {
    const stage = {id: 123} as StageDict;

    it('handles stages without gates', () => {
      const actual = findOtherGates([], stage);
      assert.deepEqual([], actual);
    });

    it('ignores gates on other stages', () => {
      const offTopicGate = {
        team_name: 'Enterprise',
        state: VOTE_OPTIONS.NEEDS_WORK[0],
        stage_id: stage.id + 1,
      } as GateDict;
      const actual = findOtherGates([offTopicGate], stage);
      assert.deepEqual([], actual);
    });

    it('finds other gates (excluding API Owners and Data Quality) and sorts them', () => {
      const enterpriseGate = {
        team_name: 'Enterprise',
        state: VOTE_OPTIONS.NEEDS_WORK[0],
        stage_id: stage.id,
      } as GateDict;
      const privacyGate = {
        team_name: 'Privacy',
        state: VOTE_OPTIONS.APPROVED[0],
        stage_id: stage.id,
      } as GateDict;
      const apiGate = {
        team_name: 'API Owners',
        state: VOTE_OPTIONS.NEEDS_WORK[0],
        stage_id: stage.id,
      } as GateDict;
      const dqGate = {
        team_name: 'Data Quality',
        state: VOTE_OPTIONS.NEEDS_WORK[0],
        stage_id: stage.id,
      } as GateDict;
      const actual = findOtherGates(
        [enterpriseGate, apiGate, dqGate, privacyGate],
        stage
      );
      const expected = [privacyGate, enterpriseGate];
      assert.deepEqual(expected, actual);
    });
  });

  describe('findPendingGates', () => {
    const stage = {id: 123} as StageDict;

    it('handles stages without gates', () => {
      const actual = findPendingGates([], stage);
      const expected = [];
      assert.deepEqual(expected, actual);
    });

    it('ignores gates on other stages', () => {
      const offTopicGate = {
        team_name: 'Enterprise',
        state: VOTE_OPTIONS.NEEDS_WORK[0],
        stage_id: stage.id + 1,
      } as GateDict;
      const actual = findPendingGates([offTopicGate], stage);
      const expected = [];
      assert.deepEqual(expected, actual);
    });

    it('finds pending gates (other than API Owners) and sorts them', () => {
      const enterpriseGate = {
        team_name: 'Enterprise',
        state: VOTE_OPTIONS.NEEDS_WORK[0],
        stage_id: stage.id,
      } as GateDict;
      const privacyGate = {
        team_name: 'Privacy',
        state: VOTE_OPTIONS.NEEDS_WORK[0],
        stage_id: stage.id,
      } as GateDict;
      const approvedSecurityGate = {
        team_name: 'WP Security',
        state: VOTE_OPTIONS.APPROVED[0],
        stage_id: stage.id,
      } as GateDict;
      const apiGate = {
        team_name: 'API Owners',
        state: VOTE_OPTIONS.NEEDS_WORK[0],
        stage_id: stage.id,
      } as GateDict;
      const actual = findPendingGates(
        [enterpriseGate, apiGate, approvedSecurityGate, privacyGate],
        stage
      );
      const expected = [privacyGate, enterpriseGate];
      assert.deepEqual(expected, actual);
    });
  });

  describe('ChromedashPreflightDialog', () => {
    const feature = {
      id: 123456,
      stages: [
        {id: 10, stage_type: 110, intent_stage: 1},
        {id: 20, stage_type: 120, intent_stage: 2},
      ],
    } as unknown as Feature;

    const process = {
      name: 'New feature incubation',
      stages: [
        {
          name: 'Start incubating',
          stage_type: 110,
          progress_items: [
            {name: 'Motivation', field: 'motivation'},
            {name: 'Explainer', field: 'explainer_links'},
            {name: 'Tracking bug URL', field: 'bug_url'},
          ],
        },
        {
          name: 'Start prototyping',
          stage_type: 120,
          progress_items: [
            {name: 'Spec link', field: 'spec_link'},
            {name: 'Draft API spec'},
          ],
        },
        {
          name: 'Evaluate readiness to ship',
          stage_type: 140,
          progress_items: [{name: 'Doc links', field: 'doc_links'}],
        },
      ],
    } as unknown as Process;

    const action = {
      name: 'Draft Intent to Ship email',
      url: '/feature/123456/gate/99/intent',
      prerequisites: [
        'Motivation',
        'Explainer',
        'Tracking bug URL',
        'Spec link',
        'Draft API spec',
      ],
    } as Action;

    const feStage = {id: 20, stage_type: 120} as StageDict;

    const baseUser: User = {
      id: 1,
      can_create_feature: true,
      can_edit_all: false,
      can_review_release_notes: false,
      can_comment: true,
      is_admin: false,
      email: 'user@example.com',
      is_site_editor: false,
      approvable_gate_types: [],
      editable_features: [123456],
    };

    it('renders 4-column tables per stage with rows and Other gates table below', async () => {
      const component = await fixture<ChromedashPreflightDialog>(
        html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
      );
      const progress = {
        Motivation: {
          state: PROGRESS_VOTE_STATE.VERIFIED,
          set_on: '2026-09-23T00:00:00',
          set_by: 'ChromeStatus',
        },
        'Spec link': {
          state: PROGRESS_VOTE_STATE.VERIFIED,
          set_on: '2026-09-23T00:00:00',
          set_by: 'ChromeStatus',
        },
      };
      const privacyGate = {
        id: 501,
        team_name: 'Privacy',
        state: VOTE_OPTIONS.NEEDS_WORK[0],
        stage_id: feStage.id,
      } as GateDict;

      component.openWithContext(
        baseUser,
        feature,
        progress,
        process,
        action,
        feStage,
        [privacyGate],
        () => {},
        true
      );
      await component.updateComplete;

      const headers = Array.from(
        component.shadowRoot!.querySelectorAll('h3')
      ).map(h => h.textContent?.trim());
      // "Evaluate readiness to ship" has no matching prerequisites, so it is omitted.
      assert.deepEqual(headers, [
        'Start incubating',
        'Start prototyping',
        'Other gates',
      ]);

      const tables = component.shadowRoot!.querySelectorAll('table.data-table');
      assert.equal(tables.length, 3);

      // Table 0: Start incubating (Motivation=Approved, Explainer=Pending, Tracking bug URL=Pending)
      const stage1StatusRows = tables[0].querySelectorAll(
        'tbody > tr:first-child'
      );
      assert.equal(stage1StatusRows.length, 3);
      for (const valRow of tables[0].querySelectorAll('tr.feature-values')) {
        assert.equal(getComputedStyle(valRow).display, 'none');
      }

      const row0Cells = stage1StatusRows[0].querySelectorAll('td');
      assert.equal(row0Cells.length, 4);
      assert.isNotNull(
        row0Cells[0].querySelector(
          'details > summary[aria-label="Toggle details for Motivation"]'
        )
      );
      assert.equal(row0Cells[1].textContent?.trim(), 'Verified');
      assert.isNotNull(row0Cells[1].querySelector('.status.verified'));
      assert.equal(row0Cells[2].textContent?.trim(), 'Motivation');
      assert.equal(
        row0Cells[3].querySelector('a')?.getAttribute('href'),
        '/guide/stage/123456/10#id_motivation'
      );

      const row1Cells = stage1StatusRows[1].querySelectorAll('td');
      assert.isNotNull(
        row1Cells[0].querySelector(
          'details > summary[aria-label="Toggle details for Explainer"]'
        )
      );
      assert.equal(row1Cells[1].textContent?.trim(), 'Not started');
      assert.isNotNull(row1Cells[1].querySelector('.status.not_started'));
      assert.equal(row1Cells[2].textContent?.trim(), 'Explainer');
      assert.equal(
        row1Cells[3].querySelector('a')?.getAttribute('href'),
        '/guide/stage/123456/10#id_explainer_links'
      );

      const row2Cells = stage1StatusRows[2].querySelectorAll('td');
      assert.isNotNull(
        row2Cells[0].querySelector(
          'details > summary[aria-label="Toggle details for Tracking bug URL"]'
        )
      );
      assert.equal(row2Cells[1].textContent?.trim(), 'Not started');
      assert.equal(row2Cells[2].textContent?.trim(), 'Tracking bug URL');
      assert.equal(
        row2Cells[3].querySelector('a')?.getAttribute('href'),
        '/guide/stage/123456/metadata#id_bug_url'
      );

      // Table 1: Start prototyping (Spec link=Verified with edit link, Draft API spec=Pending with no edit link)
      const stage2StatusRows = tables[1].querySelectorAll(
        'tbody > tr:first-child'
      );
      assert.equal(stage2StatusRows.length, 2);
      assert.equal(
        stage2StatusRows[0].querySelectorAll('td')[1].textContent?.trim(),
        'Verified'
      );
      assert.equal(
        stage2StatusRows[0].querySelectorAll('td')[2].textContent?.trim(),
        'Spec link'
      );
      assert.equal(
        stage2StatusRows[0]
          .querySelectorAll('td')[3]
          .querySelector('a')
          ?.getAttribute('href'),
        '/guide/stage/123456/20#id_spec_link'
      );
      assert.isNull(
        stage2StatusRows[1].querySelectorAll('td')[3].querySelector('a')
      );

      // Table 2: Other gates
      const gateRows = tables[2].querySelectorAll('tr');
      assert.equal(gateRows.length, 1);
      const gateCells = gateRows[0].querySelectorAll('td');
      assert.equal(gateCells.length, 4);
      assert.equal(gateCells[0].textContent?.trim(), '');
      assert.equal(gateCells[1].textContent?.trim(), 'Needs work');
      assert.equal(gateCells[2].textContent?.trim(), 'Privacy');
      assert.equal(
        gateCells[3].querySelector('a')?.textContent?.trim(),
        'View'
      );
      assert.equal(
        gateCells[3].querySelector('a')?.getAttribute('href'),
        '/feature/123456?gate=501'
      );
    });

    it('always renders detail rows and controls their visibility via <details> and CSS', async () => {
      const component = await fixture<ChromedashPreflightDialog>(
        html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
      );
      const processWithCriteria = {
        ...process,
        stages: [
          {
            name: 'Start incubating',
            stage_type: 110,
            progress_items: [
              {
                name: 'Motivation',
                field: 'motivation',
                criteria: 'Summarizes the reasons.',
              },
              {
                name: 'Explainer',
                field: 'explainer_links',
                criteria: 'Must include use cases and sample code.',
              },
              {name: 'Tracking bug URL', field: 'bug_url'},
            ],
          },
        ],
      } as unknown as Process;
      const progress = {
        Explainer: {
          state: PROGRESS_VOTE_STATE.NEEDS_WORK,
          feedback: 'Please add more details about the API.',
          set_on: '2026-09-23T00:00:00',
          set_by: 'reviewer@example.com',
        },
      };

      component.openWithContext(
        baseUser,
        feature,
        progress,
        processWithCriteria,
        action,
        feStage,
        [],
        () => {},
        true
      );
      await component.updateComplete;

      const tables = component.shadowRoot!.querySelectorAll('table.data-table');
      const tbodies = tables[0].querySelectorAll('tbody');
      assert.equal(tbodies.length, 3);

      // Motivation (tbody 0): main row + feature-values + criteria = 3 rows; starts collapsed.
      const motivationRows = tbodies[0].querySelectorAll('tr');
      assert.equal(motivationRows.length, 3);
      const motivationRowCells = motivationRows[0].querySelectorAll('td');
      const motivationDetails = motivationRowCells[0].querySelector(
        'details'
      ) as HTMLDetailsElement;
      assert.isFalse(motivationDetails.open);
      const motivationStatusEditLink = motivationRowCells[3].querySelector(
        'a'
      ) as HTMLElement;
      assert.isNotNull(motivationStatusEditLink);
      assert.notEqual(
        getComputedStyle(motivationStatusEditLink).display,
        'none'
      );
      assert.equal(getComputedStyle(motivationRows[1]).display, 'none');
      assert.equal(getComputedStyle(motivationRows[2]).display, 'none');

      // Explainer (tbody 1): main row + feature-values + feedback + criteria = 4 rows; starts expanded.
      const explainerRows = tbodies[1].querySelectorAll('tr');
      assert.equal(explainerRows.length, 4);
      const explainerRowCells = explainerRows[0].querySelectorAll('td');
      const explainerDetails = explainerRowCells[0].querySelector(
        'details'
      ) as HTMLDetailsElement;
      assert.isTrue(explainerDetails.open);
      assert.equal(explainerRowCells[1].textContent?.trim(), 'Needs work');
      assert.isNotNull(
        explainerRowCells[1].querySelector('.status.needs_work')
      );
      assert.equal(explainerRowCells[2].textContent?.trim(), 'Explainer');
      // Edit link on statusRow is hidden via CSS when expanded.
      const explainerStatusEditLink = explainerRowCells[3].querySelector(
        'a'
      ) as HTMLElement;
      assert.equal(getComputedStyle(explainerStatusEditLink).display, 'none');

      const valueRow = explainerRows[1];
      assert.isTrue(valueRow.classList.contains('feature-values'));
      assert.equal(getComputedStyle(valueRow).display, 'table-row');
      const valueCells = valueRow.querySelectorAll('td');
      assert.equal(valueCells.length, 4);
      assert.equal(valueCells[0].textContent?.trim(), '');
      assert.equal(valueCells[1].textContent?.trim(), 'Explainer link(s):');
      assert.equal(
        valueCells[2].textContent?.trim(),
        'No information provided yet'
      );
      assert.equal(
        valueCells[3].querySelector('a')?.getAttribute('href'),
        '/guide/stage/123456/10#id_explainer_links'
      );
      assert.equal(getComputedStyle(valueCells[0]).borderTopStyle, 'none');

      const feedbackRow = explainerRows[2];
      assert.isTrue(feedbackRow.classList.contains('feedback'));
      assert.equal(getComputedStyle(feedbackRow).display, 'table-row');
      const feedbackCells = feedbackRow.querySelectorAll('td');
      assert.equal(feedbackCells.length, 4);
      assert.equal(feedbackCells[0].textContent?.trim(), '');
      assert.equal(feedbackCells[1].textContent?.trim(), 'Feedback:');
      assert.equal(
        feedbackCells[2].textContent?.trim(),
        'Please add more details about the API.'
      );
      assert.equal(feedbackCells[3].textContent?.trim(), '');
      assert.equal(getComputedStyle(feedbackCells[0]).borderTopStyle, 'none');

      const criteriaRow = explainerRows[3];
      assert.isTrue(criteriaRow.classList.contains('criteria'));
      assert.equal(getComputedStyle(criteriaRow).display, 'table-row');
      const criteriaCells = criteriaRow.querySelectorAll('td');
      assert.equal(criteriaCells.length, 4);
      assert.equal(criteriaCells[0].textContent?.trim(), '');
      assert.equal(criteriaCells[1].textContent?.trim(), 'Criteria:');
      assert.equal(
        criteriaCells[2].textContent?.trim(),
        'Must include use cases and sample code.'
      );
      assert.equal(criteriaCells[3].textContent?.trim(), '');
      assert.equal(getComputedStyle(criteriaCells[0]).borderTopStyle, 'none');

      // Click Explainer summary to collapse it.
      explainerDetails.querySelector('summary')!.click();
      assert.isFalse(explainerDetails.open);
      assert.equal(getComputedStyle(valueRow).display, 'none');
      assert.equal(getComputedStyle(feedbackRow).display, 'none');
      assert.equal(getComputedStyle(criteriaRow).display, 'none');
      assert.notEqual(
        getComputedStyle(explainerStatusEditLink).display,
        'none'
      );

      // Click Motivation summary to expand it.
      motivationDetails.querySelector('summary')!.click();
      assert.isTrue(motivationDetails.open);
      assert.equal(getComputedStyle(motivationStatusEditLink).display, 'none');
      assert.isTrue(motivationRows[1].classList.contains('feature-values'));
      assert.equal(getComputedStyle(motivationRows[1]).display, 'table-row');
      assert.equal(
        motivationRows[1].querySelectorAll('td')[1].textContent?.trim(),
        'Motivation:'
      );
      assert.isNotNull(
        motivationRows[1].querySelectorAll('td')[3].querySelector('a')
      );
      assert.isTrue(motivationRows[2].classList.contains('criteria'));
      assert.equal(getComputedStyle(motivationRows[2]).display, 'table-row');
      assert.equal(
        motivationRows[2].querySelectorAll('td')[2].textContent?.trim(),
        'Summarizes the reasons.'
      );

      // Re-opening with context resets manual toggles back to match feedback presence.
      component.openWithContext(
        baseUser,
        feature,
        progress,
        processWithCriteria,
        action,
        feStage,
        [],
        () => {},
        true
      );
      await component.updateComplete;
      assert.isFalse(motivationDetails.open);
      assert.equal(getComputedStyle(motivationRows[1]).display, 'none');
      assert.isTrue(explainerDetails.open);
      assert.equal(getComputedStyle(valueRow).display, 'table-row');
    });

    it('omits other gates table when there are no other gates', async () => {
      const component = await fixture<ChromedashPreflightDialog>(
        html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
      );
      const progress = {} as ProgressItem;

      component.openWithContext(
        baseUser,
        feature,
        progress,
        process,
        action,
        feStage,
        [],
        () => {},
        true
      );
      await component.updateComplete;

      const headers = Array.from(
        component.shadowRoot!.querySelectorAll('h3')
      ).map(h => h.textContent?.trim());
      assert.deepEqual(headers, ['Start incubating', 'Start prototyping']);
    });

    it('resolves with true and hides dialog when Proceed is clicked', async () => {
      const component = await fixture<ChromedashPreflightDialog>(
        html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
      );
      const progress = {} as ProgressItem;
      const resolveStub = sinon.stub();
      const hideSpy = sinon.spy(component, 'hide');

      component.openWithContext(
        baseUser,
        feature,
        progress,
        process,
        action,
        feStage,
        [],
        resolveStub,
        true
      );
      await component.updateComplete;

      const buttons = component.shadowRoot!.querySelectorAll('sl-button');
      const proceedButton = buttons[0] as HTMLElement;
      assert.include(proceedButton.textContent, 'Proceed');

      proceedButton.click();
      assert.isTrue(hideSpy.calledOnce);
      assert.isTrue(resolveStub.calledOnceWithExactly(true));
    });

    it('resolves with false and hides dialog when Cancel is clicked', async () => {
      const component = await fixture<ChromedashPreflightDialog>(
        html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
      );
      const progress = {} as ProgressItem;
      const resolveStub = sinon.stub();
      const hideSpy = sinon.spy(component, 'hide');

      component.openWithContext(
        baseUser,
        feature,
        progress,
        process,
        action,
        feStage,
        [],
        resolveStub,
        true
      );
      await component.updateComplete;

      const buttons = component.shadowRoot!.querySelectorAll('sl-button');
      const cancelButton = buttons[1] as HTMLElement;
      assert.include(cancelButton.textContent, 'Cancel');

      cancelButton.click();
      assert.isTrue(hideSpy.calledOnce);
      assert.isTrue(resolveStub.calledOnceWithExactly(false));
    });

    it('omits Proceed button when showProceed is false', async () => {
      const component = await fixture<ChromedashPreflightDialog>(
        html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
      );
      const progress = {} as ProgressItem;

      component.openWithContext(
        baseUser,
        feature,
        progress,
        process,
        action,
        feStage,
        [],
        () => {},
        false
      );
      await component.updateComplete;

      const buttons = Array.from(
        component.shadowRoot!.querySelectorAll('sl-button')
      ).map(b => b.textContent?.trim());
      assert.deepEqual(buttons, ['Cancel']);
    });

    it('openPreflightDialog returns a promise that resolves when user acts', async () => {
      const progress = {} as ProgressItem;
      const dialogPromise = openPreflightDialog(
        baseUser,
        feature,
        progress,
        process,
        action,
        feStage,
        []
      );

      const dialogEl = document.querySelector(
        'chromedash-preflight-dialog'
      ) as ChromedashPreflightDialog;
      assert.exists(dialogEl);
      await dialogEl.updateComplete;

      dialogEl.handleProceed();
      const result = await dialogPromise;
      assert.isTrue(result);
    });

    describe('canVote', () => {
      const progress = {} as ProgressItem;

      it('returns false when user is undefined or lacks permissions', async () => {
        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        assert.isFalse(component.canVote());

        component.openWithContext(
          baseUser,
          feature,
          progress,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        assert.isFalse(component.canVote());
      });

      it('returns true when user can_edit_all is true', async () => {
        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        component.openWithContext(
          {...baseUser, can_edit_all: true},
          feature,
          progress,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        assert.isTrue(component.canVote());
      });

      it('returns true when user can_review_release_notes is true', async () => {
        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        component.openWithContext(
          {...baseUser, can_review_release_notes: true},
          feature,
          progress,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        assert.isTrue(component.canVote());
      });

      it('returns true when user has approvable_gate_types', async () => {
        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        component.openWithContext(
          {...baseUser, approvable_gate_types: [1]},
          feature,
          progress,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        assert.isTrue(component.canVote());
      });
    });

    describe('canEdit', () => {
      const progress = {} as ProgressItem;

      it('returns false and hides Edit links when user cannot edit the feature', async () => {
        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        assert.isFalse(component.canEdit());

        component.openWithContext(
          {...baseUser, editable_features: []},
          feature,
          progress,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;

        assert.isFalse(component.canEdit());
        assert.isEmpty(
          component.shadowRoot!.querySelectorAll('a.edit-progress-item')
        );
      });

      it('returns true when user editable_features includes the feature id', async () => {
        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        component.openWithContext(
          {...baseUser, editable_features: [123456]},
          feature,
          progress,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;

        assert.isTrue(component.canEdit());
        assert.isNotEmpty(
          component.shadowRoot!.querySelectorAll('a.edit-progress-item')
        );
      });

      it('returns true when user can_edit_all is true', async () => {
        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        component.openWithContext(
          {...baseUser, editable_features: [], can_edit_all: true},
          feature,
          progress,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        assert.isTrue(component.canEdit());
      });
    });

    describe('voting UI and saving', () => {
      const voterUser: User = {
        ...baseUser,
        can_edit_all: true,
      };

      beforeEach(() => {
        window.csClient = new ChromeStatusClient('fake_token', 1);
      });

      it('renders status chips for all vote states and hides Save button when user cannot vote', async () => {
        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        const progress = {
          Motivation: {
            state: PROGRESS_VOTE_STATE.READY_FOR_REVIEW,
            set_on: '2026-09-23T00:00:00',
            set_by: 'ChromeStatus',
          },
          Explainer: {
            state: PROGRESS_VOTE_STATE.NA,
            set_on: '2026-09-23T00:00:00',
            set_by: 'reviewer@example.com',
          },
          'Tracking bug URL': {
            state: PROGRESS_VOTE_STATE.NEEDS_WORK,
            set_on: '2026-09-23T00:00:00',
            set_by: 'reviewer@example.com',
          },
          'Spec link': {
            state: PROGRESS_VOTE_STATE.VERIFIED,
            set_on: '2026-09-23T00:00:00',
            set_by: 'reviewer@example.com',
          },
        };

        component.openWithContext(
          baseUser,
          feature,
          progress,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;

        assert.isEmpty(component.shadowRoot!.querySelectorAll('sl-select'));
        for (const valRow of component.shadowRoot!.querySelectorAll(
          'tr.feature-values'
        )) {
          assert.equal(getComputedStyle(valRow).display, 'none');
        }

        const stage1StatusRows = component
          .shadowRoot!.querySelectorAll('table.data-table')[0]
          .querySelectorAll('tbody > tr:first-child');
        assert.equal(
          stage1StatusRows[0].querySelectorAll('td')[1].textContent?.trim(),
          'Ready for review'
        );
        assert.isNotNull(
          stage1StatusRows[0].querySelector('.status.ready_for_review')
        );
        assert.equal(
          stage1StatusRows[1].querySelectorAll('td')[1].textContent?.trim(),
          'N/A'
        );
        assert.isNotNull(stage1StatusRows[1].querySelector('.status.na'));
        assert.equal(
          stage1StatusRows[2].querySelectorAll('td')[1].textContent?.trim(),
          'Needs work'
        );
        assert.isNotNull(
          stage1StatusRows[2].querySelector('.status.needs_work')
        );

        const buttons = Array.from(
          component.shadowRoot!.querySelectorAll('sl-button')
        ).map(b => b.textContent?.trim());
        assert.deepEqual(buttons, ['Proceed', 'Cancel']);
      });

      it('renders sl-select menus, value row for READY_FOR_REVIEW items, and a disabled Save button when user can vote', async () => {
        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        const progress = {
          Motivation: {
            state: PROGRESS_VOTE_STATE.VERIFIED,
            set_on: '2026-09-23T00:00:00',
            set_by: 'reviewer@example.com',
          },
          Explainer: {
            state: PROGRESS_VOTE_STATE.READY_FOR_REVIEW,
            set_on: '2026-09-23T00:00:00',
            set_by: 'ChromeStatus',
          },
          'Spec link': {
            state: PROGRESS_VOTE_STATE.NEEDS_WORK,
            set_on: '2026-09-23T00:00:00',
            set_by: 'reviewer@example.com',
          },
          'Draft API spec': {
            state: PROGRESS_VOTE_STATE.NA,
            set_on: '2026-09-23T00:00:00',
            set_by: 'reviewer@example.com',
          },
        };

        component.openWithContext(
          voterUser,
          feature,
          progress,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;

        const selects =
          component.shadowRoot!.querySelectorAll<SlSelect>('sl-select');
        assert.equal(selects.length, 5);
        assert.equal(selects[0].dataset.pi, 'Motivation');
        assert.equal(Number(selects[0].value), PROGRESS_VOTE_STATE.VERIFIED);
        assert.isTrue(selects[0].classList.contains('verified'));
        assert.equal(selects[1].dataset.pi, 'Explainer');
        assert.equal(
          Number(selects[1].value),
          PROGRESS_VOTE_STATE.READY_FOR_REVIEW
        );
        assert.isTrue(selects[1].classList.contains('ready_for_review'));
        assert.equal(selects[2].dataset.pi, 'Tracking bug URL');
        assert.equal(Number(selects[2].value), PROGRESS_VOTE_STATE.NOT_STARTED);
        assert.isTrue(selects[2].classList.contains('not_started'));
        assert.equal(selects[3].dataset.pi, 'Spec link');
        assert.equal(Number(selects[3].value), PROGRESS_VOTE_STATE.NEEDS_WORK);
        assert.isTrue(selects[3].classList.contains('needs_work'));
        assert.equal(selects[4].dataset.pi, 'Draft API spec');
        assert.equal(Number(selects[4].value), PROGRESS_VOTE_STATE.NA);
        assert.isTrue(selects[4].classList.contains('na'));

        const options = selects[0].querySelectorAll('sl-option');
        assert.equal(options.length, 5);

        // Explainer is READY_FOR_REVIEW and user can vote, so its valueRow is shown
        // (and Edit link on statusRow is hidden) even though Explainer is not expanded.
        const tbodies = component
          .shadowRoot!.querySelectorAll('table.data-table')[0]
          .querySelectorAll('tbody');
        assert.equal(tbodies.length, 3);
        const motivationEditLink = tbodies[0]
          .querySelector('tr:first-child')!
          .querySelectorAll('td')[3]
          .querySelector('a') as HTMLElement;
        assert.notEqual(getComputedStyle(motivationEditLink).display, 'none');
        assert.equal(
          getComputedStyle(tbodies[0].querySelector('tr.feature-values')!)
            .display,
          'none'
        );

        const explainerDetails = tbodies[1].querySelector(
          'details'
        ) as HTMLDetailsElement;
        assert.isFalse(explainerDetails.open);
        const explainerStatusEditLink = tbodies[1]
          .querySelector('tr:first-child')!
          .querySelectorAll('td')[3]
          .querySelector('a') as HTMLElement;
        assert.equal(getComputedStyle(explainerStatusEditLink).display, 'none');
        const explainerValueRow =
          tbodies[1].querySelector('tr.feature-values')!;
        assert.equal(getComputedStyle(explainerValueRow).display, 'table-row');
        assert.equal(
          explainerValueRow.querySelectorAll('td')[1].textContent?.trim(),
          'Explainer link(s):'
        );
        assert.equal(
          explainerValueRow
            .querySelectorAll('td')[3]
            .querySelector('a')
            ?.getAttribute('href'),
          '/guide/stage/123456/10#id_explainer_links'
        );
        for (const fbRow of component.shadowRoot!.querySelectorAll(
          'tr.feedback'
        )) {
          assert.equal(getComputedStyle(fbRow).display, 'none');
        }

        const buttons = component.shadowRoot!.querySelectorAll('sl-button');
        assert.equal(buttons.length, 3);
        const saveButton = buttons[2];
        assert.equal(saveButton.textContent?.trim(), 'Save');
        assert.isTrue(saveButton.hasAttribute('disabled'));
      });

      it('enables Save button when a status menu changes and resets when reopened', async () => {
        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        const progress = {} as ProgressItem;

        component.openWithContext(
          voterUser,
          feature,
          progress,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;

        const explainerSelect = component.shadowRoot!.querySelector<SlSelect>(
          'sl-select[data-pi="Explainer"]'
        )!;
        const getSaveButton = () =>
          component.shadowRoot!.querySelectorAll('sl-button')[2];

        assert.isTrue(getSaveButton().hasAttribute('disabled'));
        assert.isTrue(explainerSelect.classList.contains('not_started'));

        explainerSelect.value = String(PROGRESS_VOTE_STATE.VERIFIED);
        explainerSelect.dispatchEvent(new CustomEvent('sl-change'));
        await component.updateComplete;

        assert.isFalse(getSaveButton().hasAttribute('disabled'));
        assert.isTrue(explainerSelect.classList.contains('verified'));

        // Reopening resets dirty state and disables Save again.
        component.openWithContext(
          voterUser,
          feature,
          progress,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;
        assert.isTrue(getSaveButton().hasAttribute('disabled'));
        assert.isTrue(explainerSelect.classList.contains('not_started'));
      });

      it('renders feature-values row and feedback sl-input for voters when expanded', async () => {
        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        const featureWithValues = {
          ...feature,
          explainer_links: ['https://example.com/explainer'],
        } as unknown as Feature;
        const progress = {
          Explainer: {
            state: PROGRESS_VOTE_STATE.NEEDS_WORK,
            feedback: 'Existing feedback',
            set_on: '2026-09-23T00:00:00',
            set_by: 'reviewer@example.com',
          },
        };

        component.openWithContext(
          voterUser,
          featureWithValues,
          progress,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;

        // Explainer has existing feedback and field="explainer_links", so it starts expanded
        // with a feature-values row rendering the explainer link and a populated feedback sl-input.
        const tables =
          component.shadowRoot!.querySelectorAll('table.data-table');
        const stage1Tbodies = tables[0].querySelectorAll('tbody');
        const explainerValueRow =
          stage1Tbodies[1].querySelector('tr.feature-values')!;
        assert.equal(getComputedStyle(explainerValueRow).display, 'table-row');
        const valueCells = explainerValueRow.querySelectorAll('td');
        assert.equal(valueCells.length, 4);
        assert.equal(valueCells[0].textContent?.trim(), '');
        assert.equal(valueCells[1].textContent?.trim(), 'Explainer link(s):');
        const linkEl = valueCells[2].querySelector('chromedash-link');
        assert.isNotNull(linkEl);
        assert.equal(
          linkEl!.getAttribute('href'),
          'https://example.com/explainer'
        );
        assert.equal(
          valueCells[3].querySelector('a')?.getAttribute('href'),
          '/guide/stage/123456/10#id_explainer_links'
        );
        assert.equal(getComputedStyle(valueCells[0]).borderTopStyle, 'none');

        const explainerInput = component.shadowRoot!.querySelector<SlInput>(
          '.feedback-widget[data-pi="Explainer"]'
        );
        assert.isNotNull(explainerInput);
        assert.equal(explainerInput!.value, 'Existing feedback');

        // Motivation has no existing feedback and starts collapsed (rows hidden via CSS).
        const motivationValueRow =
          stage1Tbodies[0].querySelector('tr.feature-values')!;
        const motivationFeedbackRow =
          stage1Tbodies[0].querySelector('tr.feedback')!;
        assert.equal(getComputedStyle(motivationValueRow).display, 'none');
        assert.equal(getComputedStyle(motivationFeedbackRow).display, 'none');

        // Expanding Motivation reveals its feature-values row with "No information provided yet"
        // and its empty feedback sl-input.
        stage1Tbodies[0].querySelector('summary')!.click();
        assert.equal(getComputedStyle(motivationValueRow).display, 'table-row');
        assert.equal(
          getComputedStyle(motivationFeedbackRow).display,
          'table-row'
        );

        const motivationInput = component.shadowRoot!.querySelector<SlInput>(
          '.feedback-widget[data-pi="Motivation"]'
        );
        assert.isNotNull(motivationInput);
        assert.equal(motivationInput!.value, '');
        const motivationValueCells = motivationValueRow.querySelectorAll('td');
        assert.equal(
          motivationValueCells[1].textContent?.trim(),
          'Motivation:'
        );
        assert.equal(
          motivationValueCells[2].textContent?.trim(),
          'No information provided yet'
        );
        assert.equal(
          motivationValueCells[3].querySelector('a')?.getAttribute('href'),
          '/guide/stage/123456/10#id_motivation'
        );

        // Expanding "Draft API spec" (which has no field) reveals its feedback row
        // and has no feature-values row.
        const stage2Tbodies = tables[1].querySelectorAll('tbody');
        assert.isNull(stage2Tbodies[1].querySelector('tr.feature-values'));
        const draftSpecFeedbackRow =
          stage2Tbodies[1].querySelector('tr.feedback')!;
        assert.equal(getComputedStyle(draftSpecFeedbackRow).display, 'none');
        stage2Tbodies[1].querySelector('summary')!.click();
        assert.equal(
          getComputedStyle(draftSpecFeedbackRow).display,
          'table-row'
        );
        assert.isNotNull(
          component.shadowRoot!.querySelector(
            '.feedback-widget[data-pi="Draft API spec"]'
          )
        );
      });

      it('auto-expands item when status menu changes to NEEDS_WORK', async () => {
        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        const progress = {} as ProgressItem;

        component.openWithContext(
          voterUser,
          feature,
          progress,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;

        const explainerSelect = component.shadowRoot!.querySelector<SlSelect>(
          '.state-widget[data-pi="Explainer"]'
        )!;
        const explainerDetails =
          component.shadowRoot!.querySelector<HTMLDetailsElement>(
            'details[data-pi="Explainer"]'
          )!;
        const explainerFeedbackRow = explainerDetails
          .closest('tbody')!
          .querySelector('tr.feedback')!;
        assert.isFalse(explainerDetails.open);
        assert.equal(getComputedStyle(explainerFeedbackRow).display, 'none');

        // Selecting VERIFIED does not auto-expand.
        explainerSelect.value = String(PROGRESS_VOTE_STATE.VERIFIED);
        explainerSelect.dispatchEvent(new CustomEvent('sl-change'));
        await component.updateComplete;
        assert.isFalse(explainerDetails.open);
        assert.equal(getComputedStyle(explainerFeedbackRow).display, 'none');

        // Selecting NEEDS_WORK auto-expands the item and reveals the feedback row.
        explainerSelect.value = String(PROGRESS_VOTE_STATE.NEEDS_WORK);
        explainerSelect.dispatchEvent(new CustomEvent('sl-change'));
        await component.updateComplete;
        assert.isTrue(explainerDetails.open);
        assert.equal(
          getComputedStyle(explainerFeedbackRow).display,
          'table-row'
        );

        // Dispatching NEEDS_WORK again when already expanded keeps it expanded.
        explainerSelect.dispatchEvent(new CustomEvent('sl-change'));
        await component.updateComplete;
        assert.isTrue(explainerDetails.open);
        assert.equal(
          getComputedStyle(explainerFeedbackRow).display,
          'table-row'
        );
      });

      it('enables Save button and marks item touched when feedback input changes', async () => {
        const postStub = sinon
          .stub(window.csClient, 'postFeatureProgressVote')
          .resolves({message: 'Done'});

        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        const progress = {
          Explainer: {
            state: PROGRESS_VOTE_STATE.NEEDS_WORK,
            feedback: 'Initial feedback',
            set_on: '2026-09-23T00:00:00',
            set_by: 'reviewer@example.com',
          },
        };

        component.openWithContext(
          voterUser,
          feature,
          progress,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;

        const getSaveButton = () =>
          component.shadowRoot!.querySelectorAll('sl-button')[2];
        assert.isTrue(getSaveButton().hasAttribute('disabled'));

        const explainerFeedback = component.shadowRoot!.querySelector<SlInput>(
          '.feedback-widget[data-pi="Explainer"]'
        )!;
        explainerFeedback.value = '  Updated feedback text  ';
        explainerFeedback.dispatchEvent(new CustomEvent('sl-change'));
        await component.updateComplete;

        assert.isFalse(getSaveButton().hasAttribute('disabled'));

        getSaveButton().click();
        await component.updateComplete;

        assert.isTrue(
          postStub.calledOnceWithExactly(
            123456,
            'Explainer',
            PROGRESS_VOTE_STATE.NEEDS_WORK,
            'Updated feedback text'
          )
        );
      });

      it('posts only touched votes, disables controls while saving, calls app.refetch(), and closes dialog on Save', async () => {
        let resolvePost!: (value?: unknown) => void;
        const postStub = sinon
          .stub(window.csClient, 'postFeatureProgressVote')
          .returns(
            new Promise(resolve => {
              resolvePost = resolve;
            })
          );

        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        const progress = {
          Motivation: {
            state: PROGRESS_VOTE_STATE.READY_FOR_REVIEW,
            set_on: '2026-09-23T00:00:00',
            set_by: 'ChromeStatus',
          },
        };
        const resolveDialogStub = sinon.stub();
        const hideSpy = sinon.spy(component, 'hide');
        const refetchSpy = sinon.spy();
        const fakeApp = Object.assign(
          document.createElement('chromedash-app'),
          {refetch: refetchSpy}
        );
        document.body.appendChild(fakeApp);

        try {
          component.openWithContext(
            voterUser,
            feature,
            progress,
            process,
            action,
            feStage,
            [],
            resolveDialogStub,
            true
          );
          await component.updateComplete;

          const explainerSelect = component.shadowRoot!.querySelector<SlSelect>(
            '.state-widget[data-pi="Explainer"]'
          )!;
          const specLinkSelect = component.shadowRoot!.querySelector<SlSelect>(
            '.state-widget[data-pi="Spec link"]'
          )!;

          explainerSelect.value = String(PROGRESS_VOTE_STATE.VERIFIED);
          explainerSelect.dispatchEvent(new CustomEvent('sl-change'));
          specLinkSelect.value = String(PROGRESS_VOTE_STATE.NEEDS_WORK);
          specLinkSelect.dispatchEvent(new CustomEvent('sl-change'));
          await component.updateComplete;

          // Spec link auto-expanded on NEEDS_WORK; enter feedback with whitespace.
          const specLinkFeedback = component.shadowRoot!.querySelector<SlInput>(
            '.feedback-widget[data-pi="Spec link"]'
          )!;
          specLinkFeedback.value = '  Please fix broken anchor  ';
          specLinkFeedback.dispatchEvent(new CustomEvent('sl-change'));
          await component.updateComplete;

          const getSaveButton = () =>
            component.shadowRoot!.querySelectorAll('sl-button')[2];
          getSaveButton().click();
          await component.updateComplete;

          // While saving, button shows Saving... and controls are disabled.
          assert.equal(getSaveButton().textContent?.trim(), 'Saving...');
          assert.isTrue(getSaveButton().hasAttribute('disabled'));
          assert.isTrue(explainerSelect.disabled);
          assert.isTrue(specLinkFeedback.disabled);

          // Only the two touched items are posted.
          assert.isTrue(postStub.calledTwice);
          assert.isTrue(
            postStub.calledWithExactly(
              123456,
              'Explainer',
              PROGRESS_VOTE_STATE.VERIFIED,
              ''
            )
          );
          assert.isTrue(
            postStub.calledWithExactly(
              123456,
              'Spec link',
              PROGRESS_VOTE_STATE.NEEDS_WORK,
              'Please fix broken anchor'
            )
          );

          resolvePost({message: 'Done'});
          await new Promise(resolve => setTimeout(resolve, 0));
          await component.updateComplete;

          assert.isTrue(hideSpy.calledOnce);
          assert.isTrue(resolveDialogStub.calledOnceWithExactly(false));
          assert.isTrue(refetchSpy.calledOnce);
          assert.equal(getSaveButton().textContent?.trim(), 'Save');
        } finally {
          fakeApp.remove();
        }
      });

      it('resets feedback sl-input from progress or clears it when opening another feature', async () => {
        sinon
          .stub(window.csClient, 'postFeatureProgressVote')
          .resolves({message: 'Done'});

        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        const feature2 = {
          ...feature,
          id: 654321,
        } as unknown as Feature;

        // 1. Open feature_1 with no feedback, enter feedback, and save.
        component.openWithContext(
          voterUser,
          feature,
          {} as ProgressItem,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;

        const explainerFeedback = component.shadowRoot!.querySelector<SlInput>(
          '.feedback-widget[data-pi="Explainer"]'
        )!;
        const innerInput =
          explainerFeedback.shadowRoot!.querySelector<HTMLInputElement>(
            'input'
          )!;
        assert.equal(explainerFeedback.value, '');

        explainerFeedback.value = 'Feedback for feature 1';
        explainerFeedback.dispatchEvent(new CustomEvent('sl-input'));
        explainerFeedback.dispatchEvent(new CustomEvent('sl-change'));
        await component.updateComplete;
        await explainerFeedback.updateComplete;
        assert.equal(innerInput.value, 'Feedback for feature 1');

        const saveButton =
          component.shadowRoot!.querySelectorAll('sl-button')[2];
        saveButton.click();
        await new Promise(resolve => setTimeout(resolve, 0));
        await component.updateComplete;

        // 2. Open feature_2 with no feedback entry: sl-input should be cleared.
        component.openWithContext(
          voterUser,
          feature2,
          {} as ProgressItem,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;
        await explainerFeedback.updateComplete;

        assert.equal(explainerFeedback.value, '');
        assert.equal(innerInput.value, '');

        // 3. Open feature_2 with feedback present in progress: sl-input should show it.
        const progressWithFeedback = {
          Explainer: {
            state: PROGRESS_VOTE_STATE.NEEDS_WORK,
            feedback: 'Feedback from progress response',
            set_on: '2026-09-23T00:00:00',
            set_by: 'reviewer@example.com',
          },
        };
        component.openWithContext(
          voterUser,
          feature2,
          progressWithFeedback,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;
        await explainerFeedback.updateComplete;

        assert.equal(
          explainerFeedback.value,
          'Feedback from progress response'
        );
        assert.equal(innerInput.value, 'Feedback from progress response');

        // 4. Edit that feedback, then open a feature whose progress has null feedback:
        // sl-input should be cleared.
        explainerFeedback.value = 'Unsaved edited feedback';
        explainerFeedback.dispatchEvent(new CustomEvent('sl-input'));
        await component.updateComplete;

        component.openWithContext(
          voterUser,
          feature,
          {
            Explainer: {
              state: PROGRESS_VOTE_STATE.VERIFIED,
              feedback: null,
              set_on: '2026-09-23T00:00:00',
              set_by: 'reviewer@example.com',
            },
          },
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;
        await explainerFeedback.updateComplete;

        assert.equal(explainerFeedback.value, '');
        assert.equal(innerInput.value, '');

        // 5. Open feature_2 with existing feedback, edit it, cancel, and reopen with
        // the same initial feedback string: sl-input should revert to progress value.
        component.openWithContext(
          voterUser,
          feature2,
          progressWithFeedback,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;
        await explainerFeedback.updateComplete;

        explainerFeedback.value = 'Modified then cancelled';
        explainerFeedback.dispatchEvent(new CustomEvent('sl-change'));
        await component.updateComplete;
        component.handleCancel();

        component.openWithContext(
          voterUser,
          feature2,
          progressWithFeedback,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;
        await explainerFeedback.updateComplete;

        assert.equal(
          explainerFeedback.value,
          'Feedback from progress response'
        );
        assert.equal(innerInput.value, 'Feedback from progress response');
      });

      it('preserves in-progress feedback edits (including clearing) across re-renders', async () => {
        const component = await fixture<ChromedashPreflightDialog>(
          html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
        );
        const progress = {
          Motivation: {
            state: PROGRESS_VOTE_STATE.NEEDS_WORK,
            feedback: 'Existing motivation feedback',
            set_on: '2026-09-23T00:00:00',
            set_by: 'reviewer@example.com',
          },
        };

        component.openWithContext(
          voterUser,
          feature,
          progress,
          process,
          action,
          feStage,
          [],
          () => {},
          true
        );
        await component.updateComplete;

        const explainerFeedback = component.shadowRoot!.querySelector<SlInput>(
          '.feedback-widget[data-pi="Explainer"]'
        )!;
        const motivationFeedback = component.shadowRoot!.querySelector<SlInput>(
          '.feedback-widget[data-pi="Motivation"]'
        )!;
        const specLinkSelect = component.shadowRoot!.querySelector<SlSelect>(
          '.state-widget[data-pi="Spec link"]'
        )!;

        // Type feedback on Explainer (firing sl-input) and clear feedback on Motivation.
        explainerFeedback.value = 'In-progress feedback';
        explainerFeedback.dispatchEvent(new CustomEvent('sl-input'));
        motivationFeedback.value = '';
        motivationFeedback.dispatchEvent(new CustomEvent('sl-input'));
        await component.updateComplete;

        const saveButton =
          component.shadowRoot!.querySelectorAll('sl-button')[2];
        assert.isFalse(saveButton.hasAttribute('disabled'));

        // Trigger a re-render via another status menu change.
        specLinkSelect.value = String(PROGRESS_VOTE_STATE.VERIFIED);
        specLinkSelect.dispatchEvent(new CustomEvent('sl-change'));
        await component.updateComplete;
        await explainerFeedback.updateComplete;
        await motivationFeedback.updateComplete;

        assert.equal(explainerFeedback.value, 'In-progress feedback');
        assert.equal(motivationFeedback.value, '');
      });
    });

    it('scrolls the dialog body back to the top when reopened', async () => {
      const component = await fixture<ChromedashPreflightDialog>(
        html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
      );
      const dialog = component.shadowRoot!.querySelector('sl-dialog')!;
      await dialog.updateComplete;
      const dialogBody =
        dialog.shadowRoot!.querySelector<HTMLElement>('[part="body"]')!;
      // Constrain body height so the checklist content overflows and is scrollable.
      dialogBody.style.maxHeight = '80px';

      const waitForDialogEvent = (eventName: string) =>
        new Promise<void>(resolve =>
          dialog.addEventListener(eventName, () => resolve(), {once: true})
        );

      const firstShow = waitForDialogEvent('sl-after-show');
      component.openWithContext(
        baseUser,
        feature,
        {} as ProgressItem,
        process,
        action,
        feStage,
        [],
        () => {},
        true
      );
      await component.updateComplete;
      await firstShow;

      dialogBody.scrollTop = 100;
      assert.isAbove(dialogBody.scrollTop, 0);

      // Close the dialog completely, then reopen it.
      const hideDone = waitForDialogEvent('sl-after-hide');
      component.handleCancel();
      await hideDone;

      const secondShow = waitForDialogEvent('sl-after-show');
      component.openWithContext(
        baseUser,
        feature,
        {} as ProgressItem,
        process,
        action,
        feStage,
        [],
        () => {},
        true
      );
      await component.updateComplete;
      await secondShow;

      assert.equal(dialogBody.scrollTop, 0);

      // Also verify reopening while already open resets scroll position.
      dialogBody.scrollTop = 100;
      assert.isAbove(dialogBody.scrollTop, 0);

      component.openWithContext(
        baseUser,
        feature,
        {} as ProgressItem,
        process,
        action,
        feStage,
        [],
        () => {},
        true
      );
      await component.updateComplete;

      assert.equal(dialogBody.scrollTop, 0);
    });

    it('displays stage-specific milestones and edit links from the active feStage', async () => {
      const component = await fixture<ChromedashPreflightDialog>(
        html`<chromedash-preflight-dialog></chromedash-preflight-dialog>`
      );
      const shippingFeStage = {
        id: 30,
        stage_type: 160,
        intent_stage: 3,
        desktop_first: 140,
        android_first: 141,
        webview_first: 142,
      } as unknown as StageDict;
      const shippingFeature = {
        id: 123456,
        stages: [
          {
            id: 25,
            stage_type: 160,
            intent_stage: 3,
            desktop_first: 130,
            android_first: 131,
            webview_first: 132,
          },
          shippingFeStage,
        ],
      } as unknown as Feature;
      const shippingProcessStage = {
        name: 'Prepare to ship',
        stage_type: 160,
        progress_items: [
          {name: 'Updated desktop milestone', field: 'shipped_milestone'},
          {
            name: 'Updated android milestone',
            field: 'shipped_android_milestone',
          },
          {
            name: 'Updated webview milestone',
            field: 'shipped_webview_milestone',
          },
        ],
      } as unknown as ProcessStage;
      const shippingProcess = {
        name: 'New feature incubation',
        stages: [shippingProcessStage],
      } as unknown as Process;
      const shippingAction = {
        name: 'Draft Intent to Ship email',
        url: '/feature/123456/gate/99/intent',
        prerequisites: [
          'Updated desktop milestone',
          'Updated android milestone',
          'Updated webview milestone',
        ],
      } as Action;

      component.openWithContext(
        baseUser,
        shippingFeature,
        {} as ProgressItem,
        shippingProcess,
        shippingAction,
        shippingFeStage,
        [],
        () => {},
        true
      );
      await component.updateComplete;

      const tbodies = component
        .shadowRoot!.querySelector('table.data-table')!
        .querySelectorAll('tbody');
      assert.equal(tbodies.length, 3);

      const expected = [
        {
          label: 'Chrome for desktop:',
          value: '140',
          href: '/guide/stage/123456/30#id_shipped_milestone',
        },
        {
          label: 'Chrome for Android:',
          value: '141',
          href: '/guide/stage/123456/30#id_shipped_android_milestone',
        },
        {
          label: 'Android Webview:',
          value: '142',
          href: '/guide/stage/123456/30#id_shipped_webview_milestone',
        },
      ];

      expected.forEach((exp, idx) => {
        const valueCells = tbodies[idx]
          .querySelector('tr.feature-values')!
          .querySelectorAll('td');
        assert.equal(valueCells[1].textContent?.trim(), exp.label);
        assert.equal(valueCells[2].textContent?.trim(), exp.value);
        assert.equal(
          valueCells[3].querySelector('a')?.getAttribute('href'),
          exp.href
        );
      });
    });
  });
});
