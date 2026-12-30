<#
.SYNOPSIS
    Asistente gráfico de configuración inicial para Saturn.
    Prepara automáticamente uv, Python 3.12, PyTorch (GPU CUDA si hay NVIDIA o CPU),
    dependencias y el motor nativo compilado visionai_rust sin que el usuario tenga
    que abrir ninguna terminal ni congelar la ventana durante descargas.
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

function Test-WebView2Installed {
    $keys = @(
        "HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
        "HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
        "HKCU:\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    )
    foreach ($k in $keys) {
        try {
            if (Test-Path $k) {
                $pv = (Get-ItemProperty -Path $k -Name "pv" -ErrorAction SilentlyContinue).pv
                if ($pv -and $pv -ne "0.0.0.0") { return $pv }
            }
        } catch {}
    }
    return $null
}

function Find-FfmpegExe {
    $cmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -and (Test-Path $cmd.Source)) { return $cmd.Source }
    $candidates = @(
        (Join-Path $AppDir "tools\ffmpeg.exe"),
        (Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Links\ffmpeg.exe"),
        "C:\ffmpeg\bin\ffmpeg.exe"
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { return $c }
    }
    return $null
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
    while (-not $proc.WaitForExit(150)) {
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
    Write-SetupLog "=== Inicio de configuración Saturn en $AppDir ==="

    & $Report 5 "Detectando hardware y requisitos de Windows..." "Comprobando WebView2, GPU NVIDIA y FFmpeg..."
    $wv2 = Test-WebView2Installed
    if ($wv2) {
        Write-SetupLog "WebView2 Runtime detectado: v$wv2"
    } else {
        Write-SetupLog "Aviso: Microsoft Edge WebView2 Runtime no detectado en el registro."
        $winget = Get-Command winget -ErrorAction SilentlyContinue
        if ($winget -and $winget.Source) {
            & $Report 7 "Instalando Microsoft Edge WebView2 Runtime..." "Necesario en Windows 10 para mostrar la interfaz nativa..."
            $rWv = Invoke-LoggedProcess -Exe $winget.Source -ArgList @(
                "install", "--id", "Microsoft.EdgeWebView2Runtime",
                "--silent", "--accept-source-agreements", "--accept-package-agreements"
            )
            if ($rWv.ExitCode -eq 0) {
                Write-SetupLog "WebView2 Runtime instalado vía winget."
            } else {
                Write-SetupLog "Aviso: no se pudo instalar WebView2 automáticamente (instálalo desde https://developer.microsoft.com/microsoft-edge/webview2/)."
            }
        }
    }

    $ffmpegExe = Find-FfmpegExe
    $ffmpegMissing = -not [bool]$ffmpegExe
    if ($ffmpegExe) {
        Write-SetupLog "FFmpeg detectado: $ffmpegExe"
    } else {
        Write-SetupLog "Aviso opcional: FFmpeg no detectado en PATH. La reproducción interna PyAV funciona igual; para Mejorar IA de vídeos instala FFmpeg (winget install Gyan.FFmpeg)."
    }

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

    # Nombre de proceso «Saturn» en el Administrador de tareas: copia del pythonw.exe
    # base dentro de .venv\Scripts como Saturn.exe. Al vivir en Scripts, CPython lee el
    # pyvenv.cfg de la carpeta padre (.venv) y conserva prefijo/site-packages del venv.
    # El lanzador Saturn.exe (VisionAILauncher.cs) prefiere este ejecutable.
    try {
        $cfg = Join-Path $venvDir "pyvenv.cfg"
        if (Test-Path $cfg) {
            $homeLine = Select-String -Path $cfg -Pattern '^home\s*=\s*(.+)$' | Select-Object -First 1
            if ($homeLine) {
                $baseW = Join-Path $homeLine.Matches[0].Groups[1].Value.Trim() "pythonw.exe"
                if (Test-Path $baseW) {
                    $saturnExe = Join-Path $venvDir "Scripts\Saturn.exe"
                    Copy-Item -Path $baseW -Destination $saturnExe -Force
                    Write-SetupLog "Creado .venv\Scripts\Saturn.exe desde $baseW"
                    # Recursos de versión: el Administrador de tareas muestra el
                    # FileDescription («Python» en pythonw.exe), NO el nombre de archivo.
                    # Sin este paso el proceso seguiría apareciendo como «Python».
                    $rcedit = Join-Path $AppDir "installer\tools\rcedit-x64.exe"
                    if (-not (Test-Path $rcedit)) {
                        $cmdRc = Get-Command rcedit.exe -ErrorAction SilentlyContinue
                        if ($cmdRc) { $rcedit = $cmdRc.Source }
                    }
                    if (Test-Path $rcedit) {
                        $ico = Join-Path $AppDir "src\visionai\gui_web\web\assets\visionai.ico"
                        & $rcedit $saturnExe --set-version-string FileDescription "Saturn" --set-version-string ProductName "Saturn" --set-version-string OriginalFilename "Saturn.exe" --set-file-version 3.1.0.0 --set-product-version 3.1.0.0 --set-icon $ico 2>$null
                        if ($LASTEXITCODE -eq 0) { Write-SetupLog "Recursos de versión de Saturn.exe aplicados" }
                        else { Write-SetupLog "Aviso: rcedit no pudo aplicar los recursos; el proceso se verá como «Python»." }
                    } else {
                        Write-SetupLog "Aviso: falta installer\tools\rcedit-x64.exe; el proceso se verá como «Python» en el Administrador de tareas."
                    }
                }
            }
        }
    } catch {
        Write-SetupLog "Aviso: no se pudo crear .venv\Scripts\Saturn.exe: $($_.Exception.Message)"
    }

    # Instalar PyTorch fijado a la serie probada (alineado con requirements.txt en CUDA y CPU)
    $TorchVer = "2.11.0"
    $TorchVisionVer = "0.26.0"
    if ($gpuName) {
        & $Report 48 "Instalando motor IA con aceleración CUDA..." "Descargando PyTorch $TorchVer+cu128 (puede tardar unos minutos la primera vez)..."
        $rTorch = Invoke-LoggedProcess -Exe $uv -ArgList @(
            "pip", "install", "--python", $pyExe,
            "--index-url", "https://download.pytorch.org/whl/cu128",
            "torch==$TorchVer+cu128", "torchvision==$TorchVisionVer+cu128"
        ) -OnLine { & $Report 48 $null $null }
        if ($rTorch.ExitCode -ne 0) {
            Write-SetupLog "Fallback a PyTorch CPU ($TorchVer) tras fallo de CUDA: $($rTorch.StdErr)"
            & $Report 54 "Instalando PyTorch en modo compatible..." "Reintentando con PyTorch $TorchVer CPU..."
            $rTorch = Invoke-LoggedProcess -Exe $uv -ArgList @(
                "pip", "install", "--python", $pyExe,
                "--index-url", "https://download.pytorch.org/whl/cpu",
                "torch==$TorchVer+cpu", "torchvision==$TorchVisionVer+cpu"
            ) -OnLine { & $Report 54 $null $null }
            if ($rTorch.ExitCode -ne 0) {
                $rTorch = Invoke-LoggedProcess -Exe $uv -ArgList @(
                    "pip", "install", "--python", $pyExe,
                    "torch==$TorchVer", "torchvision==$TorchVisionVer"
                ) -OnLine { & $Report 54 $null $null }
                if ($rTorch.ExitCode -ne 0) {
                    throw "No se pudo instalar PyTorch.`n$($rTorch.StdErr)"
                }
            }
        }
    } else {
        & $Report 50 "Instalando motor IA (PyTorch $TorchVer CPU)..." "Descargando paquetes base de inteligencia artificial..."
        $rTorch = Invoke-LoggedProcess -Exe $uv -ArgList @(
            "pip", "install", "--python", $pyExe,
            "--index-url", "https://download.pytorch.org/whl/cpu",
            "torch==$TorchVer+cpu", "torchvision==$TorchVisionVer+cpu"
        ) -OnLine { & $Report 50 $null $null }
        if ($rTorch.ExitCode -ne 0) {
            $rTorch = Invoke-LoggedProcess -Exe $uv -ArgList @(
                "pip", "install", "--python", $pyExe,
                "torch==$TorchVer", "torchvision==$TorchVisionVer"
            ) -OnLine { & $Report 50 $null $null }
            if ($rTorch.ExitCode -ne 0) {
                throw "No se pudo instalar PyTorch.`n$($rTorch.StdErr)"
            }
        }
    }

    # Instalar dependencias de aplicación
    $reqBase = Join-Path $AppDir "installer\requirements-base.txt"
    if (-not (Test-Path $reqBase)) {
        $reqBase = Join-Path $AppDir "requirements.txt"
    }
    & $Report 72 "Instalando interfaz WebView2, reproductor y visión..." "Instalando dependencias de Saturn..."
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

    # Instalar el paquete local en modo editable para soportar rutas con tildes/Unicode
    # bajo Python 3.12/CP1252 (evita el fallo de .pth UTF-8 en rutas como C:\Users\José\...).
    & $Report 95 "Finalizando configuración local..." "Registrando paquete visionai y comprobando arranque..."
    $sitePkg = Join-Path $venvDir "Lib\site-packages"
    $legacyPth = Join-Path $sitePkg "visionai_src.pth"
    if (Test-Path $legacyPth) {
        Remove-Item -Force $legacyPth -ErrorAction SilentlyContinue
    }
    $rPkg = Invoke-LoggedProcess -Exe $uv -ArgList @(
        "pip", "install", "--python", $pyExe, "--no-deps", "-e", $AppDir
    ) -OnLine { & $Report 95 $null $null }
    if ($rPkg.ExitCode -ne 0) {
        Write-SetupLog "Aviso: pip install -e falló ($($rPkg.StdErr)); aplicando fallback .pth ASCII-seguro."
        if (Test-Path $sitePkg) {
            $srcPath = Join-Path $AppDir "src"
            # Escapar cualquier carácter no-ASCII como \uXXXX para que site.py en CP1252 lo lea sin error
            $sb = New-Object System.Text.StringBuilder
            foreach ($ch in $srcPath.ToCharArray()) {
                $code = [int]$ch
                if ($ch -eq '\') { [void]$sb.Append('\\') }
                elseif ($ch -eq "'") { [void]$sb.Append("\'") }
                elseif ($code -ge 32 -and $code -le 126) { [void]$sb.Append($ch) }
                else { [void]$sb.Append(('\u{0:x4}' -f $code)) }
            }
            $pyLine = "import sys; p = '$($sb.ToString())'; p not in sys.path and sys.path.insert(0, p)`r`n"
            [System.IO.File]::WriteAllText($legacyPth, $pyLine, [System.Text.Encoding]::ASCII)
        }
    }

    # Verificación rápida de importación
    $rCheck = Invoke-LoggedProcess -Exe $pyExe -ArgList @("-c", "import webview, visionai.gui_web.app; print('OK')")
    if ($rCheck.ExitCode -ne 0) {
        throw "La verificación final falló:`n$($rCheck.StdErr)"
    }

    $finMsg = if ($ffmpegMissing) {
        "Instalación completada. Nota opcional: instala FFmpeg (winget install Gyan.FFmpeg) para Mejorar IA en vídeos."
    } else {
        "Instalación completada correctamente."
    }
    & $Report 100 "Saturn está listo" $finMsg
    Write-SetupLog "=== Configuración completada con éxito ==="
    return @{ FfmpegMissing = $ffmpegMissing }
}

if ($NoGui) {
    Run-SetupSteps -Report {
        param($pct, $title, $detail)
        if ($title) { Write-Host "[$pct%] $title - $detail" }
    } | Out-Null
    if ($LaunchAfter) {
        $exe = Join-Path $AppDir "Saturn.exe"
        if (Test-Path $exe) { Start-Process -FilePath $exe -WorkingDirectory $AppDir }
    }
    exit 0
}

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$form = New-Object System.Windows.Forms.Form
$form.Text = "Saturn — Configuración inicial"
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
$lblHead.Text = "Preparando Saturn"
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
$lblDetail.Text = "No cierres esta ventana; al terminar se abrirá Saturn automáticamente."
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
$btnCerrar.Text = "Abrir Saturn"
$btnCerrar.Location = New-Object System.Drawing.Point(400, 186)
$btnCerrar.Size = New-Object System.Drawing.Size(120, 32)
$btnCerrar.FlatStyle = "Flat"
$btnCerrar.BackColor = [System.Drawing.Color]::FromArgb(185, 103, 255)
$btnCerrar.ForeColor = [System.Drawing.Color]::White
$btnCerrar.Enabled = $false
$btnCerrar.Visible = $false
$btnCerrar.Add_Click({ $form.Close() })
$form.Controls.Add($btnCerrar)

# Estado compartido thread-safe: Run-SetupSteps corre en un Runspace en segundo plano
# para que la ventana WinForms nunca se congele («No responde») durante descargas.
$sync = [hashtable]::Synchronized(@{
    Pct    = 4
    Title  = $lblStatus.Text
    Detail = $lblDetail.Text
    Done   = $false
    Ok     = $false
    Error  = $null
})

$iss = [System.Management.Automation.Runspaces.InitialSessionState]::CreateDefault()
foreach ($fnName in @(
    "Write-SetupLog", "Test-WebView2Installed", "Find-FfmpegExe",
    "Find-UvExe", "Install-PortableUv", "Detect-NvidiaGpu",
    "Invoke-LoggedProcess", "Run-SetupSteps"
)) {
    $def = (Get-Item "Function:\$fnName").ScriptBlock.ToString()
    $iss.Commands.Add((New-Object System.Management.Automation.Runspaces.SessionStateFunctionEntry($fnName, $def)))
}
$iss.Variables.Add((New-Object System.Management.Automation.Runspaces.SessionStateVariableEntry("AppDir", $AppDir, $null)))
$iss.Variables.Add((New-Object System.Management.Automation.Runspaces.SessionStateVariableEntry("LogFile", $LogFile, $null)))
$iss.Variables.Add((New-Object System.Management.Automation.Runspaces.SessionStateVariableEntry("Sync", $sync, $null)))

$script:runspace = [runspacefactory]::CreateRunspace($iss)
$script:runspace.Open()
$script:worker = [powershell]::Create()
$script:worker.Runspace = $script:runspace
[void]$script:worker.AddScript({
    $ErrorActionPreference = "Stop"
    try {
        Run-SetupSteps -Report {
            param($pct, $title, $detail)
            if ($null -ne $pct -and $pct -ge 0 -and $pct -le 100) { $Sync.Pct = [int]$pct }
            if ($title) { $Sync.Title = [string]$title }
            if ($detail) { $Sync.Detail = [string]$detail }
        } | Out-Null
        $Sync.Ok = $true
    } catch {
        $errMsg = $_.Exception.Message
        Write-SetupLog "ERROR FATAL: $errMsg"
        $Sync.Error = $errMsg
        $Sync.Ok = $false
    } finally {
        $Sync.Done = $true
    }
})

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 120
$script:asyncHandle = $null
$script:closingDone = $false

$timer.Add_Tick({
    $pctVal = [int]$sync.Pct
    if ($pctVal -ge 0 -and $pctVal -le 100 -and $bar.Value -ne $pctVal) {
        $bar.Value = $pctVal
    }
    if ($sync.Title -and $lblStatus.Text -ne $sync.Title) {
        $lblStatus.Text = $sync.Title
    }
    if ($sync.Detail -and $lblDetail.Text -ne $sync.Detail) {
        $lblDetail.Text = $sync.Detail
    }
    if ($sync.Done -and -not $script:closingDone) {
        $script:closingDone = $true
        $timer.Stop()
        if ($sync.Ok) {
            $bar.Value = 100
            $btnCerrar.Enabled = $true
            $btnCerrar.Visible = $true
            if ($LaunchAfter) {
                $exe = Join-Path $AppDir "Saturn.exe"
                if (Test-Path $exe) {
                    Start-Process -FilePath $exe -WorkingDirectory $AppDir
                }
                $form.Close()
            }
        } else {
            $errMsg = [string]$sync.Error
            $lblStatus.Text = "Ocurrió un error durante la configuración"
            $lblStatus.ForeColor = [System.Drawing.Color]::FromArgb(255, 128, 148)
            $lblDetail.Text = "Revisa salida\setup_env.log o comprueba tu conexión a Internet."
            $btnCerrar.Text = "Cerrar"
            $btnCerrar.Enabled = $true
            $btnCerrar.Visible = $true
            [System.Windows.Forms.MessageBox]::Show(
                "No se pudo completar la configuración de Saturn:`n`n$errMsg`n`nRegistro guardado en:`n$LogFile",
                "Saturn — Error de configuración",
                [System.Windows.Forms.MessageBoxButtons]::OK,
                [System.Windows.Forms.MessageBoxIcon]::Error
            ) | Out-Null
        }
    }
})

$form.Add_Shown({
    $script:asyncHandle = $script:worker.BeginInvoke()
    $timer.Start()
})

$form.Add_FormClosed({
    try { $timer.Stop(); $timer.Dispose() } catch {}
    try {
        if ($script:asyncHandle -and $sync.Done) { $script:worker.EndInvoke($script:asyncHandle) | Out-Null }
        else { $script:worker.Stop() }
    } catch {}
    try { $script:worker.Dispose() } catch {}
    try { $script:runspace.Close(); $script:runspace.Dispose() } catch {}
})

[void]$form.ShowDialog()
if (-not $sync.Ok) { exit 1 }
exit 0
