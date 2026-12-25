FROM public.ecr.aws/docker/library/node:24.24.0-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS base
COPY runner.cjs /opt/runner.cjs
WORKDIR /tmp
ENV HOME=/tmp
USER 10004:10004
ENTRYPOINT ["node", "/opt/runner.cjs"]

FROM base AS postman
COPY node_modules /opt/node_modules
# Collection 4.4.0 imports Faker 5 APIs at startup. This runner supports only
# explicit bindings. Disable dynamic generators in the image, never on the host.
USER root
RUN cd /opt/node_modules/postman-collection/lib/superstring && \
    echo '57e694355e6577e9aa1702f3b80e92f138cfd2a4718a899b3c3712fd8d10f83e  dynamic-variables.js' | sha256sum -c - && \
    echo 'module.exports = Object.freeze({})' > dynamic-variables.js
USER 10004:10004
RUN node -e "require('/opt/node_modules/newman')"

FROM base AS jmeter
ADD jre.tar.gz /opt/
COPY jmeter /opt/jmeter
ENV JAVA_BIN=/opt/zulu17.62.17-ca-jre17.0.17-linux_x64/bin/java
