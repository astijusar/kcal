# kcal's image: Python and the app, nothing else. To build your own:
#   docker build -t kcal --build-arg VERSION=dev .
FROM python:3.13-alpine

# /data is open to everyone inside the container, so a new volume works with any "user:"
# (Docker gives an empty volume the owner and mode of the folder it covers).
RUN install -d -o 1000 -g 1000 -m 0777 /data
WORKDIR /app
COPY app/ LICENSE ./
# Compile the app and the parts of Python it uses now, because the container can't write them
# later. They load about four times faster that way, which counts on a small machine.
RUN python -c "import backup"

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DB_PATH=/data/kcal.db PORT=8091
USER 1000:1000
VOLUME /data
EXPOSE 8091
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --start-interval=1s \
    CMD wget -q -O /dev/null "http://127.0.0.1:$PORT/healthz" || exit 1
CMD ["python", "server.py"]

ARG VERSION=dev
LABEL org.opencontainers.image.title="kcal" \
      org.opencontainers.image.description="A small self-hosted calorie and macro tracker for one person, made for the phone" \
      org.opencontainers.image.source="https://github.com/astijusar/kcal" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.version="$VERSION"
