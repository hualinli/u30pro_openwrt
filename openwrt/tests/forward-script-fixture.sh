#!/bin/sh
# Run in a disposable OpenWrt container with the target Python runtime.
set -eu
source=$1
mkdir -p /var/lock
sh "$2"
sh "$2"
[ "$(grep -c '^sms-forward:' /etc/passwd)" = 1 ]

base=$(mktemp -d)
trap 'rm -rf "$base"' EXIT
chmod 755 "$base"
mkdir -m 755 /etc/sms-forward.d
trap 'rm -rf "$base" /etc/sms-forward.d' EXIT
mkdir "$base/capture"
chown sms-forward:sms-forward "$base/capture"
export MU300_FORWARD_DIR=$base/config MU300_FORWARD_RESULT=$base/result
export MU300_SMS_POOL=$base/pool MU300_SMS_BIN=/bin/false
export MU300_FORWARD_RENDERER=${source%/*}/forward-template.uc
mkdir -p "$base/pool/sim1/msg"
printf '0\n' > "$base/pool/next_id"
printf '0\n' > "$base/pool/sim1/next_id"
sed '/^case "${1:-}" in/,$d' "$source" > "$base/library"
set +u
. "$base/library"
uci() { case "$*" in *unisoc_modem.main.sim_slots*) echo 2 ;; *) return 1 ;; esac; }

cat > /etc/sms-forward.d/notify.sh <<EOF
test "\$(id -un)" = sms-forward || exit 1
test "\$(id -Gn)" = sms-forward || exit 1
test ! -e /proc/\$\$/fd/8 && test ! -e /proc/\$\$/fd/9 || exit 1
event=\$(cat)
printf '%s\n' "\$event" >> "$base/capture/bark"
printf '%s\n' "\$event" >> "$base/capture/ntfy"
EOF
chown root:sms-forward /etc/sms-forward.d/notify.sh
chmod 640 /etc/sms-forward.d/notify.sh
ln -s notify.sh /etc/sms-forward.d/link.sh
touch /etc/sms-forward.d/writable.sh
chmod 666 /etc/sms-forward.d/writable.sh
for name in ../notify.sh notify.sh/ missing.sh link.sh writable.sh; do
    reply=$(printf '{"enabled":1,"method":"script","script_name":"%s"}' "$name" | set_config)
    [ "$(printf '%s' "$reply" | jsonfilter -e '@.error')" = script_unavailable ]
done
reply=$(printf '%s' '{"enabled":1,"method":"script","script_name":"notify.sh"}' | set_config)
[ "$(printf '%s' "$reply" | jsonfilter -e '@.ok')" = 1 ]
[ "$(get_view shared | jsonfilter -e '@.config.script_name')" = notify.sh ]
(test_send shared)
[ "$(jsonfilter -i "$base/capture/bark" -e '@.kind')" = test ]
rm "$base/capture/bark" "$base/capture/ntfy"

body='验证码 "123456" \ $(literal)
第二行
'
printf 'dir: mt\nfrom: 10010\nreceived: %s\nscts: old\nsource: direct\ncoding: pdu\n\n%s\n' \
    "$(date +%s)" "$body" > "$base/pool/sim1/msg/000001"
printf '1\n' > "$base/pool/sim1/next_id"
exec 9>"$base/daemon"
exec 8>"$BASE/state.lock"
flock -x 8
select_profile shared; load_config; read_mode
process_second_sim
process_second_sim
flock -u 8
cmp "$base/capture/bark" "$base/capture/ntfy"
[ "$(wc -l < "$base/capture/bark")" = 1 ]
[ "$(jsonfilter -i "$base/capture/bark" -e '@.kind')" = sms ]
[ "$(jsonfilter -i "$base/capture/bark" -e '@.sim')" = 2 ]
[ "$(jsonfilter -i "$base/capture/bark" -e '@.from')" = 10010 ]
actual=$(ucode -e "import { readfile } from 'fs'; print(json(readfile(ARGV[0])).text, '.')" "$base/capture/bark")
[ "$actual" = "$body." ]
[ "$(status_only shared | jsonfilter -e '@.status.history[0].result')" = sent ]
! grep -Eq '123456|10010|notify.sh' "$HISTORY"

rm "$base/capture/bark" "$base/capture/ntfy"
export MU300_CALL_RUNTIME=$base/calls
event='{"id":"0123456789abcdef0123456789abcdef","card":1,"number":"+12345","labels":{"zh":"外置卡1","en":"External SIM 1","tr":"Harici SIM 1"}}'
printf '%s\n' "$event" | process_call_event
[ ! -e "$base/capture/bark" ]
reply=$(printf '%s' '{"enabled":1,"method":"script","script_name":"notify.sh","call_forward_enabled":1}' | set_config)
[ "$(printf '%s' "$reply" | jsonfilter -e '@.ok')" = 1 ]
printf '%s\n' "$event" | process_call_event
printf '%s\n' "$event" | process_call_event
cmp "$base/capture/bark" "$base/capture/ntfy"
[ "$(wc -l < "$base/capture/bark")" = 1 ]
[ "$(jsonfilter -i "$base/capture/bark" -e '@.kind')" = call ]
[ "$(jsonfilter -i "$base/capture/bark" -e '@.from')" = +12345 ]
[ "$(jsonfilter -i "$base/capture/bark" -e '@.text')" = '外置卡1：+12345 来电了' ]
[ "$(status_only shared | jsonfilter -e '@.status.history[0].kind')" = call ]
! grep -Eq '12345|外置卡' "$HISTORY"

printf '%s\n' 'exit 23' > /etc/sms-forward.d/fail.sh
chmod 644 /etc/sms-forward.d/fail.sh
script_name=fail.sh
if deliver test NMS ''; then exit 1; fi
[ "$DELIVER_RESULT" = script_failed ]
cat > /etc/sms-forward.d/slow.sh <<EOF
(sleep 17; touch "$base/capture/escaped") &
wait
EOF
chmod 644 /etc/sms-forward.d/slow.sh
script_name=slow.sh
if deliver test NMS ''; then exit 1; fi
[ "$DELIVER_RESULT" = script_timeout ]
sleep 3
[ ! -e "$base/capture/escaped" ]
echo 'PASS custom script config, SMS and call JSON, source SIM, permissions, deduplication, failure and timeout'
