<#
.SYNOPSIS
    Asistente gráfico de configuración inicial para VisionAI Studio 3.
    Prepara automáticamente uv, Python 3.12, PyTorch (GPU CUDA si hay NVIDIA o CPU),
    dependencias y el motor nativo compilado visionai_rust sin que el usuario tenga
    que abrir ninguna terminal.
#>
[CmdletBinding()]
param(
    [string]$AppDir = "",
    [switch]$LaunchAfter,
    [switch]$NoGui
)

$ErrorActionPreference = "Stop"

if (-not $AppDir) {
    $AppDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
}
$AppDir = $AppDir.TrimEnd('\', '/')
$LogDir = Join-Path $AppDir "salida"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LogFile = Join-Path $LogDir "setup_env.log"
$IconPath = Join-Path $AppDir "src\visionai\gui_web\web\assets\visionai.ico"

function Write-SetupLog([string]$Msg) {
    $ts = Get-Date -Format "HH:mm:ss"
    $line = "[$ts] $Msg"
    try { Add-Content -Path $LogFile -Value $line -Encoding UTF8 } catch {}
}

function Find-UvExe {
    $localUv = Join-Path $AppDir "tools\uv.exe"
    if (Test-Path $localUv) { return $localUv }
    $cmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -and (Test-Path $cmd.Source)) { return $cmd.Source }
    $candidates = @(
        (Join-Path $env:USERPROFILE ".local\bin\uv.exe"),
        (Join-Path $env:USERPROFILE ".cargo\bin\uv.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\Scripts\uv.exe")
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { return $c }
    }
    return $null
}

function Install-PortableUv {
    $toolsDir = Join-Path $AppDir "tools"
    New-Item -ItemType Directory -Force -Path $toolsDir | Out-Null
    $zipPath = Join-Path $toolsDir "uv.zip"
    $url = "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $url -OutFile $zipPath -UseBasicParsing
    $extractDir = Join-Path $toolsDir "uv_tmp"
    if (Test-Path $extractDir) { Remove-Item -Recurse -Force $extractDir }
    Expand-Archive -Path $zipPath -DestinationPath $extractDir -Force
    $found = Get-ChildItem -Path $extractDir -Filter "uv.exe" -Recurse | Select-Object -First 1
    if (-not $found) { throw "No se encontró uv.exe dentro del archivo descargado." }
    $dest = Join-Path $toolsDir "uv.exe"
    Copy-Item -Path $found.FullName -Destination $dest -Force
    Remove-Item -Recurse -Force $extractDir -ErrorAction SilentlyContinue
    Remove-Item -Force $zipPath -ErrorAction SilentlyContinue
    return $dest
}

function Detect-NvidiaGpu {
    try {
        $smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
        if (-not $smi) {
            $sysSmi = "C:\Windows\System32\nvidia-smi.exe"
            if (Test-Path $sysSmi) { $smi = $sysSmi }
        } else {
            $smi = $smi.Source
        }
        if ($smi) {
            $out = & $smi --query-gpu=name --format=csv,noheader 2>$null | Select-Object -First 1
            if ($LASTEXITCODE -eq 0 -and $out) {
                return $out.Trim()
            }
        }
    } catch {}
    return $null
}

function Invoke-LoggedProcess {
    param(
        [string]$Exe,
        [string[]]$ArgList,
        [scriptblock]$OnLine = $null
    )
    Write-SetupLog "CMD: $Exe $($ArgList -join ' ')"
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Exe
    $escaped = $ArgList | ForEach-Object {
        if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
    }
    $psi.Arguments = ($escaped -join ' ')
    $psi.WorkingDirectory = $AppDir
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8

    $proc = New-Object System.Diagnostics.Process
    $proc.StartInfo = $psi
    [void]$proc.Start()

    $outTask = $proc.StandardOutput.ReadToEndAsync()
    $errTask = $proc.StandardError.ReadToEndAsync()
    while (-not $proc.WaitForExit(120)) {
        if ($OnLine) { & $OnLine $null }
    }
    $stdout = $outTask.GetAwaiter().GetResult()
    $stderr = $errTask.GetAwaiter().GetResult()
    if ($stdout) { Write-SetupLog $stdout.Trim() }
    if ($stderr) { Write-SetupLog $stderr.Trim() }
    return @{
        ExitCode = $proc.ExitCode
        StdOut   = $stdout
        StdErr   = $stderr
    }
}

