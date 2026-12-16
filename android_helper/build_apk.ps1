$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$sdk = Join-Path $env:LOCALAPPDATA "Android\Sdk"
$platformJar = Get-ChildItem (Join-Path $sdk "platforms\android-*\android.jar") -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
if (-not $platformJar) { throw "android.jar bulunamadi: $sdk\platforms" }
Write-Host "Using platform: $platformJar"
$btDir = Get-ChildItem (Join-Path $sdk "build-tools") -Directory | Sort-Object Name -Descending | Select-Object -First 1
if (-not $btDir) { throw "Android build-tools bulunamadi: $sdk\build-tools" }

$aapt2 = Join-Path $btDir.FullName "aapt2.exe"
$d8 = Join-Path $btDir.FullName "d8.bat"
$zipalign = Join-Path $btDir.FullName "zipalign.exe"
$apksigner = Join-Path $btDir.FullName "apksigner.bat"

$buildDir = Join-Path $root "build"
$objDir = Join-Path $buildDir "classes"
$dexDir = Join-Path $buildDir "dex"
if (Test-Path $buildDir) { Remove-Item $buildDir -Recurse -Force }
New-Item -ItemType Directory -Path $objDir, $dexDir -Force | Out-Null

Write-Host "[1/5] Linking AndroidManifest with aapt2..."
$unalignedApk = Join-Path $buildDir "unaligned.apk"
& $aapt2 link --manifest (Join-Path $root "AndroidManifest.xml") -I $platformJar -o $unalignedApk --min-sdk-version 26 --target-sdk-version 34
if ($LASTEXITCODE -ne 0) { throw "aapt2 link failed" }

Write-Host "[2/5] Compiling MainActivity.java..."
& javac --release 11 -classpath $platformJar -d $objDir (Join-Path $root "src\com\mpcontrol\helper\MainActivity.java")
if ($LASTEXITCODE -ne 0) { throw "javac failed" }

Write-Host "[3/5] Converting bytecode to DEX with d8..."
$classFiles = Get-ChildItem $objDir -Recurse -Filter "*.class" | ForEach-Object { $_.FullName }
& $d8 --min-api 26 --lib $platformJar --output $dexDir $classFiles
if ($LASTEXITCODE -ne 0) { throw "d8 failed" }

Write-Host "[4/5] Packing classes.dex into APK & zipalign..."
$dexFile = Join-Path $dexDir "classes.dex"
& python -c "import sys, zipfile; z=zipfile.ZipFile(sys.argv[1],'a',zipfile.ZIP_DEFLATED); z.write(sys.argv[2],'classes.dex'); z.close()" $unalignedApk $dexFile
if ($LASTEXITCODE -ne 0) { throw "zip pack failed" }

$alignedApk = Join-Path $buildDir "aligned.apk"
& $zipalign -f 4 $unalignedApk $alignedApk
if ($LASTEXITCODE -ne 0) { throw "zipalign failed" }

Write-Host "[5/5] Signing APK..."
$keystore = Join-Path $root "release.keystore"
if (-not (Test-Path $keystore)) {
    Write-Host "Creating persistent signing keystore: $keystore (ignored by .gitignore)"
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & keytool -genkeypair -noprompt -keystore $keystore -storepass android -alias mpcdebug -keypass android -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=MPC Helper,OU=Dev,O=MPC,L=TR,S=TR,C=TR" 2>&1 | Out-Null
    $ktCode = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    if ($ktCode -ne 0) { throw "keytool failed with exit code $ktCode" }
}
$outApk = Join-Path $root "mpc-helper.apk"
& $apksigner sign --ks $keystore --ks-pass pass:android --ks-key-alias mpcdebug --key-pass pass:android --out $outApk $alignedApk
if ($LASTEXITCODE -ne 0) { throw "apksigner failed" }

Write-Host "BUILD SUCCESS: $outApk"
Get-Item $outApk | Select-Object Name, Length
