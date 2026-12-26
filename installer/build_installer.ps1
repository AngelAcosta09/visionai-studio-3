<#
.SYNOPSIS
    Compila el paquete completo de distribución para usuario final de Saturn:
      1. Genera los iconos oficiales (visionai.ico, visionai.png, favicon.ico)
      2. Compila la wheel release de Rust (visionai_rust-*.whl) si no existe o con -RebuildRust
      3. Compila el lanzador nativo Windows `Saturn.exe` con icono embebido
      4. Compila el instalador `dist\Saturn-Setup.exe` con Inno Setup 6
      5. Crea también `dist\Saturn-Portable-win64.zip`
#>
[CmdletBinding()]
param(
    [switch]$RebuildRust,
    [switch]$AllowNoRust
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Dist = Join-Path $Root "dist"
$BinDir = Join-Path $Dist "bin"
$WheelsDir = Join-Path $Dist "wheels"
$IcoPath = Join-Path $Root "src\visionai\gui_web\web\assets\visionai.ico"
$PyExe = Join-Path $Root ".venv\Scripts\python.exe"
$LicensesDir = Join-Path $Root "THIRD_PARTY_LICENSES"

New-Item -ItemType Directory -Force -Path $Dist, $BinDir, $WheelsDir | Out-Null

if (-not (Test-Path (Join-Path $LicensesDir "rf-glass-LICENSE.txt"))) {
    throw "Falta el aviso de licencia MIT THIRD_PARTY_LICENSES\rf-glass-LICENSE.txt requerido para redistribuir HyperGlass."
}

Write-Host "==> 1/5 Generando iconos oficiales..." -ForegroundColor Cyan
& $PyExe (Join-Path $Root "scripts\generar_icono.py")
if ($LASTEXITCODE -ne 0) { throw "Fallo generando iconos." }

Write-Host "==> 2/5 Verificando wheel precompilada de Rust..." -ForegroundColor Cyan
$existingWhl = Get-ChildItem -Path $WheelsDir -Filter "visionai_rust-*.whl" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
$rustStale = $false
if ($existingWhl) {
    $latestRust = Get-ChildItem -Path (Join-Path $Root "rust") -Recurse -File -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notmatch "\\target\\" } |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($latestRust -and $latestRust.LastWriteTime -gt $existingWhl.LastWriteTime) {
        $rustStale = $true
        Write-Host "    Fuentes Rust más recientes que $($existingWhl.Name); recompilando wheel..." -ForegroundColor Yellow
    }
}
if ($RebuildRust -or -not $existingWhl -or $rustStale) {
    $maturin = Join-Path $Root ".venv\Scripts\maturin.exe"
    if (Test-Path $maturin) {
        Get-ChildItem -Path $WheelsDir -Filter "visionai_rust-*.whl" -ErrorAction SilentlyContinue | Remove-Item -Force
        & $maturin build --release --manifest-path (Join-Path $Root "rust\visionai_rust\Cargo.toml") --interpreter $PyExe --out $WheelsDir
        if ($LASTEXITCODE -ne 0) { throw "Fallo compilando wheel Rust." }
    } elseif ($AllowNoRust) {
        Write-Warning "maturin no encontrado (-AllowNoRust activo); el paquete funcionará en modo Python puro."
    } else {
        throw "maturin no encontrado en .venv\Scripts\maturin.exe. Instálalo o pasa -AllowNoRust explícitamente."
    }
}
$builtWhl = Get-ChildItem -Path $WheelsDir -Filter "visionai_rust-*.whl" -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $builtWhl -and -not $AllowNoRust) {
    throw "No se encontró ninguna wheel visionai_rust-*.whl en $WheelsDir. El paquete de publicación requiere la extensión Rust."
}

Write-Host "==> 3/5 Compilando lanzador nativo Saturn.exe..." -ForegroundColor Cyan
$csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) { throw "No se encontró csc.exe (.NET Framework 4)." }
$launcherExe = Join-Path $BinDir "Saturn.exe"
$launcherCs = Join-Path $Root "installer\launcher\VisionAILauncher.cs"
& $csc /nologo /target:winexe /optimize+ /platform:x64 /win32icon:"$IcoPath" /r:System.Windows.Forms.dll /out:"$launcherExe" "$launcherCs"
if ($LASTEXITCODE -ne 0) { throw "Fallo compilando Saturn.exe." }
# Copiar también en la raíz del proyecto para uso local directo con icono
Copy-Item -Path $launcherExe -Destination (Join-Path $Root "Saturn.exe") -Force

Write-Host "==> 4/5 Compilando instalador Inno Setup (Saturn-Setup.exe)..." -ForegroundColor Cyan
$isccCandidates = @(
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe"
)
$iscc = $isccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 (ISCC.exe) no encontrado. Instálalo con: winget install JRSoftware.InnoSetup" }
& $iscc (Join-Path $Root "installer\VisionAI.iss")
if ($LASTEXITCODE -ne 0) { throw "Fallo compilando el instalador Inno Setup." }

Write-Host "==> 5/5 Generando paquete portátil ZIP..." -ForegroundColor Cyan
$stage = Join-Path $Dist "portable_stage"
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
New-Item -ItemType Directory -Force -Path $stage, (Join-Path $stage "installer"), (Join-Path $stage "wheels"), (Join-Path $stage "THIRD_PARTY_LICENSES") | Out-Null
Copy-Item -Path $launcherExe -Destination $stage -Force
foreach ($f in @("launcher.pyw", "VisionAI_Studio.bat", "pyproject.toml", "requirements.txt", "README.md", "README_es.md", "SECURITY.md")) {
    Copy-Item -Path (Join-Path $Root $f) -Destination $stage -Force
}
Copy-Item -Path (Join-Path $LicensesDir "*") -Destination (Join-Path $stage "THIRD_PARTY_LICENSES") -Recurse -Force
Copy-Item -Path (Join-Path $Root "installer\setup_env.ps1") -Destination (Join-Path $stage "installer") -Force
Copy-Item -Path (Join-Path $Root "installer\requirements-base.txt") -Destination (Join-Path $stage "installer") -Force
Get-ChildItem -Path $WheelsDir -Filter "visionai_rust-*.whl" -ErrorAction SilentlyContinue | ForEach-Object {
    Copy-Item -Path $_.FullName -Destination (Join-Path $stage "wheels") -Force
}
# Copiar src sin __pycache__
$srcDest = Join-Path $stage "src"
robocopy (Join-Path $Root "src") $srcDest /E /XD __pycache__ /XF *.pyc *.pyo /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null

$zipOut = Join-Path $Dist "Saturn-Portable-win64.zip"
if (Test-Path $zipOut) { Remove-Item -Force $zipOut }
Compress-Archive -Path (Join-Path $stage "*") -DestinationPath $zipOut -CompressionLevel Optimal
Remove-Item -Recurse -Force $stage -ErrorAction SilentlyContinue

Write-Host "`nPaquetes generados en $Dist :" -ForegroundColor Green
Get-ChildItem $Dist -File | Select-Object Name, @{N="MB";E={[math]::Round($_.Length/1MB,2)}}
