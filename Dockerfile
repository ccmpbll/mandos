FROM python:3.12-slim
ARG VERSION=dev
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MANDOS_DB=/data/mandos.db MANDOS_VERSION=${VERSION}
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/* \
 && (useradd -u 99 -g 100 -M -d /opt/mandos mandos 2>/dev/null || useradd -M -d /opt/mandos mandos)
WORKDIR /opt/mandos
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY examples ./examples
RUN mkdir -p /data && chown -R 99:100 /data
USER 99:100
VOLUME /data
EXPOSE 8080
CMD ["python", "/opt/mandos/app/main.py"]
