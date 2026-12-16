#!/usr/bin/env bash
# Copies the app's own mouth and background light, so the site's Happy is the app's Happy, and the panel's own pages for the
# app on a phone, so a conversation there is drawn by the very same code.
set -euo pipefail
cd "$(dirname "$0")"
web=../happy/ui/web
cp "$web/aurora.js" "$web/smile/shapes.js" "$web/smile/drawing.js" "$web/smile/mouth.js" "$web/smile/life.js" face/
mkdir -p app/ui/vendor app/ui/fonts
cp "$web"/{base.css,panel.css,stream.css,parts.js,tint.js,prose.js,ideas.js,talk.js,app.js} app/ui/
cp "$web"/vendor/{marked.js,purify.js} app/ui/vendor/
cp "$web"/fonts/* app/ui/fonts/
