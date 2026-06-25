# nginx.Dockerfile — streamcut SPA + reverse-proxy image (built by Coolify).
# Bakes the committed frontend and the nginx config template into the image so a
# push to this repo redeploys the UI (previously these were host bind-mounts, which
# do not update when Coolify builds from its own checkout).
#
# NOTE: requires `frontend` to be REMOVED from .dockerignore (root build context).
# The official nginx image runs envsubst over /etc/nginx/templates/*.template at
# startup, substituting NGINX_BACKEND_HOST / NGINX_BACKEND_PORT / NGINX_STORAGE_PATH
# / NGINX_PROXY_* from the environment. Runtime storage is still bind-mounted.
FROM nginx:alpine

COPY frontend/ /usr/share/nginx/html/
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
