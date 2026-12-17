param(
    [string]$MmsExePath = "",
    [string]$GooseExePath = "",
    [string]$PythonFile = "",
    [string]$UcrtBinPath = "C:\msys64\ucrt64\bin",
    [string]$TsharkDir = "C:\Program Files\Wireshark"
)

$ErrorActionPreference = 'Stop'

function Add-BinaryUnique {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][hashtable]$Map,
        [Parameter(Mandatory = $true)][AllowEmptyCollection()][System.Collections.Generic.List[string]]$List
    )

    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Binario/DLL nao encontrado: $Path"
    }

    $Resolved = (Resolve-Path -LiteralPath $Path).Path
    $Name = [System.IO.Path]::GetFileName($Resolved)
    $Key = $Name.ToLowerInvariant()

    if ($Map.ContainsKey($Key)) {
        if ([string]::Equals($Map[$Key], $Resolved, [System.StringComparison]::OrdinalIgnoreCase)) {
            return
        }
        throw "Conflito: existem arquivos diferentes com o mesmo nome de destino '$Name': '$($Map[$Key])' e '$Resolved'."
    }

    $Map[$Key] = $Resolved
    $null = $List.Add($Resolved)
}

function Quote-ProcessArgument {
    param([string]$Value)
    return '"' + $Value.Replace('"', '\"') + '"'
}

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location -LiteralPath $Root

