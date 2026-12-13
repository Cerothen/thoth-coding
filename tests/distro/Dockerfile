# A systemd-booting container that stands in for a fresh Proxmox LXC.
ARG BASE=debian:13
FROM ${BASE}
ENV container=docker
# docker-clean is dropped so apt keeps the .debs CI caches between runs.
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends systemd systemd-sysv curl ca-certificates \
 && apt-get clean && rm -rf /var/lib/apt/lists/* \
 && rm -f /etc/apt/apt.conf.d/docker-clean \
 && echo 'Binary::apt::APT::Keep-Downloaded-Packages "true";' > /etc/apt/apt.conf.d/01keep-debs
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
