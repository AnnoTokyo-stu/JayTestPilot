param([Parameter(Mandatory)][string]$Output, [switch]$PanelEvidence)
$ErrorActionPreference = 'Stop'
$fixture = $PSScriptRoot
$sdk = $env:ANDROID_HOME
$java = $env:JAVA_HOME17
if (!$sdk -or !$java) { throw 'Set ANDROID_HOME and JAVA_HOME17' }
$tools = Join-Path $sdk 'build-tools\36.0.0'
$platform = Join-Path $sdk 'platforms\android-29\android.jar'
if (Test-Path -LiteralPath $Output) { throw 'Use a new output directory' }
$root = (New-Item -ItemType Directory -Path $Output).FullName
$null = New-Item -ItemType Directory -Path "$root\classes","$root\dex"
function Invoke-Build([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Android build step failed ($LASTEXITCODE)" }
}
Invoke-Build (Join-Path $java 'bin\javac.exe') @('--release','8','-classpath',$platform,'-d',"$root\classes","$fixture\CounterActivity.java")
Invoke-Build (Join-Path $tools 'd8.bat') @('--lib',$platform,'--min-api','26','--output',"$root\dex","$root\classes\org\jaytestpilot\counterpilot\CounterActivity.class")
$pack = @('package','-f','-M',"$fixture\AndroidManifest.xml",'-I',$platform,'-F',"$root\unsigned.apk")
if ($PanelEvidence) { $pack += '--debug-mode' }
Invoke-Build (Join-Path $tools 'aapt.exe') ($pack + "$root\dex")
Invoke-Build (Join-Path $tools 'zipalign.exe') @('-f','4',"$root\unsigned.apk","$root\aligned.apk")
$env:JTP_PILOT_SIGN_PASSWORD = [Guid]::NewGuid().ToString('N')
try {
    Invoke-Build (Join-Path $java 'bin\keytool.exe') @('-genkeypair','-storetype','PKCS12','-keystore',"$root\pilot.p12",
        '-storepass:env','JTP_PILOT_SIGN_PASSWORD','-alias','pilot','-keyalg','RSA','-validity','7','-dname','CN=JayTestPilot Synthetic Fixture')
    Invoke-Build (Join-Path $tools 'apksigner.bat') @('sign','--ks',"$root\pilot.p12",'--ks-pass','env:JTP_PILOT_SIGN_PASSWORD',
        '--out',"$root\counter.apk","$root\aligned.apk")
    Invoke-Build (Join-Path $tools 'apksigner.bat') @('verify',"$root\counter.apk")
} finally {
    Remove-Item Env:JTP_PILOT_SIGN_PASSWORD -ErrorAction SilentlyContinue
}
(Get-FileHash -LiteralPath "$root\counter.apk" -Algorithm SHA256).Hash.ToLowerInvariant() |
    Set-Content -LiteralPath "$root\counter.sha256" -Encoding ascii
