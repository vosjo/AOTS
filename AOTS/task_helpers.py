"""
Helpers for optional async processing via Celery.
"""

import logging

from django.conf import settings

from AOTS.task_metadata import register_task

logger = logging.getLogger('AOTS.tasks')


def _apply_in_process(task, args, kwargs):
    # throw=False: a failing task reports FAILURE through its result, as on a
    # worker, instead of raising here (that used to look like a dispatch error
    # and re-ran the whole task).
    result = task.apply(args=args, kwargs=kwargs, throw=False)
    if result.failed():
        logger.error('Task %s failed:\n%s', task.name, result.traceback)
    return result


def run_task(
    task,
    *args,
    async_requested=False,
    owner_user_id=None,
    project_id=None,
    task_name=None,
    label=None,
    **kwargs,
):
    """
    Run a Celery task synchronously by default to preserve API behaviour.
    """
    if not async_requested:
        return task(*args, **kwargs), None

    eager = getattr(settings, 'CELERY_TASK_ALWAYS_EAGER', False)
    if eager:
        logger.debug('Running task %s eagerly (in-process)', task.name)
        async_result = _apply_in_process(task, args, kwargs)
    else:
        try:
            async_result = task.delay(*args, **kwargs)
        except Exception as exc:
            logger.warning(
                'Async task dispatch failed (%s); running %s synchronously',
                exc,
                task.name,
            )
            async_result = _apply_in_process(task, args, kwargs)

    if owner_user_id is not None:
        register_task(
            async_result.id,
            owner_user_id,
            project_id=project_id,
            task_name=task_name or task.name,
            label=label,
        )
    return None, async_result.id
