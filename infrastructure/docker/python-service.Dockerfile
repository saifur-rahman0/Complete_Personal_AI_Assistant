FROM python:3.12-slim

ARG SERVICE_DIR
ARG APP_MODULE
ARG SERVICE_PORT=8000

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_MODULE=${APP_MODULE} \
    SERVICE_PORT=${SERVICE_PORT}

WORKDIR /app

# Install shared contracts and the target microservice
COPY packages/contracts /app/packages/contracts
COPY services/${SERVICE_DIR} /app/services/${SERVICE_DIR}

RUN pip install --upgrade pip && \
    pip install -e /app/packages/contracts && \
    pip install -e /app/services/${SERVICE_DIR} && \
    pip install "psycopg[binary]>=3.2.0" "pgvector>=0.3.0" "edge-tts>=7.0.0"

ENV PYTHONPATH=/app/packages/contracts/src:/app/services/${SERVICE_DIR}/src

EXPOSE ${SERVICE_PORT}

CMD ["sh", "-c", "uvicorn ${APP_MODULE} --host 0.0.0.0 --port ${SERVICE_PORT}"]
