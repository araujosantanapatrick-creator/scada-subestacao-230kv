param(
    [string]$MmsExePath = "",
    [string]$PythonFile = ""
)

$ErrorActionPreference = 'Stop'

# ============================================================
# 1. DIRETORIO DO PROJETO
# ============================================================

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

# Entrar na pasta do projeto, independentemente do diretorio atual
Push-Location -LiteralPath $Root

try {
    # O arquivo corrigido tem prioridade. Se ele nao existir, usa o nome original.
    if ([string]::IsNullOrWhiteSpace($PythonFile)) {
        $PythonCandidates = @(
            (Join-Path $Root 'scada_subestacao_230kv_corrigido.py'),
            (Join-Path $Root 'scada_subestacao_230kv.py')
        )
        $PythonFile = $PythonCandidates |
            Where-Object { Test-Path $_ -PathType Leaf } |
            Select-Object -First 1
    }
    elseif (-not [System.IO.Path]::IsPathRooted($PythonFile)) {
        $PythonFile = Join-Path $Root $PythonFile
    }

    Write-Host ""
    Write-Host "============================================" -ForegroundColor Cyan
    Write-Host "       SCADA 230 kV - EMPACOTAMENTO" -ForegroundColor Cyan
    Write-Host "============================================" -ForegroundColor Cyan
    Write-Host "Diretorio: $Root"

    # ============================================================
    # 2. VERIFICACOES INICIAIS
    # ============================================================

    if (-not $PythonFile -or -not (Test-Path $PythonFile -PathType Leaf)) {
        throw "Arquivo Python nao encontrado. Coloque scada_subestacao_230kv_corrigido.py ou scada_subestacao_230kv.py na pasta do projeto, ou informe -PythonFile."
    }

    $PythonFile = (Resolve-Path -LiteralPath $PythonFile).Path
    Write-Host "Arquivo Python: $PythonFile" -ForegroundColor Cyan

    $PythonLauncher = Get-Command py -ErrorAction SilentlyContinue
    if (-not $PythonLauncher) {
        throw "Python Launcher (py.exe) nao encontrado."
    }

    # ============================================================
    # 3. LOCALIZAR SERVIDOR MMS
    # ============================================================

    if ([string]::IsNullOrWhiteSpace($MmsExePath)) {

        $Candidates = @(
            (Join-Path $Root 'iec61850_mms_server.exe'),
            (Join-Path $Root 'build_mms\iec61850_mms_server.exe')
        )

        $MmsExePath = $Candidates |
            Where-Object { Test-Path $_ -PathType Leaf } |
            Select-Object -First 1
    }
    elseif (-not [System.IO.Path]::IsPathRooted($MmsExePath)) {

        $MmsExePath = Join-Path $Root $MmsExePath
    }

    if (-not $MmsExePath -or
        -not (Test-Path $MmsExePath -PathType Leaf)) {

        throw "Servidor MMS nao encontrado. Verifique o executavel ou informe -MmsExePath."
    }

    $MmsExePath = (Resolve-Path -LiteralPath $MmsExePath).Path
    $MmsDir = Split-Path -Parent $MmsExePath

    Write-Host "Servidor MMS: $MmsExePath" -ForegroundColor Cyan

    # ============================================================
    # 4. PREPARAR DIRETORIOS
    # ============================================================

    $DistDir = Join-Path $Root 'dist'
    $BuildDir = Join-Path $Root 'build_pyinstaller'
    $SpecDir = Join-Path $Root 'spec'

    foreach ($Directory in @($DistDir, $BuildDir, $SpecDir)) {

        if (-not (Test-Path $Directory -PathType Container)) {
            New-Item -ItemType Directory -Path $Directory -Force |
                Out-Null
        }
    }

    # ============================================================
    # 5. IDENTIFICAR BINARIOS E DLLs
    # ============================================================

    # O servidor MMS e suas DLLs serao extraidos juntos na raiz do _MEIPASS.
    # O nome de destino de cada DLL precisa ser unico para evitar sobrescrita.
    $BinaryMap = @{}
    $AdditionalBinaries = New-Object System.Collections.Generic.List[string]

    $AdditionalBinaries.Add($MmsExePath)
    $BinaryMap[(Split-Path -Leaf $MmsExePath).ToLowerInvariant()] = $MmsExePath

    # DLLs existentes na pasta do servidor MMS
    $MmsDlls = Get-ChildItem -LiteralPath $MmsDir `
        -Filter '*.dll' `
        -File `
        -ErrorAction SilentlyContinue

    foreach ($Dll in $MmsDlls) {
        $Key = $Dll.Name.ToLowerInvariant()
        if ($BinaryMap.ContainsKey($Key)) {
            if ($BinaryMap[$Key] -ne $Dll.FullName) {
                throw "Conflito: existem binarios diferentes com o mesmo nome de destino: $($Dll.Name)"
            }
        }
        else {
            $BinaryMap[$Key] = $Dll.FullName
            $AdditionalBinaries.Add($Dll.FullName)
        }
    }

    # Runtime MSYS2 UCRT64
    $UcrtBin = 'C:\msys64\ucrt64\bin'

    if (Test-Path $UcrtBin -PathType Container) {

        $RuntimeDlls = @(
            'libwinpthread-1.dll',
            'libgcc_s_seh-1.dll',
            'libstdc++-6.dll'
        )

        foreach ($RuntimeDll in $RuntimeDlls) {

            $RuntimePath = Join-Path $UcrtBin $RuntimeDll

            if (Test-Path $RuntimePath -PathType Leaf) {
                $Key = $RuntimeDll.ToLowerInvariant()
                if (-not $BinaryMap.ContainsKey($Key)) {
                    $BinaryMap[$Key] = $RuntimePath
                    $AdditionalBinaries.Add($RuntimePath)
                }
            }
        }

        # Biblioteca IEC 61850 dinamica, se existente
        $IecDlls = Get-ChildItem -LiteralPath $UcrtBin `
            -Filter 'libiec61850*.dll' `
            -File `
            -ErrorAction SilentlyContinue

        foreach ($Dll in $IecDlls) {
            $Key = $Dll.Name.ToLowerInvariant()
            if (-not $BinaryMap.ContainsKey($Key)) {
                $BinaryMap[$Key] = $Dll.FullName
                $AdditionalBinaries.Add($Dll.FullName)
            }
            elseif ($BinaryMap[$Key] -ne $Dll.FullName) {
                throw "Conflito de DLL IEC 61850: ja existe outro arquivo chamado $($Dll.Name) na pasta do servidor MMS."
            }
        }
    }

    Write-Host ""
    Write-Host "Binarios adicionais identificados:" -ForegroundColor Cyan

    foreach ($Binary in $AdditionalBinaries) {
        Write-Host "  $Binary"
    }

    # ============================================================
    # 6. VALIDAR SINTAXE PYTHON
    # ============================================================

    Write-Host ""
    Write-Host "Validando sintaxe Python..." -ForegroundColor Cyan

    & py -3 -c "import ast, pathlib, sys; ast.parse(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8')); print('Sintaxe Python valida.')" $PythonFile

    if ($LASTEXITCODE -ne 0) {
        throw "O arquivo Python apresenta erro de sintaxe. Empacotamento cancelado."
    }

    # ============================================================
    # 7. ATUALIZAR PIP
    # ============================================================

    Write-Host ""
    Write-Host "Atualizando pip..." -ForegroundColor Cyan

    & py -3 -m pip install --upgrade pip

    if ($LASTEXITCODE -ne 0) {
        throw "Falha ao atualizar pip."
    }

    # ============================================================
    # 8. INSTALAR DEPENDENCIAS PYTHON
    # ============================================================

    Write-Host ""
    Write-Host "Instalando dependencias Python..." -ForegroundColor Cyan

    & py -3 -m pip install `
        pyinstaller `
        customtkinter `
        matplotlib `
        scapy

    if ($LASTEXITCODE -ne 0) {
        throw "Falha ao instalar dependencias Python."
    }

    # ============================================================
    # 9. CONFIGURAR PYINSTALLER
    # ============================================================

    $BuildArgs = @(
        '--noconfirm',
        '--clean',
        '--onefile',
        '--windowed',
        '--name', 'SCADA_230kV',
        '--distpath', $DistDir,
        '--workpath', $BuildDir,
        '--specpath', $SpecDir,
        '--collect-all', 'customtkinter',
        '--collect-all', 'matplotlib',
        '--collect-all', 'scapy'
    )

    # Incorporar servidor MMS e DLLs
    foreach ($Binary in $AdditionalBinaries) {

        if (-not (Test-Path $Binary -PathType Leaf)) {
            throw "Binario nao encontrado: $Binary"
        }

        $BuildArgs += @(
            '--add-binary',
            "$Binary;."
        )
    }

    # Arquivo principal Python
    $BuildArgs += $PythonFile

    # ============================================================
    # 10. REMOVER EXECUTAVEL ANTERIOR
    # ============================================================

    $Output = Join-Path $DistDir 'SCADA_230kV.exe'

    if (Test-Path $Output -PathType Leaf) {
        Remove-Item $Output -Force
    }

    # ============================================================
    # 11. EXECUTAR EMPACOTAMENTO
    # ============================================================

    Write-Host ""
    Write-Host "Iniciando empacotamento..." -ForegroundColor Cyan
    Write-Host "Diretorio de trabalho: $Root"

    & py -3 -m PyInstaller @BuildArgs

    if ($LASTEXITCODE -ne 0) {
        throw "Falha durante o empacotamento pelo PyInstaller."
    }

    # ============================================================
    # 12. VALIDAR RESULTADO
    # ============================================================

    if (-not (Test-Path $Output -PathType Leaf)) {
        throw "Executavel final nao encontrado: $Output"
    }

    $File = Get-Item -LiteralPath $Output

    Write-Host ""
    Write-Host "============================================" -ForegroundColor Green
    Write-Host "       EMPACOTAMENTO CONCLUIDO!" -ForegroundColor Green
    Write-Host "============================================" -ForegroundColor Green
    Write-Host "Arquivo: $Output" -ForegroundColor Green
    Write-Host "Tamanho: $([math]::Round($File.Length / 1MB, 2)) MB"
    Write-Host ""
}
finally {
    Pop-Location
}
