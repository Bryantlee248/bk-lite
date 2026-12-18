"""P1-6: create_celery_task 对空 workflow（web_json={}）的容错。"""
from unittest.mock import patch

import pytest

from apps.opspilot.utils.celery_task_utils import create_celery_task

pytestmark = pytest.mark.django_db


def test_create_celery_task_tolerates_empty_workflow():
    with patch("apps.opspilot.utils.celery_task_utils.delete_celery_task") as _del:
        create_celery_task(1, {})
        _del.assert_called_once_with(1)


def test_create_celery_task_tolerates_missing_nodes_key():
    with patch("apps.opspilot.utils.celery_task_utils.delete_celery_task"):
        create_celery_task(1, {"edges": []})


def test_create_celery_task_tolerates_none_workflow():
    with patch("apps.opspilot.utils.celery_task_utils.delete_celery_task"):
        create_celery_task(1, None)


def test_create_celery_task_skips_non_dict_nodes():
    with patch("apps.opspilot.utils.celery_task_utils.delete_celery_task"):
        create_celery_task(1, {"nodes": [None, "x", {"type": "other"}]})
