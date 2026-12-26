#!/usr/bin/env bash
set -euo pipefail

DOMAIN="$1"
DEPLOY_PATH="$2"
SSH_PORT="$3"
BACKEND_PATH="$4"
TELEGRAM_TOKEN_B64="${5:-}"
TELEGRAM_USERNAME_B64="${6:-}"
GOOGLE_ID_B64="${7:-}"
GOOGLE_SECRET_B64="${8:-}"

if [ "$(id -u)" -eq 0 ]; then
  SUDO=""
elif sudo -n true 2>/dev/null; then
  SUDO="sudo"
else
  echo "Deployment user must be root or have passwordless sudo."
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive
$SUDO apt-get update -y
$SUDO apt-get install -y \
  nginx rsync ufw certbot python3-certbot-nginx ca-certificates curl openssl \
  postgresql postgresql-contrib fail2ban unattended-upgrades python3-venv

$SUDO systemctl enable --now postgresql

if ! id gravitas >/dev/null 2>&1; then
  $SUDO useradd --system --create-home --home-dir /opt/gravitas --shell /usr/sbin/nologin gravitas
fi

if ! $SUDO -u postgres psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='gravitas'" | grep -q 1; then
  $SUDO -u postgres createuser gravitas
fi
if ! $SUDO -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='gravitas'" | grep -q 1; then
  $SUDO -u postgres createdb -O gravitas gravitas
else
  $SUDO -u postgres psql -c 'ALTER DATABASE gravitas OWNER TO gravitas;' >/dev/null
fi

cat > /tmp/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
$SUDO mv /tmp/20auto-upgrades /etc/apt/apt.conf.d/20auto-upgrades
$SUDO chmod 644 /etc/apt/apt.conf.d/20auto-upgrades

cat > /tmp/gravitas-fail2ban.local <<'EOF'
[sshd]
enabled = true
maxretry = 5
findtime = 10m
bantime = 1h
backend = systemd
EOF
$SUDO mv /tmp/gravitas-fail2ban.local /etc/fail2ban/jail.d/gravitas.local
$SUDO systemctl enable --now fail2ban
$SUDO fail2ban-client reload

$SUDO mkdir -p "$DEPLOY_PATH" "$BACKEND_PATH" /etc/gravitas /var/lib/gravitas/topic-media /var/lib/gravitas/core-uploads /var/lib/gravitas/lms-media /var/lib/gravitas/lms-media
# Service-owned commands read backend.env as gravitas. Keep the
# directory traversable by that group; root-only secret files retain
# their own 0600 modes.
$SUDO chown root:gravitas /etc/gravitas
$SUDO chmod 750 /etc/gravitas
$SUDO chown -R "$(id -un):$(id -gn)" "$DEPLOY_PATH"
$SUDO chown -R gravitas:gravitas "$BACKEND_PATH" /var/lib/gravitas/topic-media /var/lib/gravitas/core-uploads

if ! $SUDO test -f /etc/gravitas/backend.env; then
  SECRET="$($SUDO openssl rand -hex 32)"
  printf 'DJANGO_SECRET_KEY=%s\nDJANGO_DEBUG=0\n' "$SECRET" | $SUDO tee /etc/gravitas/backend.env >/dev/null
fi

if ! $SUDO grep -q '^GRAVITAS_TELEGRAM_WEBHOOK_SECRET=' /etc/gravitas/backend.env; then
  TELEGRAM_WEBHOOK_SECRET="$($SUDO openssl rand -hex 32)"
  printf 'GRAVITAS_TELEGRAM_WEBHOOK_SECRET=%s\n' "$TELEGRAM_WEBHOOK_SECRET" | $SUDO tee -a /etc/gravitas/backend.env >/dev/null
fi

upsert_secret_env() {
  KEY="$1"
  VALUE="$2"
  [ -n "$VALUE" ] || return 0
  TMP_FILE="$(mktemp)"
  $SUDO awk -v key="$KEY" -F= '$1 != key { print }' /etc/gravitas/backend.env > "$TMP_FILE"
  printf '%s=%s\n' "$KEY" "$VALUE" >> "$TMP_FILE"
  $SUDO mv "$TMP_FILE" /etc/gravitas/backend.env
}