function Run-SetupSteps {
    param(
        [scriptblock]$Report = { param($pct, $title, $detail) }
    )
    Write-SetupLog "=== Inicio de configuración VisionAI Studio 3 en $AppDir ==="

    & $Report 5 "Detectando hardware de tu equipo..." "Comprobando GPU NVIDIA y entorno local..."
    $gpuName = Detect-NvidiaGpu
    if ($gpuName) {
        Write-SetupLog "GPU NVIDIA detectada: $gpuName"
        & $Report 10 "GPU NVIDIA detectada: $gpuName" "Se configurará aceleración por hardware CUDA."
    } else {
        Write-SetupLog "Sin GPU NVIDIA detectada; usando modo CPU."
        & $Report 10 "Modo CPU estándar detectado" "Todo funcionará 100 % en local sin tarjeta NVIDIA."
    }

    & $Report 15 "Preparando gestor de entorno Python (uv)..." "Comprobando si uv ya está disponible..."
    $uv = Find-UvExe
    if (-not $uv) {
        & $Report 20 "Descargando uv portátil (15 MB)..." "Descarga oficial única para crear el entorno aislado..."
        $uv = Install-PortableUv
    }
    Write-SetupLog "Usando uv: $uv"

    $venvDir = Join-Path $AppDir ".venv"
    $pyExe = Join-Path $venvDir "Scripts\python.exe"
    if (-not (Test-Path $pyExe)) {
        & $Report 32 "Creando entorno Python 3.12 aislado..." "Si no tienes Python 3.12, uv lo descargará automáticamente..."
        $rVenv = Invoke-LoggedProcess -Exe $uv -ArgList @("venv", "--python", "3.12", $venvDir) -OnLine { & $Report 32 $null $null }
        if ($rVenv.ExitCode -ne 0) {
            throw "No se pudo crear el entorno Python 3.12.`n$($rVenv.StdErr)"
        }
    }

    # Instalar PyTorch (CUDA 12.8 en NVIDIA con fallback automático a CPU)
    if ($gpuName) {
        & $Report 48 "Instalando motor IA con aceleración CUDA..." "Descargando PyTorch GPU (puede tardar unos minutos la primera vez)..."
        $rTorch = Invoke-LoggedProcess -Exe $uv -ArgList @(
            "pip", "install", "--python", $pyExe,
            "--extra-index-url", "https://download.pytorch.org/whl/cu128",
            "torch", "torchvision"
        ) -OnLine { & $Report 48 $null $null }
        if ($rTorch.ExitCode -ne 0) {
            Write-SetupLog "Fallback a PyTorch CPU tras fallo de CUDA: $($rTorch.StdErr)"
            & $Report 54 "Instalando PyTorch en modo compatible..." "Reintentando con paquete estándar compatible..."
            $rTorch = Invoke-LoggedProcess -Exe $uv -ArgList @(
                "pip", "install", "--python", $pyExe, "torch", "torchvision"
            ) -OnLine { & $Report 54 $null $null }
            if ($rTorch.ExitCode -ne 0) {
                throw "No se pudo instalar PyTorch.`n$($rTorch.StdErr)"
            }
        }
    } else {
        & $Report 50 "Instalando motor IA (PyTorch CPU)..." "Descargando paquetes base de inteligencia artificial..."
        $rTorch = Invoke-LoggedProcess -Exe $uv -ArgList @(
            "pip", "install", "--python", $pyExe, "torch", "torchvision"
        ) -OnLine { & $Report 50 $null $null }
        if ($rTorch.ExitCode -ne 0) {
            throw "No se pudo instalar PyTorch.`n$($rTorch.StdErr)"
        }
    }

    # Instalar dependencias de aplicación
    $reqBase = Join-Path $AppDir "installer\requirements-base.txt"
    if (-not (Test-Path $reqBase)) {
        $reqBase = Join-Path $AppDir "requirements.txt"
    }
    & $Report 72 "Instalando interfaz WebView2, reproductor y visión..." "Instalando dependencias de VisionAI Studio 3..."
    $rDeps = Invoke-LoggedProcess -Exe $uv -ArgList @(
        "pip", "install", "--python", $pyExe, "-r", $reqBase
    ) -OnLine { & $Report 72 $null $null }
    if ($rDeps.ExitCode -ne 0) {
        throw "Error instalando dependencias base.`n$($rDeps.StdErr)"
    }

    # Instalar wheel precompilada de Rust si viene incluida en el paquete
    $wheel = Get-ChildItem -Path (Join-Path $AppDir "wheels") -Filter "visionai_rust-*.whl" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($wheel) {
        & $Report 88 "Instalando acelerador nativo en Rust..." "Activando visionai_rust (miniaturas SIMD, SHA-256 y carpetas)..."
        $rRust = Invoke-LoggedProcess -Exe $uv -ArgList @(
            "pip", "install", "--python", $pyExe, "--force-reinstall", $wheel.FullName
        ) -OnLine { & $Report 88 $null $null }
        if ($rRust.ExitCode -ne 0) {
            Write-SetupLog "Aviso: no se pudo instalar wheel Rust (se usará fallback Python): $($rRust.StdErr)"
        }
    }

    # Registrar src/ en site-packages (.pth) para que la app y el agente MCP funcionen sin PYTHONPATH
    & $Report 95 "Finalizando configuración local..." "Registrando paquete visionai y comprobando arranque..."
    $sitePkg = Join-Path $venvDir "Lib\site-packages"
    if (Test-Path $sitePkg) {
        $srcPath = Join-Path $AppDir "src"
        Set-Content -Path (Join-Path $sitePkg "visionai_src.pth") -Value $srcPath -Encoding ASCII
    }

    # Verificación rápida de importación
    $rCheck = Invoke-LoggedProcess -Exe $pyExe -ArgList @("-c", "import webview, visionai.gui_web.app; print('OK')")
    if ($rCheck.ExitCode -ne 0) {
        throw "La verificación final falló:`n$($rCheck.StdErr)"
    }

    & $Report 100 "VisionAI Studio 3 está listo" "Instalación completada correctamente."
    Write-SetupLog "=== Configuración completada con éxito ==="
}

