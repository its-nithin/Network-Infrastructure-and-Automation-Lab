# Hosts and switches. BusyBox's own "ip" can't manage bridge VLANs, so install iproute2.
FROM alpine:3.25.1
RUN apk add --no-cache curl iproute2 iputils tcpdump
CMD ["sleep", "infinity"]
