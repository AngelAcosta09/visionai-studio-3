<#
.SYNOPSIS
    Compila el paquete completo de distribución para usuario final de VisionAI Studio 3:
      1. Genera los iconos oficiales (visionai.ico, visionai.png, favicon.ico)
      2. Compila la wheel release de Rust (visionai_rust-*.whl) si no existe o con -RebuildRust
      3. Compila el lanzador nativo Windows `VisionAI Studio 3.exe` con icono embebido
      4. Compila el instalador `dist\VisionAI-Studio-3-Setup.exe` con Inno Setup 6
      5. Crea también `dist\VisionAI-Studio-3-Portable-win64.zip`
#>
[CmdletBinding()]
param(
    [switch]$RebuildRust
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Dist = Join-Path $Root "dist"
$BinDir = Join-Path $Dist "bin"
$WheelsDir = Join-Path $Dist "wheels"
$IcoPath = Join-Path $Root "src\visionai\gui_web\web\assets\visionai.ico"
$PyExe = Join-Path $Root ".venv\Scripts\python.exe"

New-Item -ItemType Directory -Force -Path $Dist, $BinDir, $WheelsDir | Out-Null

Write-Host "==> 1/5 Generando iconos oficiales..." -ForegroundColor Cyan
& $PyExe (Join-Path $Root "scripts\generar_icono.py")
if ($LASTEXITCODE -ne 0) { throw "Fallo generando iconos." }

Write-Host "==> 2/5 Verificando wheel precompilada de Rust..." -ForegroundColor Cyan
$existingWhl = Get-ChildItem -Path $WheelsDir -Filter "visionai_rust-*.whl" -ErrorAction SilentlyContinue | Select-Object -First 1
if ($RebuildRust -or -not $existingWhl) {
    $maturin = Join-Path $Root ".venv\Scripts\maturin.exe"
    if (Test-Path $maturin) {
        & $maturin build --release --manifest-path (Join-Path $Root "rust\visionai_rust\Cargo.toml") --interpreter $PyExe --out $WheelsDir
        if ($LASTEXITCODE -ne 0) { throw "Fallo compilando wheel Rust." }
    } else {
        Write-Warning "maturin no encontrado; el paquete funcionará en modo Python puro."
    }
}

Write-Host "==> 3/5 Compilando lanzador nativo VisionAI Studio 3.exe..." -ForegroundColor Cyan
$csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) { throw "No se encontró csc.exe (.NET Framework 4)." }
$launcherExe = Join-Path $BinDir "VisionAI Studio 3.exe"
$launcherCs = Join-Path $Root "installer\launcher\VisionAILauncher.cs"
& $csc /nologo /target:winexe /optimize+ /platform:x64 /win32icon:"$IcoPath" /r:System.Windows.Forms.dll /out:"$launcherExe" "$launcherCs"
if ($LASTEXITCODE -ne 0) { throw "Fallo compilando VisionAI Studio 3.exe." }
# Copiar también en la raíz del proyecto para uso local directo con icono
Copy-Item -Path $launcherExe -Destination (Join-Path $Root "VisionAI Studio 3.exe") -Force

Write-Host "==> 4/5 Compilando instalador Inno Setup (VisionAI-Studio-3-Setup.exe)..." -ForegroundColor Cyan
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
New-Item -ItemType Directory -Force -Path $stage, (Join-Path $stage "installer"), (Join-Path $stage "wheels") | Out-Null
Copy-Item -Path $launcherExe -Destination $stage -Force
foreach ($f in @("launcher.pyw", "VisionAI_Studio.bat", "pyproject.toml", "requirements.txt", "README.md", "README_es.md", "SECURITY.md")) {
    Copy-Item -Path (Join-Path $Root $f) -Destination $stage -Force
}
Copy-Item -Path (Join-Path $Root "installer\setup_env.ps1") -Destination (Join-Path $stage "installer") -Force
Copy-Item -Path (Join-Path $Root "installer\requirements-base.txt") -Destination (Join-Path $stage "installer") -Force
Get-ChildItem -Path $WheelsDir -Filter "visionai_rust-*.whl" -ErrorAction SilentlyContinue | ForEach-Object {
    Copy-Item -Path $_.FullName -Destination (Join-Path $stage "wheels") -Force
}
# Copiar src sin __pycache__
$srcDest = Join-Path $stage "src"
robocopy (Join-Path $Root "src") $srcDest /E /XD __pycache__ /XF *.pyc *.pyo /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null

$zipOut = Join-Path $Dist "VisionAI-Studio-3-Portable-win64.zip"
if (Test-Path $zipOut) { Remove-Item -Force $zipOut }
Compress-Archive -Path (Join-Path $stage "*") -DestinationPath $zipOut -CompressionLevel Optimal
Remove-Item -Recurse -Force $stage -ErrorAction SilentlyContinue

Write-Host "`nPaquetes generados en $Dist :" -ForegroundColor Green
Get-ChildItem $Dist -File | Select-Object Name, @{N="MB";E={[math]::Round($_.Length/1MB,2)}}
