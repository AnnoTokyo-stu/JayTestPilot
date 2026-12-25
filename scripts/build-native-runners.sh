#!/usr/bin/env bash
# Build two independent images. Only the JMeter image receives a JRE.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
src=infrastructure/compatibility
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
# The staging directory stays private (0700). Its non-secret image inputs
# must be readable by the unprivileged runner even when CI uses umask 077.
umask 022
cp "$src"/{runner.cjs,package.json,package-lock.json} "$work/"
if [[ ${1:-} != --jmeter-only ]]; then
    npm ci --ignore-scripts --no-audit --no-fund --prefix "$work"
    docker build -f "$src/Dockerfile" --target postman -t "${JTP_POSTMAN_RUNNER_IMAGE:-jaytestpilot-postman:p623-389c22a28d}" "$work"
fi
if [[ ${1:-} == --postman-only ]]; then exit 0; fi
curl -fsSL --retry 2 https://cdn.azul.com/zulu/bin/zulu17.62.17-ca-jre17.0.17-linux_x64.tar.gz -o "$work/jre.tar.gz"
echo "a3e6329be63f31226fa05c0f871d78e1268e06d68073907793a8e845fdbe25c6  $work/jre.tar.gz" | sha256sum -c -
if [[ -n ${JTP_JMETER_ZIP:-} ]]; then
    cp "$JTP_JMETER_ZIP" "$work/jmeter.zip"
else
    curl -fsSL --retry 2 https://archive.apache.org/dist/jmeter/binaries/apache-jmeter-5.6.3.zip -o "$work/jmeter.zip"
fi
echo "387fadca903ee0aa30e3f2115fdfedb3898b102e6b9fe7cc3942703094bd2e65b235df2b0c6d0d3248e74c9a7950a36e42625fd74425368342c12e40b0163076  $work/jmeter.zip" | sha512sum -c -
unzip -q "$work/jmeter.zip" -d "$work"
mv "$work/apache-jmeter-5.6.3" "$work/jmeter"
docker build -f "$src/Dockerfile" --target jmeter -t "${JTP_JMETER_RUNNER_IMAGE:-jaytestpilot-jmeter:p6}" "$work"
