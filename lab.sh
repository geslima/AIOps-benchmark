#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C.UTF-8

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SETTINGS="$SCRIPT_DIR/ansible/elastic-settings.yml"
VM_USER="${VM_USER:-$USER}"
VM_PASSWORD=""
ELASTIC_OTLP_ENDPOINT=""
ELASTIC_API_KEY=""

log() { printf '==> %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

forget() {
  VM_PASSWORD=""
  ELASTIC_API_KEY=""
  unset VM_PASSWORD ELASTIC_API_KEY
}
trap forget EXIT

usage() {
  cat <<EOF
Usage: $0 up|down

  up    asks every question first (your sudo password on this machine, the password for the
        VMs and the Elastic settings), then runs 'lab-vms.sh create' and 'ansible-playbook site.yml'
        without further input
  down  runs 'lab-vms.sh destroy'

Run it as your own user, not with sudo. The passwords and the Elastic API key are kept in this
script's memory only, handed to lab-vms.sh and Ansible through pipes and to Ansible's
environment, never written to disk or shown on a command line, and forgotten when it ends.
EOF
}

check_tools() {
  [[ $EUID -ne 0 ]] || die "run it as your own user, without sudo; it asks for sudo when it needs it"
  local tool
  for tool in sudo ansible-playbook python3; do
    command -v "$tool" >/dev/null || die "$tool not found on this machine"
  done
}

saved_setting() {
  python3 -c 'import sys, yaml; print((yaml.safe_load(open(sys.argv[1])) or {}).get(sys.argv[2]) or "")' "$SETTINGS" "$1"
}

ask_vm_password() {
  local again
  echo
  echo "Each VM gets a user called '$VM_USER', the same name as your user here (set VM_USER to"
  echo "choose another). You log in to the VMs with your SSH key; this password is for sudo on"
  echo "the VMs and for their console."
  read -rsp "Password for $VM_USER on the VMs: " VM_PASSWORD; echo
  read -rsp "Repeat the password: " again; echo
  [[ -n "$VM_PASSWORD" ]] || die "empty password"
  [[ "$VM_PASSWORD" == "$again" ]] || die "the passwords do not match"
}

normalise_otlp_endpoint() {
  local value="$1"
  value="${value#"${value%%[![:space:]]*}"}"
  value="${value%"${value##*[![:space:]]}"}"
  [[ -n "$value" ]] || { printf ''; return 0; }
  while [[ "$value" == */ ]]; do
    value="${value%/}"
  done
  if [[ ! "$value" =~ ^https?:// ]]; then
    value="https://$value"
  fi
  [[ "$value" =~ ^https?://[A-Za-z0-9.-]+(:[0-9]+)?$ ]] \
    || die "'$value' is not a valid OTLP endpoint URL"
  if [[ ! "$value" =~ :[0-9]+$ ]]; then
    value="$value:443"
  fi
  printf '%s' "$value"
}

ask_elastic() {
  if [[ -f "$SETTINGS" ]]; then
    local saved_endpoint
    saved_endpoint="$(saved_setting elastic_otlp_endpoint)"
    ELASTIC_OTLP_ENDPOINT="$(normalise_otlp_endpoint "$saved_endpoint")"
    if [[ -n "$ELASTIC_OTLP_ENDPOINT" ]]; then
      if [[ "$ELASTIC_OTLP_ENDPOINT" != "$saved_endpoint" ]]; then
        log "Elastic OTLP endpoint from $SETTINGS normalised to: $ELASTIC_OTLP_ENDPOINT"
      else
        log "Elastic OTLP endpoint from $SETTINGS: $ELASTIC_OTLP_ENDPOINT"
      fi
    else
      log "$SETTINGS says not to send to Elastic; delete it to be asked again"
    fi
  else
    echo
    echo "Elastic managed OTLP endpoint with port (Elastic Cloud, your project, Manage, Application endpoints, OpenTelemetry),"
    echo "for example https://my-project.ingest.us-east-1.aws.elastic.cloud:443 (:443 is added if omitted)."
    echo "Leave it empty to run without Elastic."
    read -rp "Elastic OTLP endpoint (with port, e.g. :443): " ELASTIC_OTLP_ENDPOINT
    ELASTIC_OTLP_ENDPOINT="$(normalise_otlp_endpoint "$ELASTIC_OTLP_ENDPOINT")"
  fi
  [[ -n "$ELASTIC_OTLP_ENDPOINT" ]] || return 0
  echo
  echo "Elastic ingest API key for this project. It is not shown while you type and is never"
  echo "written on this machine: it is kept only on the VMs and in the cluster secret, and goes"
  echo "away when you destroy the VMs. Leave it empty to run without Elastic."
  read -rsp "Elastic ingest API key: " ELASTIC_API_KEY; echo
  [[ -n "$ELASTIC_API_KEY" ]] || ELASTIC_OTLP_ENDPOINT=""
}

up() {
  check_tools
  cd "$SCRIPT_DIR"
  log "All the questions come now; after them the lab builds on its own, which takes a little over half an hour."
  echo "Your password on this machine, for lab-vms.sh:"
  sudo -v
  ask_vm_password
  ask_elastic
  echo
  log "Creating the VMs"
  printf '%s\n' "$VM_PASSWORD" | sudo VM_USER="$VM_USER" "$SCRIPT_DIR/lab-vms.sh" create
  echo
  log "Installing Kubernetes, the add-ons, PostgreSQL, the OpenTelemetry operator and the application"
  cd "$SCRIPT_DIR/ansible"
  printf '%s' "$VM_PASSWORD" | LAB_ELASTIC_GIVEN=yes \
    LAB_ELASTIC_OTLP_ENDPOINT="$ELASTIC_OTLP_ENDPOINT" \
    LAB_ELASTIC_API_KEY="$ELASTIC_API_KEY" \
    ansible-playbook site.yml --become-password-file -
  echo
  log "The lab is ready. kubectl: export KUBECONFIG=$SCRIPT_DIR/ansible/artifacts/kubeconfig"
}

down() {
  check_tools
  cd "$SCRIPT_DIR"
  sudo "$SCRIPT_DIR/lab-vms.sh" destroy
}

case "${1:-}" in
  up) up ;;
  down) down ;;
  *) usage; exit 1 ;;
esac
