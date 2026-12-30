#!/bin/sh
set -eu
mkdir site
printf '<html><head></head><body><article class="md-content__inner"><h1>Guide</h1><p>Built from %s</p></article></body></html>\n' \
  "$(git rev-parse HEAD)" > site/index.html
