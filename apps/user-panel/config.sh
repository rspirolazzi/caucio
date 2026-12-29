#!/bin/sh
# What the application reads when it starts. It is public.
set -e
contact=$(printf '%s' "${SUPPORT_CONTACT:-}" | tr -d '\000-\037' | sed 's/\\/\\\\/g; s/"/\\"/g')
printf '{"support_contact":"%s"}\n' "$contact" > /tmp/config.json
