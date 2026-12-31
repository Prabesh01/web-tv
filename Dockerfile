FROM python:3.12-alpine

RUN apk add --no-cache ffmpeg ca-certificates

WORKDIR /app

COPY tv_proxy.py /app/tv_proxy.py

CMD ["python3", "-u", "/app/tv_proxy.py"]