# Update canonical web origins in persisted runtime config on each deploy.
# Do not touch SMTP or the existing Nextcloud public URL before subdomain DNS is ready.
upsert_secret_env PUBLIC_BASE_URL "https://$DOMAIN"
upsert_secret_env DJANGO_ALLOWED_HOSTS "$DOMAIN,www.$DOMAIN,127.0.0.1,localhost"
upsert_secret_env DJANGO_CSRF_TRUSTED_ORIGINS "https://$DOMAIN,https://www.$DOMAIN"
upsert_secret_env GRAVITAS_OIDC_ISSUER "https://$DOMAIN/api/oidc"
upsert_secret_env GOOGLE_OAUTH_REDIRECT_URI "https://$DOMAIN/api/auth/google/callback/"
# Keep the deployed Google OAuth client in sync with repository secrets.
# Never clear existing production credentials when a secret is absent.
if [ -n "$GOOGLE_ID_B64" ] && [ -n "$GOOGLE_SECRET_B64" ]; then
  upsert_secret_env GOOGLE_OAUTH_CLIENT_ID "$(printf '%s' "$GOOGLE_ID_B64" | base64 -d)"
  upsert_secret_env GOOGLE_OAUTH_CLIENT_SECRET "$(printf '%s' "$GOOGLE_SECRET_B64" | base64 -d)"
  echo "Google OAuth credentials refreshed from GitHub Actions secrets."
else
  echo "::warning::Google OAuth credentials were not both supplied as GitHub Actions secrets; retaining any existing server credentials."
fi

if [ -n "$TELEGRAM_TOKEN_B64" ]; then
  TELEGRAM_TOKEN="$(printf '%s' "$TELEGRAM_TOKEN_B64" | base64 -d)"
  upsert_secret_env GRAVITAS_TELEGRAM_BOT_TOKEN "$TELEGRAM_TOKEN"
  unset TELEGRAM_TOKEN
fi
if [ -n "$TELEGRAM_USERNAME_B64" ]; then
  TELEGRAM_USERNAME="$(printf '%s' "$TELEGRAM_USERNAME_B64" | base64 -d)"
  upsert_secret_env GRAVITAS_TELEGRAM_BOT_USERNAME "$TELEGRAM_USERNAME"
  unset TELEGRAM_USERNAME
fi

$SUDO chown root:gravitas /etc/gravitas/backend.env
$SUDO chmod 640 /etc/gravitas/backend.env

cat > /tmp/gravitas-backend.service <<EOF
[Unit]
Description=Gravitas Django backend
After=network.target postgresql.service
Requires=postgresql.service

[Service]
Type=simple
User=gravitas
Group=gravitas
WorkingDirectory=$BACKEND_PATH
EnvironmentFile=/etc/gravitas/backend.env
EnvironmentFile=-/etc/gravitas/openedx.env
Environment=DJANGO_SETTINGS_MODULE=gravitas_backend.settings
# Use threaded workers so one slow Nextcloud/DB-backed request does
# not monopolize all API capacity. Threads share the small worker
# footprint and each request gets its own Django DB connection.
ExecStart=$BACKEND_PATH/.venv/bin/gunicorn --worker-class gthread --workers 3 --threads 4 --timeout 60 --graceful-timeout 30 --keep-alive 5 --bind 127.0.0.1:8000 django.core.wsgi:get_wsgi_application()
# Reload workers behind the existing listening socket on routine
# deployments instead of dropping the Nginx upstream for seconds.
ExecReload=/bin/kill -HUP \$MAINPID
# An upstream can exit cleanly after a signal or a brief service
# rotation. Never leave Nginx targeting an inactive Gunicorn unit.
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
$SUDO mv /tmp/gravitas-backend.service /etc/systemd/system/gravitas-backend.service

cat > /tmp/gravitas-research-radar.service <<EOF
[Unit]
Description=Gravitas automatic Research Intelligence collector
After=network-online.target postgresql.service
Wants=network-online.target
Requires=postgresql.service

