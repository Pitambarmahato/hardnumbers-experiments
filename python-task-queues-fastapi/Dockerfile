FROM python:3.13-slim
ARG REQ=requirements.txt
WORKDIR /app
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1
COPY ${REQ} requirements.txt
# wheels only: no package build scripts run at install time
RUN pip install --no-cache-dir --only-binary :all: -r requirements.txt
COPY app/ .
