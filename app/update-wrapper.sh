#!/usr/bin/env bash
set -euo pipefail

MAVEN_VERSION="${MAVEN_VERSION:-3.9.16}"
WRAPPER_VERSION="${WRAPPER_VERSION:-3.3.4}"
DEBIAN_IMAGE="${DEBIAN_IMAGE:-debian:trixie-20261123-slim}"
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

command -v docker >/dev/null 2>&1 || { printf 'ERROR: docker is needed to generate the Maven Wrapper\n' >&2; exit 1; }

docker run --rm \
  -v "$APP_DIR:/app" -w /app \
  -e MAVEN_VERSION="$MAVEN_VERSION" -e WRAPPER_VERSION="$WRAPPER_VERSION" \
  -e OWNER="$(id -u):$(id -g)" \
  "$DEBIAN_IMAGE" sh -euc '
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends maven curl ca-certificates >/dev/null
mvn --batch-mode --quiet --non-recursive \
  "org.apache.maven.plugins:maven-wrapper-plugin:$WRAPPER_VERSION:wrapper" \
  -Dtype=only-script -Dmaven="$MAVEN_VERSION"
url="https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/$MAVEN_VERSION/apache-maven-$MAVEN_VERSION-bin.zip"
sum="$(curl -fsSL "$url" | sha256sum | cut -d" " -f1)"
printf "wrapperVersion=%s\ndistributionType=only-script\ndistributionUrl=%s\ndistributionSha256Sum=%s\n" \
  "$WRAPPER_VERSION" "$url" "$sum" >.mvn/wrapper/maven-wrapper.properties
chown -R "$OWNER" .mvn mvnw mvnw.cmd
'

printf '==> Maven Wrapper %s for Maven %s written to %s\n' "$WRAPPER_VERSION" "$MAVEN_VERSION" "$APP_DIR"
cat "$APP_DIR/.mvn/wrapper/maven-wrapper.properties"