[Service]
Type=oneshot
User=gravitas
Group=gravitas
WorkingDirectory=$BACKEND_PATH
EnvironmentFile=/etc/gravitas/backend.env
EnvironmentFile=-/etc/gravitas/openedx.env
Environment=DJANGO_SETTINGS_MODULE=gravitas_backend.settings
Environment=PYTHONPATH=$BACKEND_PATH
ExecStart=$BACKEND_PATH/.venv/bin/django-admin refresh_research_intelligence
Nice=10
TimeoutStartSec=8min
EOF
$SUDO mv /tmp/gravitas-research-radar.service /etc/systemd/system/gravitas-research-radar.service

cat > /tmp/gravitas-research-radar.timer <<'EOF'
[Unit]
Description=Run Gravitas Research Intelligence every 30 minutes

[Timer]
OnBootSec=3min
OnUnitActiveSec=30min
Persistent=true
RandomizedDelaySec=90s
Unit=gravitas-research-radar.service

[Install]
WantedBy=timers.target
EOF
$SUDO mv /tmp/gravitas-research-radar.timer /etc/systemd/system/gravitas-research-radar.timer

cat > /tmp/gravitas-task-notifications.service <<EOF
[Unit]
Description=Gravitas task email and Telegram notification worker
After=network-online.target postgresql.service
Wants=network-online.target
Requires=postgresql.service

[Service]
Type=oneshot
User=gravitas
Group=gravitas
WorkingDirectory=$BACKEND_PATH
EnvironmentFile=/etc/gravitas/backend.env
EnvironmentFile=-/etc/gravitas/openedx.env
Environment=DJANGO_SETTINGS_MODULE=gravitas_backend.settings
Environment=PYTHONPATH=$BACKEND_PATH
ExecStart=$BACKEND_PATH/.venv/bin/django-admin process_task_notifications --limit 200
Nice=10
TimeoutStartSec=50s
EOF
$SUDO mv /tmp/gravitas-task-notifications.service /etc/systemd/system/gravitas-task-notifications.service

cat > /tmp/gravitas-task-notifications.timer <<'EOF'
[Unit]
Description=Deliver Gravitas task notifications every minute

[Timer]
OnBootSec=45s
OnUnitActiveSec=1min
Persistent=true
Unit=gravitas-task-notifications.service

[Install]
WantedBy=timers.target
EOF
$SUDO mv /tmp/gravitas-task-notifications.timer /etc/systemd/system/gravitas-task-notifications.timer

cat > /tmp/gravitas-canonical-task-sync.service <<EOF
[Unit]
Description=Reconcile committed Core task edits with canonical Nextcloud
After=network-online.target postgresql.service
Wants=network-online.target
Requires=postgresql.service

[Service]
Type=oneshot
User=gravitas
Group=gravitas
WorkingDirectory=$BACKEND_PATH
EnvironmentFile=/etc/gravitas/backend.env
Environment=DJANGO_SETTINGS_MODULE=gravitas_backend.settings
Environment=PYTHONPATH=$BACKEND_PATH
ExecStart=$BACKEND_PATH/.venv/bin/django-admin process_canonical_task_sync --limit 5
Nice=10
TimeoutStartSec=180s
EOF
$SUDO mv /tmp/gravitas-canonical-task-sync.service /etc/systemd/system/gravitas-canonical-task-sync.service

cat > /tmp/gravitas-canonical-task-sync.timer <<'EOF'
[Unit]
Description=Sync committed Core tasks with canonical files

[Timer]
OnBootSec=30s
OnUnitInactiveSec=30s
Persistent=true
Unit=gravitas-canonical-task-sync.service

[Install]
WantedBy=timers.target
EOF
$SUDO mv /tmp/gravitas-canonical-task-sync.timer /etc/systemd/system/gravitas-canonical-task-sync.timer

cat > /tmp/gravitas-backup.sh <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
BACKUP_DIR=/var/backups/gravitas
STAMP=$(date +%Y%m%d-%H%M%S)
mkdir -p "$BACKUP_DIR"
tar -czf "$BACKUP_DIR/site-$STAMP.tar.gz" -C /var/www gravitas
sudo -u postgres pg_dump -Fc gravitas > "$BACKUP_DIR/db-$STAMP.dump"
find "$BACKUP_DIR" -type f -mtime +14 -delete
EOF
$SUDO mv /tmp/gravitas-backup.sh /usr/local/sbin/gravitas-backup
$SUDO chmod 750 /usr/local/sbin/gravitas-backup

