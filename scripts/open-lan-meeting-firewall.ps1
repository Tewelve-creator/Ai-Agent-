#Requires -RunAsAdministrator
# 局域网视频会议：放行 Vite HTTPS / Coturn，并把当前 WLAN 尽量设为专用网络
$ErrorActionPreference = "Stop"

$rules = @(
  @{ Name = "AIOffice Vite HTTPS 5173"; Proto = "TCP"; Port = "5173" },
  @{ Name = "AIOffice Coturn 3478 TCP"; Proto = "TCP"; Port = "3478" },
  @{ Name = "AIOffice Coturn 3478 UDP"; Proto = "UDP"; Port = "3478" },
  @{ Name = "AIOffice Coturn Relay UDP"; Proto = "UDP"; Port = "49160-49200" }
)

foreach ($r in $rules) {
  Get-NetFirewallRule -DisplayName $r.Name -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction SilentlyContinue
  New-NetFirewallRule -DisplayName $r.Name -Direction Inbound -Action Allow -Protocol $r.Proto -LocalPort $r.Port -Profile Any | Out-Null
  Write-Host "OK $($r.Name)"
}

foreach ($alias in @("WLAN", "Wi-Fi", "WiFi")) {
  try {
    Set-NetConnectionProfile -InterfaceAlias $alias -NetworkCategory Private -ErrorAction Stop
    Write-Host "Network profile -> Private ($alias)"
    break
  } catch {
    # try next alias
  }
}

Write-Host ""
Write-Host "Colleague join URL:"
$ip = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -match 'WLAN|Wi-Fi' -and $_.IPAddress -notlike '169.*' } | Select-Object -First 1).IPAddress
if ($ip) {
  Write-Host "  https://${ip}:5173"
} else {
  Write-Host "  (run ipconfig, use WLAN IPv4) https://YOUR_LAN_IP:5173"
}
Get-NetConnectionProfile | Format-Table InterfaceAlias, NetworkCategory -AutoSize
