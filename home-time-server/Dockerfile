ARG BUILD_FROM
FROM ${BUILD_FROM}
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends chrony \
 && apt-get clean && rm -rf /var/lib/apt/lists/*
COPY chrony.conf /etc/chrony/chrony.conf
# -x: never touch the Mini PC's own clock (Home Assistant OS looks after that); -d: stay in front so the log shows.
CMD [ "chronyd", "-d", "-x", "-f", "/etc/chrony/chrony.conf" ]
