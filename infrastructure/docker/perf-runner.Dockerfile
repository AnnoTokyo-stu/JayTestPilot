FROM grafana/k6:1.8.3@sha256:2cd9cd09e4119340a122aaf06f30cf3009c19db23b87954909fba0d3eda58e08
COPY infrastructure/docker/perf-http.js /opt/jtp-perf.js
