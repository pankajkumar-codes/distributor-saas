#!/usr/bin/env bash
# The whole product on your own computer, for trying a milestone by hand. Needs only Docker.
# Mac and Linux twin of demo.ps1 (Windows); `make demo` calls this.
#   ./demo.sh            start (about 5 minutes the first time) and show sign-up codes here
#   ./demo.sh --finalize start with finalize and live numbering available (an owner turns live on in Settings)
#   ./demo.sh --ca-workspace  start with the client view for accountants on, and a made-up accountant (ca@example.com)
#   ./demo.sh --gstr2b   start with GSTR-2B matching switched on (Purchase invoices > Match with GSTR-2B; #597)
#   ./demo.sh --account  start with Settings > Your data (download all your data, #699) on
#   ./demo.sh --payments start with payments received, money owed, reminders and the UPI QR on (#599); combine with --finalize
#   ./demo.sh --signature  start with the optional invoice signature on (Settings > Invoice signature); combine with --finalize
#   ./demo.sh --logo     start with the optional invoice logo on (Settings > Invoice logo); combine with --finalize
#   ./demo.sh --payouts  start with reading Meesho payment files on (API only for now; #647)
#   ./demo.sh reminders [YYYY-MM-DD]  turn the due-date reminder emails on and send them now, as if today were that date (#616)
#   ./demo.sh closures remind|erase  a closing business gets its 7-day reminder, or is erased, now (#699; start with --account)
#   ./demo.sh stop       stop it and forget everything it held
#   ./demo.sh codes      show the sign-up codes again (Ctrl+C leaves the demo running)
#   ./demo.sh check      quick health check: is each piece up, and does the page answer
#   ./demo.sh logs       save what every piece printed into demo-logs.txt (send that file if something fails)
#   UVICORN_LOG_LEVEL=debug ./demo.sh    start with a more detailed API log
#   ./demo.sh status     what the demo server made of your uploaded files
#   ./demo.sh upload amazon demo/samples/demo-orders-good.csv
#   ./demo.sh tool <args>
#   ./demo.sh emulator   start the local AWS emulator only (usage reporting off), for the practice Terraform apply
#                        and make emulator-smoke (docs/AWS_EMULATOR.md). The first build takes about 2.5 hours and needs 14 GB of memory for Docker.
# Run ./demo.sh again after every git pull: it rebuilds from the files you have and starts clean.
# If something fails, run ./demo.sh logs and send demo-logs.txt. Made-up data only. See docs/LOCAL_DEMO.md.
set -uo pipefail
cd "$(dirname "$0")"
URL="http://localhost:5173"
dc() { docker compose -f docker-compose.demo.yml "$@"; }
die() { printf '\nThe demo could not start: %s\n%s\nMore help: docs/LOCAL_DEMO.md, section "If it does not open".\n' "$1" "$2" >&2; exit 1; }

check_docker() {
  command -v docker >/dev/null 2>&1 || die "Docker is not installed." "Install Docker Desktop (Mac) or Docker Engine (Linux), start it, then run this again."
  docker info >/dev/null 2>&1 || die "Docker is installed but not running." "Open Docker Desktop and wait until it says the engine is running, then run this again."
}

