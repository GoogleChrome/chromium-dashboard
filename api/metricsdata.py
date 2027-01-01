# -*- coding: utf-8 -*-
# Copyright 2013 Google Inc.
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

"""API endpoints for serving feature metrics and timeline data."""

__author__ = 'ericbidelman@chromium.org (Eric Bidelman)'

import datetime
import json
import logging
from typing import Any

import flask

import settings
from framework import basehandlers, rediscache, users
from internals import metrics_models

CACHE_AGE = 86400  # 24hrs
ROUNDING = 8  # 8 decimal places because all percents are < 1.0.


def _is_googler(user):
    return user and user.email().endswith('@google.com')


def _datapoints_to_json_dicts(datapoints, full_precision=None):
    if full_precision is None:
        user = users.get_current_user()
        # Don't show raw percentages if user is not a googler.
        full_precision = _is_googler(user)

    json_dicts = [
        {
            'bucket_id': dp.bucket_id,
            'date': str(dp.date),  # YYYY-MM-DD
            'day_percentage': (
                dp.day_percentage
                if full_precision
                else round(dp.day_percentage, ROUNDING)
            ),
            'property_name': dp.property_name,
        }
        for dp in datapoints
    ]
    return json_dicts


class TimelineHandler(basehandlers.FlaskHandler):
    """Handler for returning timeline data for a given bucket."""

    HTTP_CACHE_TYPE = 'private'
    JSONIFY = True
    CACHE_PREFIX = 'metrics|'
    CACHE_KEY: str
    MODEL_CLASS: Any

    def make_query(self, bucket_id):
        """Create a datastore query."""
        query = self.MODEL_CLASS.query()
        query = query.filter(self.MODEL_CLASS.bucket_id == bucket_id)
        # The switch to new UMA data changed the semantics of the CSS animated
        # properties. Since showing the historical data alongside the new data
        # does not make sense, filter out everything before the 2017-10-26 switch.
        # See https://github.com/GoogleChrome/chromium-dashboard/issues/414
        if self.MODEL_CLASS == metrics_models.AnimatedProperty:
            query = query.filter(
                self.MODEL_CLASS.date >= datetime.datetime(2017, 10, 26)
            )
        return query

    def _get_timeline_json(self, full_precision: bool) -> str:
        """Return compact serialized JSON for the requested bucket_id."""
        bucket_id = self.get_int_arg('bucket_id')
        if bucket_id is None:
            # TODO(jrobbins): Why return [] instead of 400?
            return '[]'

        precision = 'full' if full_precision else 'rounded'
        # Keep keys under CACHE_PREFIX ('metrics|') so fetchmetrics's periodic
        # delete_keys_with_prefix('metrics') continues to invalidate them.
        cache_key = f'{self.CACHE_KEY}|json|{precision}|{bucket_id}'
        cached_json = rediscache.get(cache_key)
        if cached_json is not None:
            return cached_json

        query = self.make_query(bucket_id)
        query = query.order(self.MODEL_CLASS.date)
        datapoints = query.fetch(None)  # All matching results.

        payload = json.dumps(
            _datapoints_to_json_dicts(datapoints, full_precision),
            separators=(',', ':'),
        )
        rediscache.set(cache_key, payload, time=CACHE_AGE)
        return payload

    def get(self, *args, **kwargs):
        """Serve pre-serialized timeline JSON without re-encoding on cache hits."""
        if self.request.host.startswith('www.'):
            location = self.request.url.replace('www.', '', 1)
            logging.info('Striping www and redirecting to %r', location)
            return self.redirect(location)

        # Serve as publicly cacheable only when the request has no cookies and
        # no signed-in user. Skip FlaskHandler.get_headers()'s
        # `session.permanent = True` so Flask does not emit `Set-Cookie` (which
        # would prevent shared caches from storing the response).
        if not settings.UNIT_TEST_MODE and not self.request.cookies:
            is_public = True
            full_precision = False
        else:
            user = users.get_current_user()
            full_precision = bool(_is_googler(user))
            is_public = user is None and not self.request.cookies

        payload = self._get_timeline_json(full_precision)
        response = flask.current_app.response_class(
            payload, mimetype='application/json'
        )
        if is_public:
            headers = {
                'Strict-Transport-Security': (
                    'max-age=63072000; includeSubDomains; preload'
                ),
                'X-UA-Compatible': 'IE=Edge,chrome=1',
                'X-Frame-Options': 'DENY',
                'Cache-Control': (
                    f'public, max-age={settings.DEFAULT_CACHE_TIME}'
                ),
                'Vary': 'Cookie',
            }
            return response, headers

        users.refresh_user_session()
        return response, self.get_headers()

    def get_template_data(self, **kwargs):
        """Get template data for rendering."""
        full_precision = bool(_is_googler(users.get_current_user()))
        return json.loads(self._get_timeline_json(full_precision))


