# Captures the video Apollo sends and reports, per client, bursts and key frames (see analyze_video.py).
# Run in an elevated PowerShell while a client is streaming. Needs Python 3.
# Note: this removes any pktmon filters you have set.
param(
    [int]$Seconds = 30,
    [int]$VideoPort = 47998,
    [string]$OutDir = "$env:TEMP\apollo-capture"
)

New-Item -ItemType Directory -Force $OutDir | Out-Null
pktmon filter remove | Out-Null
pktmon filter add video -p $VideoPort | Out-Null
pktmon start --capture --comp nics --pkt-size 128 --file-size 512 --file-name "$OutDir\video.etl" | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'pktmon could not start: run elevated, and stop any other capture' }
try { Start-Sleep $Seconds }
finally {
    pktmon stop | Out-Null
    pktmon filter remove | Out-Null
}
pktmon etl2pcap "$OutDir\video.etl" --out "$OutDir\video.pcapng" | Out-Null
python "$PSScriptRoot\analyze_video.py" "$OutDir\video.pcapng" $VideoPort
