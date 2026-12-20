import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Optional, cast

from flask import Blueprint, Flask, current_app, request
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import sessionmaker

from app import config, db
from app.enums import TaskStatus
from app.models import Identification, Post, Task, TranscriptSegment
from app.processor import get_processor

main_bp = Blueprint("main", __name__)

executor = ThreadPoolExecutor(max_workers=config.threads)


class ProcessRequest(BaseModel):
    title: str
    guid: str
    file_path: str
    language: Optional[str] = None
    description: Optional[str] = ""


def process_post_async(post: Post, task: Task, app: Flask) -> None:
    with app.app_context():
        engine = db.get_engine()
        Session = sessionmaker(bind=engine)
        thread_session = Session()

        try:
            post_in_thread = thread_session.merge(post)
            task_in_thread = thread_session.merge(task)

            get_processor().process(post_in_thread, task_in_thread, blocking=True)

            task_in_thread.status = TaskStatus.COMPLETED
            task_in_thread.updated_at = datetime.utcnow()
            thread_session.commit()
        except Exception as e:
            task_in_thread.status = TaskStatus.FAILED
            task_in_thread.updated_at = datetime.utcnow()
            thread_session.commit()
            logging.error(f"Processing failed: {e}")
        finally:
            thread_session.close()


@main_bp.route("/process", methods=["POST"])
def process():
    try:
        req = ProcessRequest.model_validate(request.get_json(force=True) or {})
    except ValidationError as e:
        return {"error": e.errors()}, 400

    database_session = db.session

    existing_post = (
        database_session.query(Post)
        .filter(Post.guid == req.guid)
        .first()
    )
    if existing_post:
        existing_task = (
            database_session.query(Task)
            .filter(Task.post_id == existing_post.id)
            .order_by(Task.id.desc())
            .first()
        )

        task_status = existing_task.status if existing_task else None

        if task_status in (TaskStatus.COMPLETED, TaskStatus.PENDING):
            logging.info(f"Post '{req.title}' - {req.guid} has task with status '{task_status}', skipping.")
            return {
                "post_id": existing_post.id,
                "task_id": existing_task.id,
                "already_processed": True,
                "task_status": task_status,
            }

        logging.info(f"Post '{req.title}' - {req.guid} has task with status '{task_status}', retrying.")
        task = Task(status=TaskStatus.PENDING, post_id=existing_post.id)
        database_session.add(task)
        database_session.commit()

        app = cast(Flask, current_app._get_current_object())
        executor.submit(process_post_async, existing_post, task, app)

        return {
            "post_id": existing_post.id,
            "task_id": task.id,
            "already_processed": False,
            "task_status": TaskStatus.PENDING,
        }

    post = Post(
        guid=req.guid,
        title=req.title,
        description=req.description,
        unprocessed_audio_path=req.file_path,
        language=req.language,
    )
    database_session.add(post)
    database_session.flush()

    task = Task(status=TaskStatus.PENDING, post_id=post.id)
    database_session.add(task)
    database_session.commit()

    app = cast(Flask, current_app._get_current_object())
    executor.submit(process_post_async, post, task, app)

    return {
        "post_id": post.id,
        "task_id": task.id,
        "already_processed": False,
    }


@main_bp.route("/identifications/<int:post_id>", methods=["GET"])
def identifications(post_id: int):
    post = Post.query.get(post_id)
    if not post:
        return {"error": "Post not found"}, 404

    limit = request.args.get("limit", 200, type=int)
    offset = request.args.get("offset", 0, type=int)

    segments = (
        TranscriptSegment.query
        .join(Identification)
        .filter(TranscriptSegment.post_id == post_id)
        .order_by(TranscriptSegment.sequence_num)
        .limit(limit)
        .offset(offset)
        .all()
    )

    result = [
        {
            "id": seg.id,
            "post_id": seg.post_id,
            "sequence_num": seg.sequence_num,
            "start_time": seg.start_time,
            "end_time": seg.end_time,
            "text": seg.text,
            "identifications": [
                {
                    "id": ident.id,
                    "model_call_id": ident.model_call_id,
                    "label": ident.label,
                    "confidence": ident.confidence,
                }
                for ident in seg.identifications
            ],
        }
        for seg in segments
    ]

    return {"identifications": result, "limit": limit, "offset": offset}


@main_bp.route("/task/<int:task_id>", methods=["GET"])
def get_task(task_id: int):
    task = Task.query.get(task_id)
    if not task:
        return {"error": "Task not found"}, 404
    return {
        "task_id": task.id,
        "post_id": task.post_id,
        "status": task.status,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "updated_at": task.updated_at.isoformat() if task.updated_at else None,
    }