warn_slow_disk() {
  case "$PWD" in
    /mnt/[a-z]/*) printf '\nNote: this folder is on the Windows disk (%s), which is slow from WSL. It works, but builds are slow and\nanything that waits on the disk can be late. Faster: clone the project inside Ubuntu (cd ~ && git clone ...) and run it from there.\n\n' "$PWD" ;;
  esac
}

port_busy() {
  if command -v lsof >/dev/null 2>&1; then lsof -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1
  elif command -v ss >/dev/null 2>&1; then ss -ltn "sport = :$1" 2>/dev/null | grep -q LISTEN
  else return 1; fi
}

wait_open() {
  echo "Waiting for the web page to answer..."
  for _ in $(seq 90); do
    if curl -fsS "$URL/api/v1/health" >/dev/null 2>&1; then return 0; fi
    sleep 2
  done
  die "The page did not answer within 3 minutes." "Run './demo.sh stop', then './demo.sh' again. If it repeats, look at: docker compose -f docker-compose.demo.yml logs api web"
}

FINALIZE=0
PAYMENTS=0
GSTR2B=0
CA_WORKSPACE=0
SIGNATURE=0
LOGO=0
PAYOUTS=0
ACCOUNT=0
for arg in "$@"; do
  [ "$arg" = "--finalize" ] && FINALIZE=1
  [ "$arg" = "--payments" ] && PAYMENTS=1
  [ "$arg" = "--gstr2b" ] && GSTR2B=1
  [ "$arg" = "--ca-workspace" ] && CA_WORKSPACE=1
  [ "$arg" = "--signature" ] && SIGNATURE=1
  [ "$arg" = "--logo" ] && LOGO=1
  [ "$arg" = "--payouts" ] && PAYOUTS=1
  [ "$arg" = "--account" ] && ACCOUNT=1
done
cmd="${1:-start}"
case "$cmd" in --finalize|--payments|--gstr2b|--ca-workspace|--signature|--logo|--payouts|--account) cmd=start ;; esac

case "$cmd" in
  start)
    check_docker
    warn_slow_disk
    echo "Starting the demo. The first time this downloads and builds things and can take 5 to 10 minutes."
    dc down -v --remove-orphans >/dev/null 2>&1   # every start is a clean one: sign-in lives in memory
    port_busy 5173 && die "Port 5173 is already used by another program on this computer." "Close the other program (often another 'npm run dev' or 'vite'), then run this again."
    port_busy 5174 && die "Port 5174 is already used by another program on this computer." "Close the other program (often another 'npm run dev:team'), then run this again."
    dc up -d --build --wait api web codes renderer || die "Docker could not build or start the demo." "Look at the lines above. Common causes: no internet while building, or Docker is out of disk space or memory."
    dc run --rm seed || die "Setting up the demo business failed." "Run './demo.sh stop' and try again."
    wait_open
    if [ "$FINALIZE" = 1 ]; then
      dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 < demo/enable-finalize.sql >/dev/null \
        || die "Switching finalize on failed." "Run './demo.sh stop' and start again without --finalize, or send demo-logs.txt."
      printf '\nFinalize and live numbering are available in this demo only.\nTo issue live numbers (INV/YY-MM/000001): Settings > Invoice numbering > Turn on live numbering.\nFor live invoices to GST-registered buyers, first answer the e-invoicing question in Settings > Company > Turnover and e-invoicing.\n'
    fi
    if [ "$CA_WORKSPACE" = 1 ]; then
      dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 < demo/enable-ca-workspace.sql >/dev/null \
        || die "Switching the client view on failed." "Run './demo.sh stop' and start again without --ca-workspace, or send demo-logs.txt."
      dc run --rm seed python demo/seed_ca.py http://api:8000 \
        || die "Adding the demo accountant failed." "Run './demo.sh stop' and start again, or send demo-logs.txt."
      printf '\nThe client view for accountants is on in this demo only.\nSign in as ca@example.com (password Seven-Lamps-42!) and open Your businesses > Open client view, or go to /clients.\n'
    fi
    if [ "$GSTR2B" = 1 ]; then
      dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 < demo/enable-gstr2b.sql >/dev/null \
        || die "Switching GSTR-2B matching on failed." "Run './demo.sh stop' and start again without --gstr2b, or send demo-logs.txt."
      printf '\nGSTR-2B matching is on in this demo only.\nOpen Purchase invoices > Match with GSTR-2B and upload demo/samples/gstr2b-sample.json (made-up data).\nTo see a match, first confirm a purchase bill from supplier 19DEMOS1111S1Z1, number SUP-1, dated 03-07-2026, taxable 300, CGST 27, SGST 27.\n'
    fi
    if [ "$PAYOUTS" = 1 ]; then
      dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 < demo/enable-payouts.sql >/dev/null \
        || die "Switching payout files on failed." "Run './demo.sh stop' and start again without --payouts, or send demo-logs.txt."
      printf '\nReading Meesho payment files is on in this demo only (#647).\nThere is no screen yet: the next part adds the Payouts page. The API is under /api/v1/b/{id}/payouts.\n'
    fi
    if [ "$ACCOUNT" = 1 ]; then
      dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 < demo/enable-account.sql >/dev/null \
        || die "Switching Your data on failed." "Run './demo.sh stop' and start again without --account, or send demo-logs.txt."
      printf '\nDownload all your data and Close this business are on in this demo only: Settings > Your data (owner).\\nClosing emails go to build/mail.jsonl; ./demo.sh codes shows them.\n'
    fi
    if [ "$PAYMENTS" = 1 ]; then
      dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 < demo/enable-payments.sql >/dev/null \
        || die "Switching payments on failed." "Run './demo.sh stop' and start again without --payments, or send demo-logs.txt."
      printf '\nPayments are on in this demo only: Record payment on an issued invoice, Sell > Money owed, Send reminder,\nand Settings > Payments for the UPI QR on invoices issued after you save it.\n'
    fi
    if [ "$SIGNATURE" = 1 ]; then
      dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 < demo/enable-signature.sql >/dev/null \
        || die "Switching the invoice signature on failed." "Run './demo.sh stop' and start again without --signature, or send demo-logs.txt."
      printf '\nThe invoice signature is on in this demo only: Settings > Invoice signature. It prints on documents finalized after you save it.\n'
    fi
    if [ "$LOGO" = 1 ]; then
      dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 < demo/enable-logo.sql >/dev/null \
        || die "Switching the invoice logo on failed." "Run './demo.sh stop' and start again without --logo, or send demo-logs.txt."
      printf '\nThe invoice logo is on in this demo only: Settings > Invoice logo. It prints on documents finalized after you save it.\n'
    fi
    cat <<MSG

==================================================================
  The demo is ready.  Open this in your browser:

      $URL

  Ready-made account (a made-up business, Demo Traders):
      email:     demo@example.com
      password:  Seven-Lamps-42!

  Or sign up as yourself: the 6-digit code appears right here.
  Sample files to upload are in the folder:  demo/samples
  Stop it with:  ./demo.sh stop      (Ctrl+C below only stops this code list)
==================================================================

MSG
    dc logs -f --no-log-prefix --tail 0 codes
    ;;
  reminders)
    check_docker
    dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 < demo/enable-due-reminders.sql >/dev/null \
      || die "Switching the due-date reminders on failed." "Is the demo running? Start it with ./demo.sh first."
    dc exec -T api python demo/run_due_reminders.py ${2:+"$2"} \
      || die "Sending the due-date reminders failed." "Run './demo.sh logs' and send demo-logs.txt."
    echo "The reminder emails (if any return is due in 3 days or fewer, or overdue by up to 7 days) are printed by: ./demo.sh codes"
    ;;
  closures)
    check_docker
    case "${2:-}" in remind|erase) ;; *) die "Say what to do: ./demo.sh closures remind   or   ./demo.sh closures erase" "Close a business in Settings first (start the demo with --account)." ;; esac
    dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 < "demo/closures-$2.sql" >/dev/null \
      || die "Moving the erase date failed." "Is the demo running? Start it with ./demo.sh --account first."
    dc exec -T api python demo/run_account_closures.py \
      || die "Running the closed-business task failed." "Run './demo.sh logs' and send demo-logs.txt."
    echo "The emails (reminder, or erased plus the support copy) are printed by: ./demo.sh codes"
    ;;
  stop) check_docker; dc --profile emulator down -v --remove-orphans && echo "The demo is stopped and its data is gone." ;;
  codes) check_docker; dc logs -f --no-log-prefix --tail 50 codes ;;   # the codes already printed, then new ones
  check)
    check_docker
    dc ps
    echo
    for n in 1 2 3; do
      curl -sS -m 5 -o /dev/null -w "from this computer, page and API through it: HTTP %{http_code} in %{time_total}s\n" "$URL/api/v1/health" || echo "from this computer: no answer within 5 s"
    done
    # Same question asked from inside the web container, which skips Docker's port forwarding. If this answers
    # but the lines above do not, the problem is between your computer and Docker, not in the demo itself.
    dc exec -T web wget -q -T 5 -O /dev/null http://127.0.0.1:5173/api/v1/health && echo "inside the web container, page and API through it: OK" || echo "inside the web container: no answer within 5 s"
    docker stats --no-stream --format "{{.Name}}: cpu {{.CPUPerc}}, memory {{.MemUsage}}" $(dc ps -q) 2>/dev/null
    dc exec -T api python -c "import urllib.request as u; print('inside the api container: HTTP', u.urlopen('http://localhost:8000/api/v1/health', timeout=5).status)" || echo "inside the api container: no answer within 5 s"
    ;;
  logs)
    check_docker
    { date -u; echo "folder: $PWD"; echo; dc ps -a; echo; dc logs --no-color --timestamps; } > demo-logs.txt 2>&1
    echo "Saved demo-logs.txt (made-up data only). Send that file, plus a screenshot of the browser error."
    ;;
  emulator)
    check_docker
    port_busy 9297 && die "Port 9297 is already used by another program on this computer." "Stop the other emulator or program, then run this again."
    echo "Starting the AWS emulator (usage reporting off). The first time this builds it from source: about 2.5 hours, 30 GB of disk and 14 GB of memory for Docker."
    mkdir -p build/emulator
    dc --profile emulator up -d --build emulator || die "Docker could not build or start the emulator." "Look at the lines above. The build needs about 30 GB of free Docker disk and 14 GB of memory for Docker (see docs/AWS_EMULATOR.md)."
    for _ in $(seq 60); do curl -fsSk https://127.0.0.1:9297/__admin/health >/dev/null 2>&1 && break; sleep 2; done
    curl -fsSk https://127.0.0.1:9297/__admin/health >/dev/null 2>&1 || die "The emulator did not answer within 2 minutes." "Look at: docker compose -f docker-compose.demo.yml --profile emulator logs emulator"
    ca="$(find build/emulator -name ca.pem 2>/dev/null | head -1)"
    printf '\nThe AWS emulator is up on https://127.0.0.1:9297 (this computer only). Next, see docs/AWS_EMULATOR.md:\n'
    printf '  export AWS_ENDPOINT_URL=https://127.0.0.1:9297 AWS_CA_BUNDLE=%s AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=ap-south-1\n' "${ca:-<the ca.pem under build/emulator>}"
    printf '  make emulator-smoke\n  terraform -chdir=infra/envs/emulator init && terraform -chdir=infra/envs/emulator apply -var ca_bundle=$AWS_CA_BUNDLE\n'
    printf 'Stop it with ./demo.sh stop.\n'
    ;;
  status) check_docker; dc run --rm tool status ;;
  upload) check_docker; shift; dc run --rm tool upload "$@" ;;
  tool) check_docker; shift; dc run --rm tool "$@" ;;
  *) sed -n 2,15p "$0" ;;
esac
