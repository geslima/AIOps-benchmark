#!/usr/bin/env bash
set -euo pipefail

LOAD_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$LOAD_DIR")"
OUTPUT="${OUTPUT:-$LOAD_DIR/data.json}"
AIRPORTS="${AIRPORTS:-30}"
FLIGHTS="${FLIGHTS:-2000}"
BOOKINGS="${BOOKINGS:-2000}"
PREFIXES="${PREFIXES:-40}"
export KUBECONFIG="${KUBECONFIG:-$REPO_DIR/ansible/artifacts/kubeconfig}"

for name in AIRPORTS FLIGHTS BOOKINGS PREFIXES; do
  [[ "${!name}" =~ ^[1-9][0-9]*$ ]] || { printf 'ERROR: %s must be a positive whole number\n' "$name" >&2; exit 1; }
done
command -v kubectl >/dev/null 2>&1 || { printf 'ERROR: kubectl is needed\n' >&2; exit 1; }

QUERY="
select json_build_object(
  'airports', (
    select json_agg(code order by code)
    from (
      select rtrim(departure_airport) as code
      from postgres_air.flight
      group by departure_airport
      order by count(*) desc, departure_airport
      limit $AIRPORTS
    ) busiest),
  'flights', (
    select json_agg(flight_id order by flight_id)
    from (
      select flight_id
      from postgres_air.flight
      order by md5(flight_id::text)
      limit $FLIGHTS
    ) sample),
  'bookings', (
    select json_agg(booking_ref order by booking_ref)
    from (
      select booking_ref
      from postgres_air.booking
      order by md5(booking_ref)
      limit $BOOKINGS
    ) sample),
  'lastNamePrefixes', (
    select json_agg(prefix order by prefix)
    from (
      select prefix
      from (
        select upper(left(last_name, 4)) as prefix
        from postgres_air.passenger
        where length(last_name) >= 4
        group by 1
        having count(*) between 1 and 10
      ) rare
      where prefix ~ '^[A-Z]{4}$'
      order by md5(prefix)
      limit $PREFIXES
    ) sample)
)"

printf '==> Reading the load data from postgres_air (a few seconds; the last-name prefixes need a pass over the passenger table)\n'
kubectl exec --namespace postgres postgres-0 --container postgres -- \
  psql --username postgres --dbname postgres_air --set ON_ERROR_STOP=1 --tuples-only --no-align --command "$QUERY" \
  | python3 -c 'import json, sys; data = json.load(sys.stdin); json.dump(data, sys.stdout, indent=1); print()' \
  >"$OUTPUT.part"
mv "$OUTPUT.part" "$OUTPUT"

python3 - "$OUTPUT" <<'EOF'
import json, sys
data = json.load(open(sys.argv[1]))
for key, values in data.items():
    if not values:
        sys.exit(f"ERROR: no {key} in {sys.argv[1]}")
    print(f"    {key}: {len(values)}")
EOF
printf '==> Written to %s\n' "$OUTPUT"