if ($NoGui) {
    Run-SetupSteps -Report {
        param($pct, $title, $detail)
        if ($title) { Write-Host "[$pct%] $title - $detail" }
    }
    if ($LaunchAfter) {
        $exe = Join-Path $AppDir "VisionAI Studio 3.exe"
        if (Test-Path $exe) { Start-Process -FilePath $exe -WorkingDirectory $AppDir }
    }
    exit 0
}

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$form = New-Object System.Windows.Forms.Form
$form.Text = "VisionAI Studio 3 — Configuración inicial"
$form.Size = New-Object System.Drawing.Size(560, 275)
$form.StartPosition = "CenterScreen"
$form.FormBorderStyle = "FixedDialog"
$form.MaximizeBox = $false
$form.MinimizeBox = $true
$form.BackColor = [System.Drawing.Color]::FromArgb(24, 20, 36)
$form.ForeColor = [System.Drawing.Color]::FromArgb(244, 240, 250)
if (Test-Path $IconPath) {
    try { $form.Icon = New-Object System.Drawing.Icon($IconPath) } catch {}
}

$lblHead = New-Object System.Windows.Forms.Label
$lblHead.Text = "Preparando VisionAI Studio 3"
$lblHead.Font = New-Object System.Drawing.Font("Segoe UI Semibold", 14)
$lblHead.Location = New-Object System.Drawing.Point(24, 20)
$lblHead.Size = New-Object System.Drawing.Size(500, 30)
$form.Controls.Add($lblHead)

