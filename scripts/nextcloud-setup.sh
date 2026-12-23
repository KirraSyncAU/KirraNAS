#!/bin/sh
# KirraNAS: configure Nextcloud ONLYOFFICE + PDF viewer + OIDC SSO.
# Run inside the nextcloud container (or via docker exec) after first start.
# Usage: nextcloud-setup.sh <onlyoffice-jwt-secret> <kirranas-base-url> <oidc-client-secret>
set -e
SECRET="$1"; BASE="$2"; OIDC_SECRET="$3"
occ() { php /var/www/html/occ "$@"; }
occ app:install onlyoffice || occ app:enable onlyoffice
occ config:app:set onlyoffice DocumentServerUrl --value="http://onlyoffice:80/"
occ config:app:set onlyoffice jwt_secret --value="$SECRET"
occ app:enable files_pdfviewer || true
occ app:install user_oidc || occ app:enable user_oidc
occ user_oidc:provider KirraNAS \
  --clientid="kirranas-nextcloud" --clientsecret="$OIDC_SECRET" \
  --discoveryuri="$BASE/.well-known/openid-configuration" \
  --scope="openid profile email" --unique-uid=0 || true
echo "Nextcloud configured: ONLYOFFICE, PDF viewer, KirraNAS SSO."
