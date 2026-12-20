# Audiobookshelf AI — API & Configuration Reference

This service transcribes podcast audio files and classifies ad segments using an LLM. It exposes a small HTTP API to submit jobs and retrieve results.

---

## Running the server

```bash
python src/main.py
```

The server listens on the port defined by `server_port` in `config/config.yml` (default `5005`).

---

## API Endpoints

### POST /process

Submit a podcast episode for transcription and ad classification.

**Request body (JSON)**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `title` | string | yes | Episode title |
| `guid` | string | yes | Unique identifier for the episode (used to deduplicate) |
| `file_path` | string | yes | Absolute path to the audio file on the server |
| `language` | string | no | BCP-47 language code, e.g. `"pt"`, `"en"`, `"pt-BR"` |
| `description` | string | no | Episode description (used as context in the prompt) |

**Response**

```json
{
  "post_id": 1,
  "task_id": 3,
  "already_processed": false
}
```

If the episode was already submitted and its latest task is `completed` or `pending`:

```json
{
  "post_id": 1,
  "task_id": 2,
  "already_processed": true,
  "task_status": "completed"
}
```

If the latest task previously failed, a new task is created and processing is retried automatically.

**Status codes**

| Code | Meaning |
|------|---------|
| `200` | Accepted (or already processed) |
| `400` | Missing or invalid fields |

---

### GET /task/{task_id}

Poll the status of a processing task.

**Response**

```json
{
  "task_id": 3,
  "post_id": 1,
  "status": "completed",
  "created_at": "2026-07-11T14:00:00",
  "updated_at": "2026-07-11T14:05:32"
}
```

**Task statuses**

| Status | Meaning |
|--------|---------|
| `pending` | Queued or actively being processed |
| `completed` | Finished successfully |
| `failed` | Processing failed (submitting again will retry) |

**Status codes**

| Code | Meaning |
|------|---------|
| `200` | OK |
| `404` | Task not found |

---

### GET /identifications/{post_id}

Retrieve the ad-classified transcript segments for a post.

**Query parameters**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `limit` | int | `200` | Max segments to return |
| `offset` | int | `0` | Pagination offset |

**Response**

```json
{
  "identifications": [
    {
      "id": 12,
      "post_id": 1,
      "sequence_num": 4,
      "start_time": 42.1,
      "end_time": 57.8,
      "text": "This episode is brought to you by...",
      "identifications": [
        {
          "id": 7,
          "model_call_id": 2,
          "label": "ad",
          "confidence": 0.94
        }
      ]
    }
  ],
  "limit": 200,
  "offset": 0
}
```

Only segments that have at least one identification (i.e. were classified as ads) are returned.

**Status codes**

| Code | Meaning |
|------|---------|
| `200` | OK |
| `404` | Post not found |

---

## Typical workflow

```
POST /process        →  { post_id: 1, task_id: 3 }
GET  /task/3         →  { status: "pending" }   ← poll until "completed"
GET  /task/3         →  { status: "completed" }
GET  /identifications/1  →  list of ad segments with timestamps
```

---

## Configuration reference

Configuration lives in `config/config.yml`.

### Server

```yaml
server_port: 5005       # Port to listen on
threads: 1              # Number of concurrent processing jobs
```

### Database

```yaml
database_url: sqlite:///data/db/sqlite3.db?timeout=90
# For PostgreSQL:
# database_url: postgresql://user:password@host:5432/dbname
```

### LLM

```yaml
openai_model: claude-sonnet-4-6   # Model name passed to LiteLLM
openai_base_url: https://...      # Base URL for the LLM API (OpenAI-compatible)
llm_api_key: ...                  # Bearer token / API key
openai_max_tokens: 4096           # Max tokens per LLM response
openai_timeout: 300               # Request timeout in seconds
```

LiteLLM is used for all LLM calls, so any OpenAI-compatible provider works. Prefix the model name with `openai/` when pointing at a custom base URL.

### Processing

```yaml
processing:
  system_prompt_path: config/prompts/system_prompt_en.txt
  user_prompt_template_path: config/prompts/user_prompt.jinja
  num_segments_to_input_to_prompt: 600

  # Optional: per-language prompt overrides
  language_prompts:
    en:
      system_prompt_path: config/prompts/system_prompt_en.txt
    pt:
      system_prompt_path: config/prompts/system_prompt_pt.txt
```

Language codes are matched on the base code — `pt-BR` uses the `pt` entry. Falls back to `system_prompt_path` if no match.

### Output / ad detection thresholds

```yaml
output:
  min_confidence: 0.8                    # Minimum confidence to record an identification
  min_ad_segment_length_seconds: 14      # Ignore ad segments shorter than this
  min_ad_segement_separation_seconds: 60 # Merge nearby ad segments within this window
  fade_ms: 3000                          # Fade duration (unused by the API itself)
```

### Transcription (Whisper)

**Local (default)**

```yaml
whisper:
  whisper_type: local
  model: base          # Whisper model name (base, small, medium, large)
  device: cuda         # cuda or cpu
  compute_type: float16
  batch_size: 8
  model_path: ./models
```

**Remote (OpenAI-compatible endpoint)**

```yaml
whisper:
  whisper_type: remote
  base_url: https://your-host/api/v1
  api_key: ...
  model: whisper-1
  language: en
  timeout_sec: 600
  chunksize_mb: 24     # Audio is split into chunks of this size before upload
```

**Groq**

```yaml
whisper:
  whisper_type: groq
  api_key: ...
  model: whisper-large-v3-turbo
  language: en
  max_retries: 3
  initial_backoff: 1.0
  backoff_factor: 2.0
```

### Cleanup

```yaml
failed_cleanup_after_hours: 24
# Disabled by default (omit or set to null).
# When set, deletes posts whose latest task has been "failed"
# for longer than this many hours, along with all related records.
```

---

## Data model overview

```
Post
 ├── guid (unique)
 ├── title, description, language
 ├── unprocessed_audio_path
 ├── created_at, updated_at
 ├── Tasks         (one-to-many)
 ├── TranscriptSegments  (one-to-many)
 │    └── Identifications (one-to-many)
 └── ModelCalls    (one-to-many)
       └── Identifications (one-to-many)
```

**ModelCall statuses** (internal, for debugging)

| Status | Meaning |
|--------|---------|
| `pending` | Not yet executed |
| `success` | LLM returned a valid response |
| `failed_permanent` | Non-retryable error |
| `failed_retries` | Exhausted all retry attempts |
