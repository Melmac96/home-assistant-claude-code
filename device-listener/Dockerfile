ARG BUILD_FROM
FROM ${BUILD_FROM}
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    python3 python3-websocket openssh-client sshpass tshark tzdata \
 && apt-get clean && rm -rf /var/lib/apt/lists/*
COPY app /app
CMD [ "python3", "-u", "/app/listener.py" ]
