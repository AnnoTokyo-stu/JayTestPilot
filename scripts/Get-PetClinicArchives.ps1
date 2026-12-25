param([string]$Cache = "$PSScriptRoot/../../samples", [switch]$Offline)
$ErrorActionPreference = 'Stop'
$archives = @(
    @{
        Name = 'web'
        Repo = 'spring-projects/spring-petclinic'
        Commit = '3be767b4d6ebde5e331302c546d31a3e6884737c'
        Hash = 'D2EC00D4BB310791C2D53E00BCB2274F8B11FA1FAE726BA9F0710B4FFC814378'
    },
    @{
        Name = 'rest'
        Repo = 'spring-petclinic/spring-petclinic-rest'
        Commit = '476026ae8bc519b197bc70d55f936b3c6449972d'
        Hash = '82541675FBEA3F1E0C4B3EB998F27336DCC521FBCD92C7C87E1DDEBAAE467E73'
    }
)
foreach ($item in $archives) {
    $file = Join-Path $Cache "$($item.Name).zip"
    if (!(Test-Path -LiteralPath $file)) {
        if ($Offline) { throw "Missing archive: $file" }
        New-Item -ItemType Directory -Force -Path $Cache | Out-Null
        $temp = "$file.$([guid]::NewGuid()).part"
        try {
            $url = "https://codeload.github.com/$($item.Repo)/zip/$($item.Commit)"
            & $(if ($IsLinux) { "curl" } else { "curl.exe" }) -fsSL --retry 3 --retry-all-errors --max-time 90 $url -o $temp
            if ($LASTEXITCODE -ne 0) { throw "Download failed: $url" }
            if ((Get-FileHash -LiteralPath $temp).Hash -ne $item.Hash) { throw "Invalid download: $url" }
            Move-Item -LiteralPath $temp -Destination $file
        } finally {
            if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp }
        }
    }
    if ((Get-FileHash -LiteralPath $file).Hash -ne $item.Hash) { throw "SHA256 mismatch: $file" }
    Write-Output "Verified $($item.Repo) $($item.Commit)"
}

