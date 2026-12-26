<#
 .SYNOPSIS
  Runs the whole product on your own computer so you can try it. Needs only Docker Desktop.

 .DESCRIPTION
  .\demo.ps1            start the demo (about 5 minutes the first time) and show sign-up codes here
  .\demo.ps1 -Finalize  start with finalize and live numbering available (an owner turns live on in Settings)
  .\demo.ps1 -CaWorkspace  start with the client view for accountants on, and a made-up accountant (ca@example.com)
  .\demo.ps1 -Gstr2b    start with GSTR-2B matching switched on (Purchase invoices > Match with GSTR-2B; #597)
  .\demo.ps1 -Account   start with Settings > Your data (download all your data, #699) on
  .\demo.ps1 -Payments  start with payments received, money owed, reminders and the UPI QR on (#599); combine with -Finalize
  .\demo.ps1 -Signature  start with the optional invoice signature on (Settings > Invoice signature); combine with -Finalize
  .\demo.ps1 -Logo     start with the optional invoice logo on (Settings > Invoice logo); combine with -Finalize
  .\demo.ps1 -Payouts   start with reading Meesho payment files on (API only for now; #647)
  .\demo.ps1 reminders [YYYY-MM-DD]  turn the due-date reminder emails on and send them now, as if today were that date (#616)
  .\demo.ps1 closures remind|erase  a closing business gets its 7-day reminder, or is erased, now (#699; start with -Account)
  .\demo.ps1 stop       stop it and forget everything it held
  .\demo.ps1 codes      show the sign-up codes again (Ctrl+C leaves the demo running)
  .\demo.ps1 check      quick health check: is each piece up, and does the page answer
  .\demo.ps1 logs       save what every piece printed into demo-logs.txt (send that file if something fails)
  .\demo.ps1 status     list what the demo server made of your uploaded files
  .\demo.ps1 upload amazon demo\samples\demo-orders-good.csv    upload a file without the browser
  .\demo.ps1 tool <args>   other helper commands (see docs\LOCAL_DEMO.md)

  If Windows says scripts are disabled, start it like this instead:
      powershell -ExecutionPolicy Bypass -File .\demo.ps1
  Run .\demo.ps1 again after every git pull: it rebuilds from the files you have and starts clean.
  Made-up data only. Nothing here touches AWS or real tax data. See docs\LOCAL_DEMO.md.
#>
param(
    [Parameter(Position = 0)][string]$Command = "start",
    [Parameter(Position = 1, ValueFromRemainingArguments = $true)][string[]]$Rest,
    [switch]$Finalize,
    [switch]$Gstr2b,
    [switch]$CaWorkspace,
    [switch]$Payments,
    [switch]$Signature,
    [switch]$Logo,
    [switch]$Payouts,
    [switch]$Account
)

Set-Location -Path $PSScriptRoot
$Url = "http://localhost:5173"
$Compose = @("compose", "-f", "docker-compose.demo.yml")

function Say($text, $color = "White") { Write-Host $text -ForegroundColor $color }
function Stop-Here($what, $fix) {
    Write-Host ""
    Say "The demo could not start: $what" Red
    Say $fix Yellow
    Say "More help: docs\LOCAL_DEMO.md, section 'If it does not open'." Yellow
    exit 1
}
function Dc { & docker @Compose @args }

function Test-Docker {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Stop-Here "Docker is not installed." "Install Docker Desktop for Windows (https://www.docker.com/products/docker-desktop/), start it, then run this again."
    }
    & docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        Stop-Here "Docker is installed but not running." "Open Docker Desktop and wait until it says 'Engine running' (the whale icon stops moving), then run this again."
    }
}

function Test-Port($port) {
    $busy = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    return [bool]$busy
}

function Wait-Open {
    Say "Waiting for the web page to answer..." Gray
    for ($i = 0; $i -lt 90; $i++) {
        try {
            $r = Invoke-WebRequest -UseBasicParsing -Uri "$Url/api/v1/health" -TimeoutSec 3
            if ($r.StatusCode -eq 200) { return }
        } catch { }
        Start-Sleep -Seconds 2
    }
    Stop-Here "The page did not answer within 3 minutes." "Run '.\demo.ps1 stop', then '.\demo.ps1' again. If it repeats, send us the output of: docker compose -f docker-compose.demo.yml logs api web"
}

switch ($Command.ToLower()) {
    "start" {
        Test-Docker
        Say "Starting the demo. The first time this downloads and builds things and can take 5 to 10 minutes." Cyan
        Dc down -v --remove-orphans *> $null   # every start is a clean one: sign-in lives in memory
        if (Test-Port 5173) {
            Stop-Here "Port 5173 is already used by another program on this computer." "Close the other program (often another 'npm run dev' or 'vite' window), or restart the computer, then run this again."
        }
        if (Test-Port 5174) {
            Stop-Here "Port 5174 is already used by another program on this computer." "Close the other program (often another 'npm run dev:team' window), or restart the computer, then run this again."
        }
        Dc up -d --build --wait api web codes renderer
        if ($LASTEXITCODE -ne 0) {
            Stop-Here "Docker could not build or start the demo." "Look at the red lines above. Common causes: no internet while building, or Docker Desktop is out of disk space or memory. Then run '.\demo.ps1 stop' and try again."
        }
        Dc run --rm seed
        if ($LASTEXITCODE -ne 0) { Stop-Here "Setting up the demo business failed." "Run '.\demo.ps1 stop' and try again." }
        Wait-Open
        if ($Finalize) {
            Get-Content -Raw "demo\enable-finalize.sql" | Dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 *> $null
            if ($LASTEXITCODE -ne 0) { Stop-Here "Switching finalize on failed." "Run '.\demo.ps1 stop' and start again without -Finalize." }
            Say "Finalize and live numbering are available in this demo only." Yellow
            Say "To issue live numbers (INV/YY-MM/000001): Settings > Invoice numbering > Turn on live numbering." Yellow
            Say "For live invoices to GST-registered buyers, first answer the e-invoicing question in Settings > Company > Turnover and e-invoicing." Yellow
        }
        if ($CaWorkspace) {
            Get-Content -Raw "demo\enable-ca-workspace.sql" | Dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 *> $null
            if ($LASTEXITCODE -ne 0) { Stop-Here "Switching the client view on failed." "Run '.\demo.ps1 stop' and start again without -CaWorkspace." }
            Dc run --rm seed python demo/seed_ca.py http://api:8000
            if ($LASTEXITCODE -ne 0) { Stop-Here "Adding the demo accountant failed." "Run '.\demo.ps1 stop' and try again." }
            Say "The client view for accountants is on in this demo only." Yellow
            Say "Sign in as ca@example.com (password Seven-Lamps-42!) and open Your businesses > Open client view, or go to /clients." Yellow
        }
        if ($Gstr2b) {
            Get-Content -Raw "demo\enable-gstr2b.sql" | Dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 *> $null
            if ($LASTEXITCODE -ne 0) { Stop-Here "Switching GSTR-2B matching on failed." "Run '.\demo.ps1 stop' and start again without -Gstr2b." }
            Say "GSTR-2B matching is on in this demo only." Yellow
            Say "Open Purchase invoices > Match with GSTR-2B and upload demo\samples\gstr2b-sample.json (made-up data)." Yellow
            Say "To see a match, first confirm a purchase bill from supplier 19DEMOS1111S1Z1, number SUP-1, dated 03-07-2026, taxable 300, CGST 27, SGST 27." Yellow
        }
        if ($Payouts) {
            Get-Content -Raw "demo\enable-payouts.sql" | Dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 *> $null
            if ($LASTEXITCODE -ne 0) { Stop-Here "Switching payout files on failed." "Run '.\demo.ps1 stop' and start again without -Payouts." }
            Say "Reading Meesho payment files is on in this demo only (#647)." Yellow
            Say "There is no screen yet: the next part adds the Payouts page. The API is under /api/v1/b/{id}/payouts." Yellow
        }
        if ($Account) {
            Get-Content -Raw "demo\enable-account.sql" | Dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 *> $null
            if ($LASTEXITCODE -ne 0) { Stop-Here "Switching Your data on failed." "Run '.\demo.ps1 stop' and start again without -Account." }
            Say "Download all your data and Close this business are on in this demo only: Settings > Your data (owner)." Yellow
        }
        if ($Payments) {
            Get-Content -Raw "demo\enable-payments.sql" | Dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 *> $null
            if ($LASTEXITCODE -ne 0) { Stop-Here "Switching payments on failed." "Run '.\demo.ps1 stop' and start again without -Payments." }
            Say "Payments are on in this demo only: Record payment on an issued invoice, Sell > Money owed, Send reminder," Yellow
            Say "and Settings > Payments for the UPI QR on invoices issued after you save it." Yellow
        }
        if ($Signature) {
            Get-Content -Raw "demo\enable-signature.sql" | Dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 *> $null
            if ($LASTEXITCODE -ne 0) { Stop-Here "Switching the invoice signature on failed." "Run '.\demo.ps1 stop' and start again without -Signature." }
            Say "The invoice signature is on in this demo only: Settings > Invoice signature. It prints on documents finalized after you save it." Yellow
        }
        if ($Logo) {
            Get-Content -Raw "demo\enable-logo.sql" | Dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 *> $null
            if ($LASTEXITCODE -ne 0) { Stop-Here "Switching the invoice logo on failed." "Run '.\demo.ps1 stop' and start again without -Logo." }
            Say "The invoice logo is on in this demo only: Settings > Invoice logo. It prints on documents finalized after you save it." Yellow
        }
        Write-Host ""
        Say "==================================================================" Green
        Say "  The demo is ready.  Open this in your browser:" Green
        Say ""
        Say "      $Url" White
        Say ""
        Say "  Ready-made account (a made-up business, Demo Traders):" Green
        Say "      email:     demo@example.com" White
        Say "      password:  Seven-Lamps-42!" White
        Say ""
        Say "  Or sign up as yourself: the 6-digit code appears right here." Green
        Say "  Sample files to upload are in the folder:  demo\samples" Green
        Say "  Stop it with:  .\demo.ps1 stop      (Ctrl+C below only stops this code list)" Green
        Say "==================================================================" Green
        Write-Host ""
        Dc logs -f --no-log-prefix --tail 0 codes
    }
    "stop" { Test-Docker; Dc --profile emulator down -v --remove-orphans; Say "The demo is stopped and its data is gone." Green }
    "emulator" {
        # The local AWS emulator only, usage reporting off (docs/AWS_EMULATOR.md). The first build takes about 2.5 hours and needs 14 GB of memory for Docker.
        Test-Docker
        New-Item -ItemType Directory -Force -Path build\emulator | Out-Null
        Dc --profile emulator up -d --build emulator
        if ($LASTEXITCODE -ne 0) { Say "Docker could not build or start the emulator (it needs about 30 GB of Docker disk and 14 GB of memory)." Red; exit 1 }
        Say "The AWS emulator is starting on https://127.0.0.1:9297 (this computer only). Next steps: docs/AWS_EMULATOR.md" Green
    }
    "reminders" {
        Test-Docker
        Get-Content demo\enable-due-reminders.sql -Raw | Dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 | Out-Null
        if ($LASTEXITCODE -ne 0) { Stop-Here "Switching the due-date reminders on failed." "Is the demo running? Start it with .\demo.ps1 first." }
        Dc exec -T api python demo/run_due_reminders.py @Rest
        if ($LASTEXITCODE -ne 0) { Stop-Here "Sending the due-date reminders failed." "Run '.\demo.ps1 logs' and send demo-logs.txt." }
        Say "The reminder emails (if any return is due in 3 days or fewer, or overdue by up to 7 days) are printed by: .\demo.ps1 codes" Green
    }
    "closures" {
        Test-Docker
        $what = if ($Rest.Count -gt 0) { $Rest[0] } else { "" }
        if ($what -ne "remind" -and $what -ne "erase") { Stop-Here "Say what to do: .\demo.ps1 closures remind   or   .\demo.ps1 closures erase" "Close a business in Settings first (start the demo with -Account)." }
        Get-Content "demo\closures-$what.sql" -Raw | Dc exec -T db psql -U postgres -d saas -v ON_ERROR_STOP=1 | Out-Null
        if ($LASTEXITCODE -ne 0) { Stop-Here "Moving the erase date failed." "Is the demo running? Start it with .\demo.ps1 -Account first." }
        Dc exec -T api python demo/run_account_closures.py
        if ($LASTEXITCODE -ne 0) { Stop-Here "Running the closed-business task failed." "Run '.\demo.ps1 logs' and send demo-logs.txt." }
        Say "The emails (reminder, or erased plus the support copy) are printed by: .\demo.ps1 codes" Green
    }
    "codes" { Test-Docker; Dc logs -f --no-log-prefix --tail 50 codes }  # the codes already printed, then new ones
    "check" {
        Test-Docker
        Dc ps
        for ($i = 0; $i -lt 3; $i++) {
            try {
                $sw = [Diagnostics.Stopwatch]::StartNew()
                $r = Invoke-WebRequest -UseBasicParsing -Uri "$Url/api/v1/health" -TimeoutSec 5
                Say ("page and API through it: HTTP {0} in {1} ms" -f $r.StatusCode, $sw.ElapsedMilliseconds) Green
            } catch { Say "page did not answer within 5 s" Red }
        }
        docker stats --no-stream --format "{{.Name}}: cpu {{.CPUPerc}}, memory {{.MemUsage}}" (Dc ps -q)
        # The same question from inside the web container, which skips Docker's port forwarding.
        Dc exec -T web wget -q -T 5 -O /dev/null http://127.0.0.1:5173/api/v1/health
        if ($LASTEXITCODE -eq 0) { Say "inside the web container, page and API through it: OK" Green } else { Say "inside the web container: no answer within 5 s" Red }
    }
    "logs" {
        Test-Docker
        & { Get-Date -Format u; "folder: $PSScriptRoot"; ""; Dc ps -a; ""; Dc logs --no-color --timestamps } *> demo-logs.txt
        Say "Saved demo-logs.txt (made-up data only). Send that file, plus a screenshot of the browser error." Green
    }
    "status" { Test-Docker; Dc run --rm tool status }
    "upload" { Test-Docker; $inside = $Rest | ForEach-Object { $_ -replace '\\', '/' }; Dc run --rm tool upload @inside }
    "tool" { Test-Docker; $inside = $Rest | ForEach-Object { $_ -replace '\\', '/' }; Dc run --rm tool @inside }
    default { Get-Help $PSCommandPath -Detailed }
}
