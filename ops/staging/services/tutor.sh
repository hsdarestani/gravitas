#!/usr/bin/env bash
# Provision independent Tutor state after checking staging host identity and capacity.
set -euo pipefail
umask 077
mode=${1:-}
host_type=${2:-dedicated}
case "$mode" in preflight|config|launch|bridge) ;; *) echo 'Usage: tutor.sh preflight|config|launch|bridge [dedicated|shared]' >&2; exit 2 ;; esac
test "$(id -u)" = 0

case "$host_type" in
  dedicated)
    test "$(cat /etc/graviquest-staging-services)" = 'dedicated-staging-services'
    for service in gravitas-backend.service gravitas-backend-staging.service gravitas-workspace-staging.service; do
      test "$(systemctl show -p LoadState --value "$service")" = not-found
    done
    ;;
  shared)
    service=gravitas-workspace-staging
    test "$(cat "/etc/$service/created-by")" = "$service"
    test "$(systemctl show "$service" -p FragmentPath --value)" = "/etc/systemd/system/$service.service"
    test "$(readlink "/etc/nginx/sites-enabled/$service")" = "/etc/nginx/sites-available/$service"
    grep -Fq 'server_name staging.graviquest.com;' "/etc/nginx/sites-available/$service"
    ;;
  *) exit 2 ;;
esac

if [ "$mode" != bridge ]; then
  awk '$1 == "MemTotal:" || $1 == "MemAvailable:" {print $1, $2 " KiB"}' /proc/meminfo
  test "$(nproc)" -ge 4
  # The shared host must have enough spare memory for an independent Tutor startup.
  awk '$1 == "MemTotal:" {total = $2} $1 == "MemAvailable:" {available = $2}
       END {exit !(total >= 24*1024*1024 && available >= 12*1024*1024)}' /proc/meminfo
  test "$(df -Pk /var/lib | awk 'NR == 2 {print $4}')" -ge "$((40*1024*1024))"
fi
docker compose version
if [ "$mode" = preflight ]; then exit; fi

root=/var/lib/graviquest-staging/tutor
venv=/opt/graviquest-staging/tutor-22.0.2
if [ "$mode" != bridge ]; then
  install -d -m 0700 "$root" "$venv"
  python3 -m venv "$venv"
  "$venv/bin/pip" --disable-pip-version-check install -q tutor==22.0.2 tutor-indigo==22.0.0 tutor-mfe==22.1.0
fi

tutor() {
  env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$root" TUTOR_ROOT="$root" "$venv/bin/tutor" "$@" </dev/null
}
if [ "$mode" != bridge ]; then
  tutor config save \
    --set LMS_HOST=learn-staging.graviquest.com \
    --set CMS_HOST=studio-staging.graviquest.com \
    --set MFE_HOST=apps.learn-staging.graviquest.com \
    --set 'PLATFORM_NAME=GraviQuest Staging' --set CONTACT_EMAIL=learn-admin@example.test \
    --set ENABLE_HTTPS=true --set ENABLE_WEB_PROXY=false \
    --set CADDY_HTTP_PORT=127.0.0.1:8182 --set LOCAL_PROJECT_NAME=graviquest_stage_openedx \
    --set OPENEDX_COMMON_VERSION=release/verawood.1 \
    --set RUN_SMTP=false --set SMTP_HOST=mailpit-staging --set SMTP_PORT=1025
  tutor plugins enable indigo mfe
  tutor config save
fi

if [ "$mode" = launch ]; then
  # The stage SMTP capture must already be reachable on the Tutor project network.
  tutor local launch -I -p
  tutor local do settheme indigo
fi

if [[ "$mode" == launch || "$mode" == bridge ]]; then
  test "$(tutor config printvalue LOCAL_PROJECT_NAME)" = graviquest_stage_openedx
  test "$(tutor config printvalue LMS_HOST)" = learn-staging.graviquest.com
  test "$(tutor config printvalue CMS_HOST)" = studio-staging.graviquest.com
  for fqdn in learn-staging.graviquest.com studio-staging.graviquest.com; do
    curl --noproxy '*' -fsS --max-time 10 -H "Host: $fqdn" -H 'X-Forwarded-Proto: https' \
      http://127.0.0.1:8182/heartbeat >/dev/null
  done

  tutor local run lms ./manage.py lms manage_user gravitas_staging_bridge bridge@example.test --unusable-password >/dev/null
  tutor local run lms ./manage.py lms shell -c \
    "from django.contrib.auth import get_user_model; get_user_model().objects.filter(username='gravitas_staging_bridge').update(is_staff=True)" >/dev/null

  env_file="$root/gravitas-bridge.env"
  test ! -L "$env_file"
  app_exists=$(tutor local run lms ./manage.py lms shell -c \
    "from oauth2_provider.models import Application; print('YES' if Application.objects.filter(name='gravitas-staging-bridge', user__username='gravitas_staging_bridge').exists() else 'NO')" | tail -n 1 | tr -d '\r')
  if [ -e "$env_file" ]; then
    test "$(stat -c '%u:%a' "$env_file")" = 0:600
    stage_id=$(sed -n 's/^GQ_STAGING_OPENEDX_CLIENT_ID=//p' "$env_file")
    stage_secret=$(sed -n 's/^GQ_STAGING_OPENEDX_CLIENT_SECRET=//p' "$env_file")
    [[ "$stage_id" =~ ^gq-stage-[a-f0-9]{32}$ && "$stage_secret" =~ ^[a-f0-9]{96}$ ]]
  else
    test "$app_exists" = NO
    stage_id="gq-stage-$(openssl rand -hex 16)"
    stage_secret=$(openssl rand -hex 48)
    temp=$(mktemp "$root/.bridge-env.XXXXXX")
    trap 'rm -f -- "$temp"' EXIT
    printf '%s\n' 'GQ_STAGING_OPENEDX_ENABLED=1' \
      "GQ_STAGING_OPENEDX_CLIENT_ID=$stage_id" \
      "GQ_STAGING_OPENEDX_CLIENT_SECRET=$stage_secret" > "$temp"
    mv -T -- "$temp" "$env_file"
  fi
  case "$app_exists" in
    NO)
      tutor local run lms ./manage.py lms create_dot_application \
        gravitas-staging-bridge gravitas_staging_bridge \
        --grant-type client-credentials --skip-authorization --scopes 'read,write,email,profile,user_id' \
        --client-id "$stage_id" --client-secret "$stage_secret" >/dev/null
      ;;
    YES) ;;
    *) exit 1 ;;
  esac
  printf 'Staging bridge configuration is ready at %s\n' "$env_file"
fi
