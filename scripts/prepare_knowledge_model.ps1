$ErrorActionPreference = 'Stop'
$workspace = Split-Path -Parent $PSScriptRoot
$modelDir = Join-Path $workspace 'artifacts\runtime\knowledge-model'
$origin = 'https://huggingface.co/Qdrant/bge-small-zh-v1.5/resolve/46fbe35fd4374a00fee7de77dfddaeb6dd6a2c59'
$files = [ordered]@{
    'config.json' = '9088751d39abbf86ec3d19ffca92ad62ad19075f7e59712e6c71217fa125d1d3'
    'tokenizer.json' = '48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26'
    'tokenizer_config.json' = 'e6f3b96db926a37d4039995fbf5ad17de158dfb8f6343d607e4dbaad18d75f5a'
    'special_tokens_map.json' = 'b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3'
    'vocab.txt' = '45bbac6b341c319adc98a532532882e91a9cefc0329aa57bac9ae761c27b291c'
    'model_optimized.onnx' = '1294ea4b6331115a353d81f96b85e8c8d7fdcc284453d5b2fab5b016230aad38'
}

New-Item -ItemType Directory -Path $modelDir -Force | Out-Null
foreach ($asset in $files.Keys) {
    $dest = Join-Path $modelDir $asset
    if ((Test-Path -LiteralPath $dest -PathType Leaf) -and
        (Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash -eq $files[$asset]) {
        Write-Output "Verified $asset"
        continue
    }
    $partial = "$dest.partial"
    Invoke-WebRequest -Uri "$origin/$($asset)?download=true" -OutFile $partial -TimeoutSec 180
    if ((Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash -ne $files[$asset]) {
        throw "SHA-256 mismatch for $asset"
    }
    Move-Item -LiteralPath $partial -Destination $dest -Force
    Write-Output "Prepared $asset"
}
