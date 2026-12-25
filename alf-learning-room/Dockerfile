ARG BUILD_FROM
FROM ${BUILD_FROM}
# 0.2.0: Debian base so the mem0 memory library installs from ready-made packages
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv tzdata \
 && python3 -m venv /venv && /venv/bin/pip install --no-cache-dir mem0ai==2.2.1 ollama \
 && apt-get clean && rm -rf /var/lib/apt/lists/*
ENV MEM0_TELEMETRY=False
COPY app /app
CMD [ "/venv/bin/python", "-u", "/app/learning_room.py" ]