$lblStatus = New-Object System.Windows.Forms.Label
$lblStatus.Text = "Iniciando configuración automática (solo se ejecuta una vez)..."
$lblStatus.Font = New-Object System.Drawing.Font("Segoe UI", 10)
$lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(236, 174, 232)
$lblStatus.Location = New-Object System.Drawing.Point(24, 62)
$lblStatus.Size = New-Object System.Drawing.Size(500, 24)
$form.Controls.Add($lblStatus)

$lblDetail = New-Object System.Windows.Forms.Label
$lblDetail.Text = "No cierres esta ventana; al terminar se abrirá VisionAI automáticamente."
$lblDetail.Font = New-Object System.Drawing.Font("Segoe UI", 9)
$lblDetail.ForeColor = [System.Drawing.Color]::FromArgb(182, 174, 206)
$lblDetail.Location = New-Object System.Drawing.Point(24, 90)
$lblDetail.Size = New-Object System.Drawing.Size(500, 38)
$form.Controls.Add($lblDetail)

$bar = New-Object System.Windows.Forms.ProgressBar
$bar.Location = New-Object System.Drawing.Point(24, 140)
$bar.Size = New-Object System.Drawing.Size(496, 22)
$bar.Minimum = 0
$bar.Maximum = 100
$bar.Value = 4
$form.Controls.Add($bar)

$lblNota = New-Object System.Windows.Forms.Label
$lblNota.Text = "100 % local tras la instalación · Registro: salida\setup_env.log"
$lblNota.Font = New-Object System.Drawing.Font("Segoe UI", 8.5)
$lblNota.ForeColor = [System.Drawing.Color]::FromArgb(142, 136, 166)
$lblNota.Location = New-Object System.Drawing.Point(24, 178)
$lblNota.Size = New-Object System.Drawing.Size(370, 22)
$form.Controls.Add($lblNota)

$btnCerrar = New-Object System.Windows.Forms.Button
$btnCerrar.Text = "Abrir VisionAI"
$btnCerrar.Location = New-Object System.Drawing.Point(400, 186)
$btnCerrar.Size = New-Object System.Drawing.Size(120, 32)
$btnCerrar.FlatStyle = "Flat"
$btnCerrar.BackColor = [System.Drawing.Color]::FromArgb(185, 103, 255)
$btnCerrar.ForeColor = [System.Drawing.Color]::White
$btnCerrar.Enabled = $false
$btnCerrar.Visible = $false
$btnCerrar.Add_Click({ $form.Close() })
$form.Controls.Add($btnCerrar)

$script:setupOk = $false

$form.Add_Shown({
    [System.Windows.Forms.Application]::DoEvents()
    try {
        Run-SetupSteps -Report {
            param($pct, $title, $detail)
            if ($pct -ge 0 -and $pct -le 100) { $bar.Value = [int]$pct }
            if ($title) { $lblStatus.Text = $title }
            if ($detail) { $lblDetail.Text = $detail }
            [System.Windows.Forms.Application]::DoEvents()
        }
        $script:setupOk = $true
        $btnCerrar.Enabled = $true
        $btnCerrar.Visible = $true
        if ($LaunchAfter) {
            Start-Sleep -Milliseconds 600
            $exe = Join-Path $AppDir "VisionAI Studio 3.exe"
            if (Test-Path $exe) {
                Start-Process -FilePath $exe -WorkingDirectory $AppDir
            }
            $form.Close()
        }
    } catch {
        $errMsg = $_.Exception.Message
        Write-SetupLog "ERROR FATAL: $errMsg"
        $lblStatus.Text = "Ocurrió un error durante la configuración"
        $lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(255, 128, 148)
        $lblDetail.Text = "Revisa salida\setup_env.log o comprueba tu conexión a Internet."
        $btnCerrar.Text = "Cerrar"
        $btnCerrar.Enabled = $true
        $btnCerrar.Visible = $true
        [System.Windows.Forms.MessageBox]::Show(
            "No se pudo completar la configuración de VisionAI Studio 3:`n`n$errMsg`n`nRegistro guardado en:`n$LogFile",
            "VisionAI Studio 3 — Error de configuración",
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Error
        ) | Out-Null
    }
})

[void]$form.ShowDialog()
if (-not $script:setupOk) { exit 1 }
exit 0
