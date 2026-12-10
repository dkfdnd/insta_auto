param([switch]$RegisterChromeHost)

$ErrorActionPreference = 'Stop'
$hostName = 'com.hotpost.littly_login'
$extension = Join-Path $PSScriptRoot 'extension'
$manifest = Get-Content -LiteralPath (Join-Path $extension 'manifest.json') -Raw | ConvertFrom-Json
$sha = [Security.Cryptography.SHA256]::Create()
try {
    $hash = $sha.ComputeHash([Convert]::FromBase64String($manifest.key))
} finally {
    $sha.Dispose()
}
$extensionId = -join $(foreach ($byte in $hash[0..15]) {
    [char](97 + ($byte -shr 4))
    [char](97 + ($byte -band 15))
})
# Keep outside AppData: packaged (MSIX) agent apps redirect AppData writes to a private
# package folder that Chrome cannot see when it launches the native host.
$runtime = Join-Path ([Environment]::GetFolderPath('UserProfile')) 'Hotpost/LittlyLogin'
$framework = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319'
$compiler = Join-Path $framework 'csc.exe'
if (-not (Test-Path -LiteralPath $compiler)) { throw '.NET Framework compiler is unavailable' }

New-Item -Path $runtime -ItemType Directory -Force | Out-Null
$binary = Join-Path $runtime 'LittlyLogin.exe'
& $compiler /nologo /optimize+ /target:exe "/out:$binary" "/r:$framework/System.Web.Extensions.dll" (Join-Path $PSScriptRoot 'Host.cs')
if ($LASTEXITCODE -ne 0) { throw 'Littly helper compilation failed' }

if ($RegisterChromeHost) {
    $hostManifest = Join-Path $runtime "$hostName.json"
    [ordered]@{
        name = $hostName
        description = 'Hotpost Littly login for the current Windows user'
        path = $binary
        type = 'stdio'
        allowed_origins = @("chrome-extension://$extensionId/")
    } | ConvertTo-Json | Set-Content -LiteralPath $hostManifest -Encoding Ascii
    $registryKey = "HKCU:\Software\Google\Chrome\NativeMessagingHosts\$hostName"
    New-Item -Path $registryKey -Force | Out-Null
    Set-Item -Path $registryKey -Value $hostManifest
}

[pscustomobject]@{Helper=$binary; ExtensionFolder=$extension; ExtensionId=$extensionId;
    ChromeHostRegistered=$RegisterChromeHost.IsPresent}
