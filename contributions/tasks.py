from celery import shared_task

from contributions.services import run_extraction


@shared_task
def extract_submission(submission_id):
    submission = run_extraction(submission_id)
    return {"submission_id": str(submission_id), "status": submission.status if submission else None}
