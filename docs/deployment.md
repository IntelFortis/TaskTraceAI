# Deployment

## Local Dashboard

```bash
tasktraceai serve
```

Default URL:

- `http://127.0.0.1:8000`

## Production-style Run

```bash
tasktraceai serve --host 0.0.0.0 --port 8000 --env production
```

Notes:

- docs endpoints are disabled in production mode
- websocket endpoint is `/ws`
- API endpoint root is `/api/*`

## Docker

```bash
docker-compose up -d
```

## Health Checks

- `GET /api/health`
- `GET /api/ready`

## Concurrency Control

Set max concurrent runs via environment variable:

```bash
TASKTRACEAI_MAX_CONCURRENT_RUNS=3
```

## Security Recommendations

- keep `permission_mode=review` for interactive use
- configure `security.allowed_directories` in `tasktraceai.yaml`
- do not expose unrestricted shell execution in untrusted environments
