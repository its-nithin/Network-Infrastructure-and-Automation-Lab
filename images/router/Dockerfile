# FRR plus the tools for the firewall (phase 3) and fault injection (phase 4)
FROM quay.io/frrouting/frr:10.7.1
RUN apk add --no-cache iproute2 iproute2-tc iptables iputils tcpdump
# Turn on OSPF; the grep stops the build if FRR ever changes this file's format.
RUN sed -i 's/^ospfd=no$/ospfd=yes/' /etc/frr/daemons \
    && grep -qx 'ospfd=yes' /etc/frr/daemons \
    && install -o frr -g frr -m 640 /dev/null /etc/frr/vtysh.conf
