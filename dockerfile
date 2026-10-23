FROM python:3.12-slim


RUN apt-get update && apt-get install -y \
    libxcb1 \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

    
WORKDIR project

COPY ./requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN pip install gunicorn

# Start-up bootstrap: wait for DB, migrate, optional seed, then run the CMD.
# (sed strips Windows CRLF line endings so the script runs on Linux.)
RUN sed -i 's/\r$//' docker-entrypoint.sh && chmod +x docker-entrypoint.sh
ENTRYPOINT ["./docker-entrypoint.sh"]
EXPOSE 8000

# Back to 3 workers. app/live_session_manager.py's LiveChannelStore (Kahoot-
# style live-quiz channels) is now backed by Redis instead of an in-process
# dict, specifically so it's safe to run multiple gunicorn workers again --
# see that file's module docstring for the full explanation. Requires
# REDIS_URL (see .env.example) to point at a reachable Redis instance;
# without one reachable, every /live/* request/websocket will fail.
CMD ["gunicorn", "app.main:app", \
     "-k", "uvicorn.workers.UvicornWorker", \
     "-w", "3", \
     "--bind", "0.0.0.0:8000", \
     "--forwarded-allow-ips", "*", \
     "--timeout", "60", \
     "--graceful-timeout", "30", \
     "--keep-alive", "5", \
     "--max-requests", "10000", \
     "--max-requests-jitter", "500"]
