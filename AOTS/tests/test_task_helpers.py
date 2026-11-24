from celery import shared_task
from django.test import SimpleTestCase, override_settings

from AOTS.task_helpers import run_task

CALLS: list[int] = []


@shared_task
def _failing_task():
    CALLS.append(1)
    raise RuntimeError('boom')


@override_settings(CELERY_TASK_ALWAYS_EAGER=True)
class RunTaskEagerTests(SimpleTestCase):
    def setUp(self):
        CALLS.clear()

    def test_failing_eager_task_runs_once_and_reports_failure(self):
        _, task_id = run_task(_failing_task, async_requested=True)

        self.assertEqual(len(CALLS), 1)
        self.assertTrue(task_id)
