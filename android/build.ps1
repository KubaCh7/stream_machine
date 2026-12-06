# Buduje Deck.apk bez Gradle/Android Studio (JDK 17 + Android SDK w %LOCALAPPDATA%\Android).
# Uruchom:  powershell -ExecutionPolicy Bypass -File build.ps1
# Instalacja na telefon:  adb install -r Deck.apk
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$A    = Join-Path $env:LOCALAPPDATA 'Android'
$env:JAVA_HOME = (Get-ChildItem $A -Directory -Filter 'jdk-17*' | Select-Object -First 1).FullName
$jdk  = Join-Path $env:JAVA_HOME 'bin'
$bt   = Join-Path $A 'sdk\build-tools\34.0.0'
$jar  = Join-Path $A 'sdk\platforms\android-30\android.jar'
$out  = Join-Path $here 'build'

function Invoke-Tool { & $args[0] @($args[1..($args.Count - 1)]); if ($LASTEXITCODE) { throw "Blad: $($args[0])" } }

Remove-Item $out -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force "$out\gen", "$out\classes", "$out\dex" | Out-Null

# 1. Zasoby (ikona) + manifest
Invoke-Tool "$bt\aapt2.exe" compile --dir "$here\res" -o "$out\res.zip"
Invoke-Tool "$bt\aapt2.exe" link -o "$out\unsigned.apk" -I $jar --manifest "$here\AndroidManifest.xml" `
    --java "$out\gen" --min-sdk-version 21 --target-sdk-version 30 "$out\res.zip"

# 2. Java -> .class -> classes.dex
$src = Get-ChildItem "$here\src", "$out\gen" -Recurse -Filter *.java | ForEach-Object FullName
Invoke-Tool "$jdk\javac.exe" -source 8 -target 8 -nowarn -encoding UTF-8 -bootclasspath $jar -d "$out\classes" @src
$cls = Get-ChildItem "$out\classes" -Recurse -Filter *.class | ForEach-Object FullName
Invoke-Tool "$bt\d8.bat" --release --lib $jar --min-api 21 --output "$out\dex" @cls

# 3. Dorzucenie classes.dex do APK
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::Open("$out\unsigned.apk", 'Update')
[void][System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, "$out\dex\classes.dex", 'classes.dex')
$zip.Dispose()

# 4. Wyrownanie i podpis (wlasny klucz debug, tworzony raz)
Invoke-Tool "$bt\zipalign.exe" -f -p 4 "$out\unsigned.apk" "$out\aligned.apk"
$ks = Join-Path $here 'deck-debug.keystore'
if (-not (Test-Path $ks)) {
    Invoke-Tool "$jdk\keytool.exe" -genkeypair -keystore $ks -storepass deckdebug -keypass deckdebug `
        -alias deck -keyalg RSA -keysize 2048 -validity 10000 -dname 'CN=Deck'
}
Invoke-Tool "$bt\apksigner.bat" sign --ks $ks --ks-pass pass:deckdebug --ks-key-alias deck `
    --out "$here\Deck.apk" "$out\aligned.apk"
Write-Host "Gotowe: $here\Deck.apk"
