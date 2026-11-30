#!/bin/sh
set -eu
umask 022
export LC_ALL=C
printf '%s\n' "$1" | grep -Eq '^[a-zA-Z0-9./:_-]+@sha256:[0-9a-f]{64}$'
printf '%s\n' "$2" | grep -Eq '^[0-9a-f]{64}$'
cd /vendor
# The manifest is part of the private build pin. Check that it covers every file.
printf '%s  SHA256SUMS\n' "$2" | sha256sum --strict -c -
test -z "$(find . ! -type d ! -type f -print)"
actual=$(find . -type f ! -path './SHA256SUMS' -printf '%P\n' | sort)
# Debian package filenames use tildes in versions and percent-encoded epochs.
expected=$(sed -n -E 's/^[0-9a-f]{64} [ *]([a-zA-Z0-9_./+%~-]+)$/\1/p' SHA256SUMS | sort)
test "$actual" = "$expected"
sha256sum --strict -c SHA256SUMS
DEBIAN_FRONTEND=noninteractive apt-get --no-install-recommends \
    -o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=/dev/null \
    -y install /vendor/debs/*.deb

for tool in libreoffice chromium python3 pdfinfo pdftotext pdfimages fc-list; do
    command -v "$tool" >/dev/null
done
if [ -f tectonic ]; then
    command -v pandoc >/dev/null
    test -d tectonic-cache
    install -m 755 tectonic /opt/heocr/tectonic
    cp -a tectonic-cache /opt/heocr/tectonic-cache
else
    test ! -d tectonic-cache
    ! command -v pandoc >/dev/null
fi

install -m 1777 -d /opt/heocr/probe-root
printf '%s\n' "$1" > /opt/heocr/base-image
install -m 644 SHA256SUMS /opt/heocr/bundle.sha256
dpkg-query -W -f='${Package}\t${Version}\t${Architecture}\n' | sort > /opt/heocr/packages.tsv
fc-list --format '%{file}\n' | sort -u > /opt/heocr/font-paths
test -s /opt/heocr/font-paths
test -n "$(fc-list ':lang=he' --format '%{file}\n')"
while IFS= read -r font; do
    sha256sum "$font"
done < /opt/heocr/font-paths > /opt/heocr/fonts.sha256