class PopularityTimelineHandler(TimelineHandler):
    """Handler for CSS property popularity timeline."""

    CACHE_KEY = TimelineHandler.CACHE_PREFIX + 'css_pop_timeline'
    MODEL_CLASS = metrics_models.StableInstance

    def get_template_data(self, **kwargs):
        """Get template data for rendering."""
        return super(PopularityTimelineHandler, self).get_template_data()


class AnimatedTimelineHandler(TimelineHandler):
    """Handler for CSS animated property timeline."""

    CACHE_KEY = TimelineHandler.CACHE_PREFIX + 'css_animated_timeline'
    MODEL_CLASS = metrics_models.AnimatedProperty

    def get_template_data(self, **kwargs):
        """Get template data for rendering."""
        return super(AnimatedTimelineHandler, self).get_template_data()


class FeatureObserverTimelineHandler(TimelineHandler):
    """Handler for JS feature timeline."""

    CACHE_KEY = TimelineHandler.CACHE_PREFIX + 'featureob_timeline'
    MODEL_CLASS = metrics_models.FeatureObserver

    def get_template_data(self, **kwargs):
        """Get template data for rendering."""
        return super(FeatureObserverTimelineHandler, self).get_template_data()


class WebFeatureTimelineHandler(TimelineHandler):
    """Handler for WebDX feature timeline."""

    CACHE_KEY = TimelineHandler.CACHE_PREFIX + 'webfeature_timeline'
    MODEL_CLASS = metrics_models.WebDXFeature

    def get_template_data(self, **kwargs):
        """Get template data for rendering."""
        return super(WebFeatureTimelineHandler, self).get_template_data()


class FeatureHandler(basehandlers.FlaskHandler):
    """Handler for returning feature metrics data."""

    HTTP_CACHE_TYPE = 'private'
    JSONIFY = True
    CACHE_PREFIX = 'metrics|'

    def __query_metrics_for_properties(self):
        datapoints = []

        buckets_future = self.PROPERTY_CLASS.query().fetch_async(None)

        # First, grab a bunch of recent datapoints in a batch.
        # That operation is fast and makes most of the iterations
        # of the main loop become in-RAM operations.
        batch_datapoints_query = self.MODEL_CLASS.query()
        batch_datapoints_query = batch_datapoints_query.order(
            -self.MODEL_CLASS.date
        )
        batch_datapoints_list = batch_datapoints_query.fetch(5000)
        logging.info(
            'batch query found %r recent datapoints', len(batch_datapoints_list)
        )
        batch_datapoints_dict = {}
        for dp in batch_datapoints_list:
            if dp.bucket_id not in batch_datapoints_dict:
                batch_datapoints_dict[dp.bucket_id] = dp
        logging.info(
            'batch query found datapoints for %r buckets',
            len(batch_datapoints_dict),
        )

        # For every css property, fetch latest day_percentage.
        buckets = buckets_future.get_result()
        futures = []
        for b in buckets:
            if b.bucket_id in batch_datapoints_dict:
                datapoints.append(batch_datapoints_dict[b.bucket_id])
            else:
                query = self.MODEL_CLASS.query()
                query = query.filter(self.MODEL_CLASS.bucket_id == b.bucket_id)
                query = query.order(-self.MODEL_CLASS.date)
                futures.append(query.get_async())

        for f in futures:
            last_result = f.result()
            if last_result:
                datapoints.append(last_result)

        # Sort list by percentage. Highest first.
        datapoints.sort(key=lambda x: x.day_percentage, reverse=True)
        return datapoints

    def get_template_data(self, **kwargs):
        """Get template data for rendering."""
        num = self.get_int_arg('num')
        if num and not self.should_refresh():
            feature_observer_key = self.get_top_num_cache_key(num)
            properties = rediscache.get(feature_observer_key)
            if properties is not None:
                return _datapoints_to_json_dicts(properties)

        # Get all datapoints in sorted order.
        properties = self.fetch_all_datapoints()

        if num:
            feature_observer_key = self.get_top_num_cache_key(num)
            # Cache top `num` properties.
            properties = properties[:num]
            rediscache.set(feature_observer_key, properties, time=CACHE_AGE)
        return _datapoints_to_json_dicts(properties)

    def get_top_num_cache_key(self, num):
        """Get the cache key for top num properties."""
        return self.CACHE_KEY + '_' + str(num)

    def fetch_all_datapoints(self):
        """Fetch all datapoints."""
        properties = rediscache.get(self.CACHE_KEY)
        logging.info(
            'looked at cache %r and found %s',
            self.CACHE_KEY,
            repr(properties)[: settings.MAX_LOG_LINE],
        )

        if (properties is None) or self.should_refresh():
            logging.info('Loading properties from datastore')
            properties = self.__query_metrics_for_properties()
            rediscache.set(self.CACHE_KEY, properties, time=CACHE_AGE)

        logging.info(
            'before filtering: %s', repr(properties)[: settings.MAX_LOG_LINE]
        )
        return properties

    def should_refresh(self):
        """Check if data should be refreshed."""
        return (
            self.MODEL_CLASS == metrics_models.FeatureObserver
            and self.request.args.get('refresh')
        )


