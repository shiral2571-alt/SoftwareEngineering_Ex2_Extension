FROM python:3.14-slim
WORKDIR /srv
COPY requirements-cloud.txt .
RUN pip install --no-cache-dir -r requirements-cloud.txt
COPY app app
COPY data/sample_roster.csv data/sample_roster.csv
COPY wsgi.py .
RUN useradd --create-home tool && mkdir /data && chown tool /data
USER tool
ENV DB_PATH=/data/teaching_tool.db
VOLUME /data
EXPOSE 8000
# One process: login limits and running jobs are kept in memory. LECTURER_PIN must be given at start.
CMD ["waitress-serve", "--listen=*:8000", "--threads=16", "--no-clear-untrusted-proxy-headers", "wsgi:application"]