try {
    Write-Host ""
    Write-Host "============================================" -ForegroundColor Cyan
    Write-Host "       SCADA 230 kV - EMPACOTAMENTO" -ForegroundColor Cyan
    Write-Host "============================================" -ForegroundColor Cyan
    Write-Host "Diretorio: $Root"

    # 1. Arquivo principal
    if ([string]::IsNullOrWhiteSpace($PythonFile)) {
        $PythonCandidates = @(
            (Join-Path $Root 'scada_subestacao_230kv.py'),
            (Join-Path $Root 'scada_subestacao_230kv_corrigido.py')
        )
        $PythonFile = $PythonCandidates |
            Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
            Select-Object -First 1
    }
    elseif (-not [System.IO.Path]::IsPathRooted($PythonFile)) {
        $PythonFile = Join-Path $Root $PythonFile
    }

    if (-not $PythonFile -or -not (Test-Path -LiteralPath $PythonFile -PathType Leaf)) {
        throw "Arquivo Python principal nao encontrado na pasta: $Root. Informe -PythonFile se necessario."
    }
    $PythonFile = (Resolve-Path -LiteralPath $PythonFile).Path
    Write-Host "Arquivo principal: $PythonFile" -ForegroundColor Cyan

    $PythonLauncher = Get-Command py -ErrorAction SilentlyContinue
    if (-not $PythonLauncher) { throw "Python Launcher (py.exe) nao encontrado." }

    # 2. Localizar executavel MMS
    if ([string]::IsNullOrWhiteSpace($MmsExePath)) {
        $MmsCandidates = @(
            (Join-Path $Root 'iec61850_mms_server.exe'),
            (Join-Path $Root 'build_mms\iec61850_mms_server.exe')
        )
        $MmsExePath = $MmsCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    }
    elseif (-not [System.IO.Path]::IsPathRooted($MmsExePath)) {
        $MmsExePath = Join-Path $Root $MmsExePath
    }

    if (-not $MmsExePath -or -not (Test-Path -LiteralPath $MmsExePath -PathType Leaf)) {
        throw "Servidor MMS nao encontrado. Informe -MmsExePath ou coloque-o na pasta do projeto/build_mms."
    }
    $MmsExePath = (Resolve-Path -LiteralPath $MmsExePath).Path
    $MmsDir = Split-Path -Parent $MmsExePath

    # 3.1 Publicar o assinante .NET como executavel autocontido
    $DotNet = Get-Command dotnet -ErrorAction SilentlyContinue
    if (-not $DotNet) { throw "dotnet.exe nao encontrado. Instale/verifique o .NET SDK." }

    $SubscriberProject = 'C:\GOOSE_Subscriber\GOOSE_Subscriber\GOOSE_Subscriber.csproj'
    if (-not (Test-Path -LiteralPath $SubscriberProject -PathType Leaf)) {
        throw "Projeto C# do assinante nao encontrado: $SubscriberProject"
    }

    $GoosePublishDir = Join-Path $Root 'build_goose_selfcontained'
    if (Test-Path -LiteralPath $GoosePublishDir -PathType Container) {
        Remove-Item -LiteralPath $GoosePublishDir -Recurse -Force
    }
    New-Item -ItemType Directory -Path $GoosePublishDir -Force | Out-Null

    Write-Host ""
    Write-Host "Publicando GOOSE Subscriber (.NET autocontido win-x64)..." -ForegroundColor Cyan
    & $DotNet.Source publish $SubscriberProject -c Release -r win-x64 --self-contained true `
        -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true `
        -p:EnableCompressionInSingleFile=true -o $GoosePublishDir
    if ($LASTEXITCODE -ne 0) { throw "Falha ao publicar o GOOSE Subscriber .NET." }

    $PublishedGooseExe = Join-Path $GoosePublishDir 'goose_subscriber.exe'
    if (-not (Test-Path -LiteralPath $PublishedGooseExe -PathType Leaf)) {
        throw "A publicacao .NET terminou sem gerar goose_subscriber.exe em $GoosePublishDir"
    }
    $GooseExePath = (Resolve-Path -LiteralPath $PublishedGooseExe).Path
    $GooseDir = Split-Path -Parent $GooseExePath

    $GooseConfigPath = Join-Path $Root 'Configuration\goose-config.json'
    if (-not (Test-Path -LiteralPath $GooseConfigPath -PathType Leaf)) {
        throw "Configuracao GOOSE obrigatoria nao encontrada: $GooseConfigPath"
    }
    try {
        $null = Get-Content -LiteralPath $GooseConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json -ErrorAction Stop
    }
    catch {
        throw "goose-config.json invalido: $($_.Exception.Message)"
    }

    Write-Host "Servidor MMS: $MmsExePath" -ForegroundColor Cyan
    Write-Host "GOOSE Subscriber: $GooseExePath" -ForegroundColor Cyan

    # 3. Modulos Python obrigatorios
    $SclExportPath = Join-Path $Root 'scl_export.py'
    $GooseBridgePath = Join-Path $Root 'goose_subscriber_bridge.py'
    foreach ($RequiredModule in @($SclExportPath, $GooseBridgePath)) {
        if (-not (Test-Path -LiteralPath $RequiredModule -PathType Leaf)) {
            throw "Modulo Python obrigatorio nao encontrado: $RequiredModule"
        }
    }

    $MainSource = Get-Content -LiteralPath $PythonFile -Raw -Encoding UTF8
    $BridgeSource = Get-Content -LiteralPath $GooseBridgePath -Raw -Encoding UTF8
    if ($MainSource -notmatch 'goose_subscriber_bridge' -or $MainSource -notmatch 'GooseSubscriberModule') {
        throw "O arquivo principal selecionado nao referencia GooseSubscriberModule. Compilacao cancelada."
    }
    if ($BridgeSource -notmatch 'class\s+GooseSubscriberModule\b') {
        throw "goose_subscriber_bridge.py nao contem a classe GooseSubscriberModule. Compilacao cancelada."
    }

    # 4. Diretorios e inventario de binarios
    $DistDir = Join-Path $Root 'dist'
    $BuildDir = Join-Path $Root 'build_pyinstaller'
    $SpecDir = Join-Path $Root 'spec'
    $StageDir = Join-Path $Root 'dist_staging'
    foreach ($Directory in @($DistDir, $BuildDir, $SpecDir, $StageDir)) {
        if (-not (Test-Path -LiteralPath $Directory -PathType Container)) {
            New-Item -ItemType Directory -Path $Directory -Force | Out-Null
        }
    }

    $BinaryMap = @{}
    $AdditionalBinaries = New-Object 'System.Collections.Generic.List[string]'
    Add-BinaryUnique -Path $MmsExePath -Map $BinaryMap -List $AdditionalBinaries
    Add-BinaryUnique -Path $GooseExePath -Map $BinaryMap -List $AdditionalBinaries

    $DllDirectories = @($Root, $MmsDir, $GooseDir) | Select-Object -Unique
    foreach ($DllDirectory in $DllDirectories) {
        if (Test-Path -LiteralPath $DllDirectory -PathType Container) {
            Get-ChildItem -LiteralPath $DllDirectory -Filter '*.dll' -File -ErrorAction SilentlyContinue |
                ForEach-Object { Add-BinaryUnique -Path $_.FullName -Map $BinaryMap -List $AdditionalBinaries }
        }
    }

    # DLL IEC 61850
    $UcrtBin = $UcrtBinPath
    if (-not (Test-Path -LiteralPath $UcrtBin -PathType Container)) {
        throw "Diretorio MSYS2 UCRT64 nao encontrado: $UcrtBin. Informe -UcrtBinPath se estiver em outro local."
    }
    $IecDllCandidates = @(
        (Join-Path $Root 'libiec61850.dll'),
        (Join-Path $MmsDir 'libiec61850.dll'),
        (Join-Path $GooseDir 'libiec61850.dll'),
        (Join-Path $UcrtBin 'libiec61850.dll')
    )
    $IecDllPath = $IecDllCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    if (-not $IecDllPath) { throw "libiec61850.dll nao encontrada na pasta do projeto, MMS, GOOSE ou MSYS2 UCRT64." }
    Add-BinaryUnique -Path $IecDllPath -Map $BinaryMap -List $AdditionalBinaries

    # Runtimes UCRT64
    $RuntimeDlls = @('libwinpthread-1.dll', 'libgcc_s_seh-1.dll', 'libstdc++-6.dll')
    foreach ($RuntimeDll in $RuntimeDlls) {
        $RuntimePath = Join-Path $UcrtBin $RuntimeDll
        if (-not (Test-Path -LiteralPath $RuntimePath -PathType Leaf)) {
            throw "Runtime obrigatorio nao encontrado: $RuntimePath"
        }
        Add-BinaryUnique -Path $RuntimePath -Map $BinaryMap -List $AdditionalBinaries
    }

    # 4.1 Tshark + DLLs do Wireshark em subpasta 'wireshark'
    $TsharkExe = Join-Path $TsharkDir 'tshark.exe'
    if (-not (Test-Path -LiteralPath $TsharkExe -PathType Leaf)) {
        throw "tshark.exe nao encontrado em '$TsharkDir'. Informe -TsharkDir ou instale o Wireshark."
    }

    $WiresharkRoot = (Resolve-Path -LiteralPath $TsharkDir).Path
    $WiresharkFiles = @(Get-ChildItem -LiteralPath $WiresharkRoot -File -Recurse)
    if ($WiresharkFiles.Count -eq 0) {
        throw "A pasta do Wireshark esta vazia."
    }

    Write-Host ""
    Write-Host "Binarios/DLLs que serao incorporados no executavel:" -ForegroundColor Cyan
    foreach ($Binary in $AdditionalBinaries) { Write-Host "  $Binary" }
    Write-Host "  [wireshark\] $($WiresharkFiles.Count) arquivos (instalacao completa)"

    # 5. Validar sintaxe
    Write-Host ""
    Write-Host "Validando sintaxe dos arquivos Python..." -ForegroundColor Cyan
    $PythonFilesToCheck = @($PythonFile, $GooseBridgePath, $SclExportPath)
    foreach ($PyFile in $PythonFilesToCheck) {
        & $PythonLauncher.Source -3 -c "import ast,pathlib,sys; ast.parse(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8')); print('OK:',sys.argv[1])" $PyFile
        if ($LASTEXITCODE -ne 0) { throw "Erro de sintaxe em: $PyFile" }
    }

    # 6. Dependencias Python
    Write-Host ""
    Write-Host "Instalando dependencias Python..." -ForegroundColor Cyan
    & $PythonLauncher.Source -3 -m pip install --upgrade pip pyinstaller customtkinter matplotlib scapy cryptography
    if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar/atualizar dependencias Python." }

    # 7. Argumentos PyInstaller
    $BuildArgs = @(
        '--noconfirm', '--clean', '--onefile', '--windowed',
        '--name', 'SCADA_230kV',
        '--distpath', $StageDir,
        '--workpath', $BuildDir,
        '--specpath', $SpecDir,
        '--collect-all', 'customtkinter',
        '--collect-all', 'matplotlib',
        '--collect-all', 'scapy',
        '--hidden-import', 'goose_subscriber_bridge',
        '--hidden-import', 'scl_export',
        '--hidden-import', 'scapy.all',
        '--add-data', ($GooseConfigPath + ';Configuration')
    )

    foreach ($Binary in $AdditionalBinaries) {
        $BuildArgs += @('--add-binary', ($Binary + ';.'))
    }
    $BuildArgs += @('--add-data', ($WiresharkRoot + ';wireshark'))
    $BuildArgs += $PythonFile

    # 8. Compilar em staging
    $OutputStaged = Join-Path $StageDir 'SCADA_230kV.exe'
    $OutputFinal = Join-Path $DistDir 'SCADA_230kV.exe'
    if (Test-Path -LiteralPath $OutputStaged -PathType Leaf) { Remove-Item -LiteralPath $OutputStaged -Force }

    $LogPyInstaller = Join-Path $Root 'pyinstaller_build.log'
    $StdOutLog = Join-Path $Root 'pyinstaller_stdout.tmp'
    $StdErrLog = Join-Path $Root 'pyinstaller_stderr.tmp'
    foreach ($LogFile in @($LogPyInstaller, $StdOutLog, $StdErrLog)) {
        if (Test-Path -LiteralPath $LogFile -PathType Leaf) { Remove-Item -LiteralPath $LogFile -Force }
    }

    $PyArgs = @('-3', '-m', 'PyInstaller') + $BuildArgs
    $QuotedArgs = ($PyArgs | ForEach-Object { Quote-ProcessArgument ([string]$_) }) -join ' '

    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Yellow
    Write-Host "CRIANDO O EXECUTAVEL SCADA_230kV.exe" -ForegroundColor Yellow
    Write-Host "O PyInstaller esta em execucao. Aguarde; esta etapa pode demorar." -ForegroundColor Yellow
    Write-Host "Log completo: $LogPyInstaller" -ForegroundColor DarkGray
    Write-Host "============================================================" -ForegroundColor Yellow

    $BuildClock = [System.Diagnostics.Stopwatch]::StartNew()
    $PyProcess = Start-Process -FilePath $PythonLauncher.Source -ArgumentList $QuotedArgs -WorkingDirectory $Root -NoNewWindow -PassThru -RedirectStandardOutput $StdOutLog -RedirectStandardError $StdErrLog
    $LastShownLine = ''
    $Spinner = @('|', '/', '-', '\')
    $SpinnerIndex = 0

    while (-not $PyProcess.HasExited) {
        Start-Sleep -Seconds 1
        $CurrentLine = ''
        foreach ($LiveLog in @($StdErrLog, $StdOutLog)) {
            if (Test-Path -LiteralPath $LiveLog -PathType Leaf) {
                $CandidateLine = Get-Content -LiteralPath $LiveLog -Encoding UTF8 -Tail 1 -ErrorAction SilentlyContinue
                if ($CandidateLine) { $CurrentLine = [string]$CandidateLine; break }
            }
        }

        if ($CurrentLine -and $CurrentLine -ne $LastShownLine) {
            Write-Host ("[PyInstaller] " + $CurrentLine) -ForegroundColor Gray
            $LastShownLine = $CurrentLine
        }

        $Elapsed = [int]$BuildClock.Elapsed.TotalSeconds
        $Status = "Compilando ha $Elapsed segundos. " + $Spinner[$SpinnerIndex % $Spinner.Length]
        Write-Progress -Activity 'Criando SCADA_230kV.exe' -Status $Status -PercentComplete 0
        $SpinnerIndex++
    }

    $PyProcess.Refresh()
    $PyProcess.WaitForExit()
    $BuildClock.Stop()
    Write-Progress -Activity 'Criando SCADA_230kV.exe' -Completed

    $CombinedLog = New-Object 'System.Text.StringBuilder'
    if (Test-Path -LiteralPath $StdOutLog -PathType Leaf) {
        $null = $CombinedLog.AppendLine((Get-Content -LiteralPath $StdOutLog -Raw -Encoding UTF8))
    }
    if (Test-Path -LiteralPath $StdErrLog -PathType Leaf) {
        $null = $CombinedLog.AppendLine((Get-Content -LiteralPath $StdErrLog -Raw -Encoding UTF8))
    }
    [System.IO.File]::WriteAllText($LogPyInstaller, $CombinedLog.ToString(), [System.Text.UTF8Encoding]::new($false))
    Remove-Item -LiteralPath $StdOutLog, $StdErrLog -Force -ErrorAction SilentlyContinue

    $ExitCode = $null
    try { $ExitCode = $PyProcess.ExitCode } catch { $ExitCode = $null }
    $BuildLogText = ''
    if (Test-Path -LiteralPath $LogPyInstaller -PathType Leaf) {
        $BuildLogText = Get-Content -LiteralPath $LogPyInstaller -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
    }
    $HasBuildComplete = $BuildLogText -match '(?im)^\s*\d+\s+INFO:\s+Build complete!'
    $HasStagedExecutable = Test-Path -LiteralPath $OutputStaged -PathType Leaf

    Write-Host ""
    if ($null -eq $ExitCode -or [string]::IsNullOrWhiteSpace([string]$ExitCode)) {
        if ($HasBuildComplete -and $HasStagedExecutable) {
            $ExitCode = 0
            Write-Warning "O processo nao forneceu ExitCode; sucesso confirmado pelo log 'Build complete!' e pelo executavel recem-gerado."
        }
        else {
            throw "Nao foi possivel obter o codigo de saida do PyInstaller e nao ha evidencias suficientes de compilacao concluida. Consulte $LogPyInstaller"
        }
    }

    Write-Host ("PyInstaller encerrou apos " + [int]$BuildClock.Elapsed.TotalSeconds + " segundos. Codigo de saida: " + $ExitCode) -ForegroundColor Cyan

    if ([int]$ExitCode -ne 0) {
        throw "PyInstaller falhou (codigo $ExitCode). Consulte $LogPyInstaller"
    }
    if (-not $HasStagedExecutable) {
        throw "PyInstaller retornou sucesso, mas o executavel nao foi encontrado: $OutputStaged"
    }
    if (-not $HasBuildComplete) {
        throw "O executavel existe, mas o log nao contem a confirmacao 'Build complete!'. O resultado nao sera promovido. Consulte $LogPyInstaller"
    }

    $StagedFile = Get-Item -LiteralPath $OutputStaged
    if ($StagedFile.Length -lt 1MB) { throw "Executavel gerado parece incompleto (menor que 1 MB). Versao anterior preservada." }

    if (Test-Path -LiteralPath $OutputFinal -PathType Leaf) {
        $RunningScada = Get-Process -Name 'SCADA_230kV' -ErrorAction SilentlyContinue
        if ($RunningScada) {
            throw "Feche o SCADA_230kV.exe em execucao antes de substituir '$OutputFinal'."
        }
        $BackupFinal = "$OutputFinal.bak_anterior"
        if (Test-Path -LiteralPath $BackupFinal) {
            $BackupFinal = "$OutputFinal.bak_$(Get-Date -Format 'yyyyMMdd_HHmmss')"
        }
        [System.IO.File]::Replace($OutputStaged, $OutputFinal, $BackupFinal, $true)
        Write-Host "Versao anterior preservada em: $BackupFinal" -ForegroundColor Yellow
    }
    else {
        [System.IO.File]::Move($OutputStaged, $OutputFinal)
    }
    $FinalFile = Get-Item -LiteralPath $OutputFinal

    Write-Host ""
    Write-Host "============================================" -ForegroundColor Green
    Write-Host "       EMPACOTAMENTO CONCLUIDO" -ForegroundColor Green
    Write-Host "============================================" -ForegroundColor Green
    Write-Host "Executavel: $OutputFinal" -ForegroundColor Green
    Write-Host "Tamanho: $([math]::Round($FinalFile.Length / 1MB, 2)) MB"
    Write-Host "Log: $LogPyInstaller"
    Write-Host "A compilacao nao executa testes funcionais de MMS/GOOSE; valide-os na VM."
}
finally {
    Pop-Location
}