class CSSPopularityHandler(FeatureHandler):
    """Handler for CSS property popularity data."""

    CACHE_KEY = FeatureHandler.CACHE_PREFIX + 'css_popularity'
    MODEL_CLASS = metrics_models.StableInstance
    PROPERTY_CLASS = metrics_models.CssPropertyHistogram

    def get_template_data(self, **kwargs):
        """Get template data for rendering."""
        return super(CSSPopularityHandler, self).get_template_data()


class CSSAnimatedHandler(FeatureHandler):
    """Handler for CSS animated property data."""

    CACHE_KEY = FeatureHandler.CACHE_PREFIX + 'css_animated'
    MODEL_CLASS = metrics_models.AnimatedProperty
    PROPERTY_CLASS = metrics_models.CssPropertyHistogram

    def get_template_data(self, **kwargs):
        """Get template data for rendering."""
        return super(CSSAnimatedHandler, self).get_template_data()


class FeatureObserverPopularityHandler(FeatureHandler):
    """Handler for JS feature popularity data."""

    CACHE_KEY = FeatureHandler.CACHE_PREFIX + 'featureob_popularity'
    MODEL_CLASS = metrics_models.FeatureObserver
    PROPERTY_CLASS = metrics_models.FeatureObserverHistogram

    def get_template_data(self, **kwargs):
        """Get template data for rendering."""
        return super(FeatureObserverPopularityHandler, self).get_template_data()


class WebFeaturePopularityHandler(FeatureHandler):
    """Handler for WebDX feature popularity data."""

    CACHE_KEY = FeatureHandler.CACHE_PREFIX + 'webfeature_popularity'
    MODEL_CLASS = metrics_models.WebDXFeature
    PROPERTY_CLASS = metrics_models.WebDXFeatureObserver

    def get_template_data(self, **kwargs):
        """Get template data for rendering."""
        return super(WebFeaturePopularityHandler, self).get_template_data()


class FeatureBucketsHandler(basehandlers.FlaskHandler):
    """Handler for returning mapping of metric properties to bucket IDs."""

    HTTP_CACHE_TYPE = 'private'
    JSONIFY = True

    TYPE_TO_HISTOGRAM_CLASS = {
        'cssprops': metrics_models.CssPropertyHistogram,
        'featureprops': metrics_models.FeatureObserverHistogram,
        'webfeatureprops': metrics_models.WebDXFeatureObserver,
    }

    def get_template_data(self, **kwargs):
        """Get template data for rendering."""
        properties = []
        prop_type = kwargs.get('prop_type', None)
        histogram_class = self.TYPE_TO_HISTOGRAM_CLASS.get(prop_type)
        if histogram_class:
            properties = sorted(
                histogram_class.get_all().items(), key=lambda x: x[1]
            )

        return properties