cat > /tmp/gravitas-backup.service <<'EOF'
[Unit]
Description=Gravitas daily backup
After=postgresql.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/gravitas-backup
EOF
$SUDO mv /tmp/gravitas-backup.service /etc/systemd/system/gravitas-backup.service

cat > /tmp/gravitas-backup.timer <<'EOF'
[Unit]
Description=Run Gravitas backup daily

[Timer]
OnCalendar=*-*-* 03:30:00
Persistent=true
RandomizedDelaySec=15m

[Install]
WantedBy=timers.target
EOF
$SUDO mv /tmp/gravitas-backup.timer /etc/systemd/system/gravitas-backup.timer
$SUDO systemctl daemon-reload
$SUDO systemctl enable --now gravitas-backup.timer

CERT_DIR="/etc/letsencrypt/live/$DOMAIN"
if $SUDO test -f "$CERT_DIR/fullchain.pem" && $SUDO test -f "$CERT_DIR/privkey.pem"; then
  cat > /tmp/gravitas-nginx.conf <<NGINX
server {
    listen 80;
    listen [::]:80;
    server_name $DOMAIN;
    return 301 https://\$host\$request_uri;
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name $DOMAIN;

    root $DEPLOY_PATH;
    index index.html;

    ssl_certificate $CERT_DIR/fullchain.pem;
    ssl_certificate_key $CERT_DIR/privkey.pem;
    include /etc/letsencrypt/options-ssl-nginx.conf;
    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;
    # Optional isolated S3 routes; an unmatched glob is valid nginx.
    include /etc/nginx/snippets/graviquest-storage*.conf;

    location ^~ /api/ {
        client_max_body_size 260M;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        # Bound proxy waits above Gunicorn's 60s upper limit while
        # avoiding unbounded slow requests and long client stalls.
        proxy_connect_timeout 5s;
        proxy_read_timeout 70s;
        proxy_send_timeout 70s;
    }

    # Every managed Lab source file must be served by Django, not
    # the static SPA fallback (/index.html). Django enforces the
    # published snapshot and the opaque-origin sandbox CSP.
    location ^~ /lab-run/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_connect_timeout 5s;
        proxy_read_timeout 30s;
    }

    # A published Lab runs in an opaque-origin sandbox and browsers
    # fetch web fonts in CORS mode, so without this header the Lab
    # silently falls back to system type instead of DM Sans. The
    # server-wide headers are repeated because add_header here stops
    # nginx inheriting them.
    location ^~ /assets/fonts/ {
        add_header Access-Control-Allow-Origin "*" always;
        add_header X-Content-Type-Options "nosniff" always;
        add_header Referrer-Policy "strict-origin-when-cross-origin" always;
        add_header X-Frame-Options "SAMEORIGIN" always;
        try_files \$uri =404;
    }
    location ^~ /admin/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }

    location ^~ /django-static/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }

    # Public HTML is exposed at extensionless canonical URLs.
    # Preserve old bookmarks/search results, while keeping app/API routes intact.
    # Serve the home document in-place: the index module must not
    # internally redirect / to /index.html, whose canonical 301
    # otherwise loops forever back to /.
    location = / {
        proxy_pass http://127.0.0.1:8000/api/content/topic-link-page/index/;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_intercept_errors on;
        error_page 502 503 504 = @topic_link_index_fallback;
    }
    location @topic_link_index_fallback {
        default_type text/html;
        try_files /index.html =404;
    }
    location = /topics {
        proxy_pass http://127.0.0.1:8000/api/content/topic-link-page/topics/;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_intercept_errors on;
        error_page 502 503 504 = @topic_link_topics_fallback;
    }
    location @topic_link_topics_fallback {
        default_type text/html;
        try_files /topics.html =404;
    }
    location = /about {
        proxy_pass http://127.0.0.1:8000/api/content/topic-link-page/about/;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_intercept_errors on;
        error_page 502 503 504 = @topic_link_about_fallback;
    }
    location @topic_link_about_fallback {
        default_type text/html;
        try_files /about.html =404;
    }
    location = /index.html { return 301 /; }
    location = /dossiers.html { return 301 /topics; }
    location = /dossiers { return 301 /topics; }
    location = /science-evidence.html { return 301 /lab?lab=science-universe; }
    location = /science-evidence { return 301 /lab?lab=science-universe; }
    location ~ ^/([A-Za-z0-9_-]+)\.html$ { return 301 /\$1\$is_args\$args; }
    location = /account.html { return 301 /login; }
    location = /workspace.html { return 301 /workspace; }
    location = /community { try_files /community.html =404; }
    # One Forum: forum.graviquest.com. The old site copy redirects there.
    location = /forum.html { return 301 https://forum.graviquest.com/; }
    location = /forum-thread.html { return 301 https://forum.graviquest.com/; }
    location = /forum { return 301 https://forum.graviquest.com/; }
    location = /login { try_files /account.html =404; }
    location = /signup { try_files /account.html =404; }
    location = /workspace { try_files /workspace.html =404; }
    # Copy Studio is hosted only on staging; retain the normal admin workspace.
    location = /workspace/core/copy-studio { return 302 /workspace/core/admin; }
    location = /workspace/core/copy-studio/ { return 302 /workspace/core/admin; }
    location = /workspace/core/visual-editor { return 302 /workspace/core/admin; }
    location = /workspace/core/visual-editor/ { return 302 /workspace/core/admin; }

    # The shell is one file served under every /workspace/* path, so a
    # relative asset href inside it resolves to a nested path that this
    # same catch-all would answer with the HTML. Send those back to the
    # real file instead of handing the browser a stylesheet made of
    # markup, which nosniff rejects and which reads as a missing logo.
    location ^~ /workspace/ {
        rewrite ^/workspace/.+?/(assets/.*)$ /\$1 last;
        try_files /workspace.html =404;
    }

    # Generic Topic pages require the same published metadata as dedicated pages.
    location = /topic {
        proxy_pass http://127.0.0.1:8000/api/content/topic-page/;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }

    # Dedicated topic public aliases are resolved against its stable CMS record.
    location ~ ^/topic-([a-z0-9][a-z0-9-]*)$ {
        rewrite ^/topic-([a-z0-9][a-z0-9-]*)$ /api/content/topic-page/\$1/ break;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
    location = /sitemap.xml {
        proxy_pass http://127.0.0.1:8000/api/content/public-sitemap/;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }

    location / {
        try_files \$uri \$uri.html \$uri/ /index.html;
    }

    location ~ /\\. {
        deny all;
    }

    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
    add_header X-Frame-Options "SAMEORIGIN" always;
}
NGINX
else
  cat > /tmp/gravitas-nginx.conf <<NGINX
server {
    listen 80;
    listen [::]:80;
    server_name $DOMAIN;

    root $DEPLOY_PATH;
    index index.html;

    location ^~ /api/ {
        client_max_body_size 260M;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        # Bound proxy waits above Gunicorn's 60s upper limit while
        # avoiding unbounded slow requests and long client stalls.
        proxy_connect_timeout 5s;
        proxy_read_timeout 70s;
        proxy_send_timeout 70s;
    }

    # Every managed Lab source file must be served by Django, not
    # the static SPA fallback (/index.html). Django enforces the
    # published snapshot and the opaque-origin sandbox CSP.
    location ^~ /lab-run/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_connect_timeout 5s;
        proxy_read_timeout 30s;
    }

    # A published Lab runs in an opaque-origin sandbox and browsers
    # fetch web fonts in CORS mode, so without this header the Lab
    # silently falls back to system type instead of DM Sans. The
    # server-wide headers are repeated because add_header here stops
    # nginx inheriting them.
    location ^~ /assets/fonts/ {
        add_header Access-Control-Allow-Origin "*" always;
        add_header X-Content-Type-Options "nosniff" always;
        add_header Referrer-Policy "strict-origin-when-cross-origin" always;
        add_header X-Frame-Options "SAMEORIGIN" always;
        try_files \$uri =404;
    }
    location ^~ /admin/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }

    location ^~ /django-static/ {
        proxy_pass http://127.0.0.1:8000;
    }

    # Public HTML is exposed at extensionless canonical URLs.
    # Preserve old bookmarks/search results, while keeping app/API routes intact.
    # Serve the home document in-place: the index module must not
    # internally redirect / to /index.html, whose canonical 301
    # otherwise loops forever back to /.
    location = / {
        proxy_pass http://127.0.0.1:8000/api/content/topic-link-page/index/;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_intercept_errors on;
        error_page 502 503 504 = @topic_link_index_fallback;
    }
    location @topic_link_index_fallback {
        default_type text/html;
        try_files /index.html =404;
    }
    location = /topics {
        proxy_pass http://127.0.0.1:8000/api/content/topic-link-page/topics/;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_intercept_errors on;
        error_page 502 503 504 = @topic_link_topics_fallback;
    }
    location @topic_link_topics_fallback {
        default_type text/html;
        try_files /topics.html =404;
    }
    location = /about {
        proxy_pass http://127.0.0.1:8000/api/content/topic-link-page/about/;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_intercept_errors on;
        error_page 502 503 504 = @topic_link_about_fallback;
    }
    location @topic_link_about_fallback {
        default_type text/html;
        try_files /about.html =404;
    }
    location = /index.html { return 301 /; }
    location = /dossiers.html { return 301 /topics; }
    location = /dossiers { return 301 /topics; }
    location = /science-evidence.html { return 301 /lab?lab=science-universe; }
    location = /science-evidence { return 301 /lab?lab=science-universe; }
    location ~ ^/([A-Za-z0-9_-]+)\.html$ { return 301 /\$1\$is_args\$args; }
    location = /account.html { return 301 /login; }
    location = /workspace.html { return 301 /workspace; }
    location = /community { try_files /community.html =404; }
    # One Forum: forum.graviquest.com. The old site copy redirects there.
    location = /forum.html { return 301 https://forum.graviquest.com/; }
    location = /forum-thread.html { return 301 https://forum.graviquest.com/; }
    location = /forum { return 301 https://forum.graviquest.com/; }
    location = /login { try_files /account.html =404; }
    location = /signup { try_files /account.html =404; }
    location = /workspace { try_files /workspace.html =404; }
    # Copy Studio is hosted only on staging; retain the normal admin workspace.
    location = /workspace/core/copy-studio { return 302 /workspace/core/admin; }
    location = /workspace/core/copy-studio/ { return 302 /workspace/core/admin; }
    location = /workspace/core/visual-editor { return 302 /workspace/core/admin; }
    location = /workspace/core/visual-editor/ { return 302 /workspace/core/admin; }

    # The shell is one file served under every /workspace/* path, so a
    # relative asset href inside it resolves to a nested path that this
    # same catch-all would answer with the HTML. Send those back to the
    # real file instead of handing the browser a stylesheet made of
    # markup, which nosniff rejects and which reads as a missing logo.
    location ^~ /workspace/ {
        rewrite ^/workspace/.+?/(assets/.*)$ /\$1 last;
        try_files /workspace.html =404;
    }

    # Generic Topic pages require the same published metadata as dedicated pages.
    location = /topic {
        proxy_pass http://127.0.0.1:8000/api/content/topic-page/;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }

    # Dedicated topic public aliases are resolved against its stable CMS record.
    location ~ ^/topic-([a-z0-9][a-z0-9-]*)$ {
        rewrite ^/topic-([a-z0-9][a-z0-9-]*)$ /api/content/topic-page/\$1/ break;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
    location = /sitemap.xml {
        proxy_pass http://127.0.0.1:8000/api/content/public-sitemap/;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }

    location / {
        try_files \$uri \$uri.html \$uri/ /index.html;
    }

    location ~ /\\. {
        deny all;
    }

    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
    add_header X-Frame-Options "SAMEORIGIN" always;
}
NGINX
fi

$SUDO mv /tmp/gravitas-nginx.conf /etc/nginx/sites-available/gravitas
$SUDO ln -sfn /etc/nginx/sites-available/gravitas /etc/nginx/sites-enabled/gravitas
$SUDO rm -f /etc/nginx/sites-enabled/default

$SUDO nginx -t
$SUDO systemctl enable --now nginx
$SUDO systemctl reload nginx

$SUDO ufw allow "$SSH_PORT/tcp"
$SUDO ufw allow 80/tcp
$SUDO ufw allow 443/tcp
$SUDO ufw --force enable
