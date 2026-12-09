# codec-forge - agente de conversion para Windows
# Uso:  powershell -ExecutionPolicy Bypass -File C:\codec-worker\worker.ps1
# Pide trabajo al mini PC cada 10 s: no abre ningun puerto.

$ErrorActionPreference = "Stop"

$Server     = "http://SERVIDOR:8099"
$Name       = "mi-pc"
$MediaRoot  = "\\NAS\Biblioteca"
$OutputRoot = "\\NAS\Biblioteca\HandBrake\Convertidos"

$Here    = Split-Path -Parent $MyInvocation.MyCommand.Path
$Presets = Join-Path $Here "presets.json"
$Logs    = Join-Path $Here "logs"
$null    = New-Item -ItemType Directory -Force -Path $Logs
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

function Write-Log([string]$m) {
    $line = "{0}  {1}" -f (Get-Date -Format "HH:mm:ss"), $m
    Write-Host $line
    Add-Content -Path (Join-Path $Logs "worker.log") -Value $line
}

function Post-Json([string]$Path, $Body, [int]$Timeout = 30) {
    # PowerShell 5.1 codifica el cuerpo y decodifica la respuesta como Latin-1:
    # con nombres que llevan acentos (o caracteres invisibles) las rutas llegaban
    # corruptas y el JSON de vuelta rompia la peticion. Se hace en UTF-8 a mano.
    $json = $Body | ConvertTo-Json -Depth 5 -Compress
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
    $resp = Invoke-WebRequest -Uri ($Server + $Path) -Method Post -Body $bytes `
        -ContentType "application/json; charset=utf-8" -TimeoutSec $Timeout -UseBasicParsing
    $ms = $resp.RawContentStream
    $ms.Position = 0
    $text = [System.Text.Encoding]::UTF8.GetString($ms.ToArray())
    if ([string]::IsNullOrWhiteSpace($text)) { return [pscustomobject]@{} }
    return $text | ConvertFrom-Json
}

function Quote-Arg([string]$a) {
    if ($a -notmatch '[\s"]') { return $a }
    $e = [regex]::Replace($a, '(\\*)"', '$1$1\"')
    $e = [regex]::Replace($e, '(\\+)$', '$1$1')
    return '"' + $e + '"'
}

function Read-New([string]$Path, [ref]$Pos) {
    if (-not (Test-Path -LiteralPath $Path)) { return "" }
    try {
        $fs = [System.IO.File]::Open($Path, [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
    } catch { return "" }
    try {
        if ($fs.Length -le $Pos.Value) { return "" }
        $fs.Position = $Pos.Value
        $n = [int]($fs.Length - $Pos.Value)
        $bytes = New-Object byte[] $n
        $read = $fs.Read($bytes, 0, $n)
        $Pos.Value = $Pos.Value + $read
        return [System.Text.Encoding]::UTF8.GetString($bytes, 0, $read)
    } finally { $fs.Dispose() }
}

Add-Type -Namespace Win32 -Name Nt -ErrorAction SilentlyContinue -MemberDefinition @"
[System.Runtime.InteropServices.DllImport("ntdll.dll")]
public static extern int NtSuspendProcess(System.IntPtr hProcess);
[System.Runtime.InteropServices.DllImport("ntdll.dll")]
public static extern int NtResumeProcess(System.IntPtr hProcess);
"@

function Suspend-Proc($proc) {
    try {
        $h = (Get-Process -Id $proc.Id).Handle
        [void][Win32.Nt]::NtSuspendProcess($h)
        return $true
    } catch { return $false }
}

function Resume-Proc($proc) {
    try {
        $h = (Get-Process -Id $proc.Id).Handle
        [void][Win32.Nt]::NtResumeProcess($h)
        return $true
    } catch { return $false }
}

function Get-HandBrake {
    $found = Get-ChildItem -LiteralPath $Here -Filter "HandBrakeCLI.exe" -Recurse -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $found) { throw "no encuentro HandBrakeCLI.exe dentro de $Here" }
    return $found.FullName
}

function Invoke-Job($Job) {
    $jid = [int]$Job.job_id
    Write-Log ("trabajo {0}: {1}" -f $jid, $Job.name)

    # el perfil se pide al servidor en cada trabajo: misma version que en la GUI
    try {
        Invoke-WebRequest -Uri ($Server + "/api/presets/file") -OutFile $Presets -TimeoutSec 60 | Out-Null
    } catch {
        Write-Log ("aviso: no pude descargar el perfil: {0}" -f $_.Exception.Message)
    }

    $exe = Get-HandBrake
    $argv = New-Object System.Collections.ArrayList
    $i = 0
    foreach ($a in $Job.cmd) {
        $x = [string]$a
        if ($x.StartsWith("/presets/"))     { $x = Join-Path $Here ($x.Substring(9)) }
        elseif ($x.StartsWith("/media/"))   { $x = $MediaRoot + $x.Substring(6) }
        elseif ($x.StartsWith("/output/"))  { $x = $OutputRoot + $x.Substring(7) }
        if ($i -eq 0) { $x = $exe }
        [void]$argv.Add($x)
        $i++
    }

    # comprobacion previa: si el origen no es accesible (nombre no representable en
    # Windows, ruta demasiado larga, permisos) se avisa claro en vez de dejar el
    # trabajo clavado con un "No title found" a 0 %
    $src = $null
    for ($k = 0; $k -lt $argv.Count - 1; $k++) {
        if ($argv[$k] -eq "-i") { $src = $argv[$k + 1]; break }
    }
    if ($src -and -not (Test-Path -LiteralPath $src)) {
        $msg = "no encuentro el fichero de origen en este PC: $src"
        Write-Log $msg
        try {
            Post-Json ("/api/worker/{0}/finish" -f $jid) @{ worker = $Name; rc = 1; log = $msg } 60 | Out-Null
        } catch { }
        return
    }

    $argStr = (($argv | Select-Object -Skip 1) | ForEach-Object { Quote-Arg $_ }) -join " "
    $outLog = Join-Path $Logs ("job-{0}.out" -f $jid)
    $errLog = Join-Path $Logs ("job-{0}.err" -f $jid)
    Remove-Item -LiteralPath $outLog, $errLog -ErrorAction SilentlyContinue

    $proc = Start-Process -FilePath $exe -ArgumentList $argStr `
        -RedirectStandardOutput $outLog -RedirectStandardError $errLog `
        -NoNewWindow -PassThru
    try { $proc.PriorityClass = "BelowNormal" } catch { }
    Write-Log ("lanzado (pid {0})" -f $proc.Id)

    $posO = 0; $posE = 0; $buf = ""
    $lastPost = [datetime]::MinValue
    $lastHb = Get-Date
    $rxPct = [regex]'Encoding:\s*task\s+\d+\s+of\s+\d+,\s*([\d.]+)\s*%'
    $rxFps = [regex]'([\d.]+)\s*fps'
    $rxEta = [regex]'ETA\s+(?:(\d+)h)?(?:(\d+)m)?(\d+)s'
    $cancelled = $false
    $paused = $false
    $lastPct = 0.0

    while (-not $proc.HasExited) {
        # en pausa: el proceso está congelado, solo se vigila al servidor
        if ($paused) {
            try {
                $ans = Post-Json ("/api/worker/{0}/progress" -f $jid) `
                    @{ worker = $Name; pct = $lastPct; message = "en pausa" } 20
                if ($ans.cancel) {
                    Write-Log "cancelado por el servidor"
                    $cancelled = $true
                    Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
                    break
                } elseif (-not $ans.pause) {
                    if (Resume-Proc $proc) { Write-Log "reanudado" }
                    $paused = $false
                }
            } catch { }
            Start-Sleep -Seconds 3
            continue
        }
        $chunk = (Read-New $outLog ([ref]$posO)) + (Read-New $errLog ([ref]$posE))
        if ($chunk) {
            $buf += $chunk
            $parts = $buf -split "[`r`n]+"
            $buf = $parts[$parts.Count - 1]
            if ($buf.Length -gt 4000) { $buf = $buf.Substring($buf.Length - 2000) }
            $complete = @()
            if ($parts.Count -gt 1) { $complete = $parts[0..($parts.Count - 2)] }
            foreach ($line in $complete) {
                $m = $rxPct.Match($line)
                if (-not $m.Success) { continue }
                if (((Get-Date) - $lastPost).TotalSeconds -lt 3) { continue }
                $lastPost = Get-Date
                $pct = [double]$m.Groups[1].Value
                $lastPct = $pct
                $fps = $null
                $fm = $rxFps.Match($line)
                if ($fm.Success) { $fps = [double]$fm.Groups[1].Value }
                $eta = $null
                $em = $rxEta.Match($line)
                if ($em.Success) {
                    $h = 0; $mi = 0
                    if ($em.Groups[1].Success) { $h = [int]$em.Groups[1].Value }
                    if ($em.Groups[2].Success) { $mi = [int]$em.Groups[2].Value }
                    $eta = ($h * 3600) + ($mi * 60) + [int]$em.Groups[3].Value
                }
                try {
                    $ans = Post-Json ("/api/worker/{0}/progress" -f $jid) `
                        @{ worker = $Name; pct = $pct; fps = $fps; eta = $eta; message = $line.Trim() } 20
                    if ($ans.cancel) {
                        Write-Log "cancelado por el servidor"
                        $cancelled = $true
                        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
                        break
                    }
                    if ($ans.pause -and -not $paused) {
                        if (Suspend-Proc $proc) {
                            $paused = $true
                            Write-Log "pausado por el servidor"
                        }
                    }
                } catch { }
            }
        }
        if ($cancelled) { break }
        if (((Get-Date) - $lastHb).TotalSeconds -ge 20) {
            $lastHb = Get-Date
            try {
                Post-Json "/api/worker/heartbeat" @{ worker = $Name; host = $env:COMPUTERNAME; version = "1" } 15 | Out-Null
            } catch { }
        }
        Start-Sleep -Milliseconds 700
    }

    # el codigo de salida de Start-Process se pierde si el proceso acaba rapido:
    # se espera sin limite, se refresca el objeto y, si aun asi no hay codigo, se
    # deduce del propio registro de HandBrake.
    $rc = $null
    try {
        if (-not $proc.WaitForExit(60000)) { $null = $proc.WaitForExit(5000) }
        $proc.Refresh()
        if ($proc.HasExited) { $rc = $proc.ExitCode }
    } catch { }
    $tail = ""
    foreach ($f in @($outLog, $errLog)) {
        if (Test-Path -LiteralPath $f) {
            $tail += ((Get-Content -LiteralPath $f -Tail 20 -ErrorAction SilentlyContinue) -join "`n")
        }
    }
    if (-not $cancelled) {
        # deja que el NAS confirme el fichero antes de avisar al servidor
        Start-Sleep -Seconds 8
    }
    if ($null -eq $rc) {
        if ($tail -match "work result = 0" -or $tail -match "Encode done!") { $rc = 0 }
        elseif ($cancelled) { $rc = 130 }
        else { $rc = 1 }
    }
    try {
        Post-Json ("/api/worker/{0}/finish" -f $jid) @{ worker = $Name; rc = [int]$rc; log = $tail } 300 | Out-Null
        Write-Log ("trabajo {0} terminado (codigo {1})" -f $jid, $rc)
    } catch {
        Write-Log ("no pude entregar el resultado del trabajo {0}: {1}" -f $jid, $_.Exception.Message)
    }
}

# --- arranque ---
# una sola instancia por máquina: dos agentes a la vez convertirían dos trabajos
# en paralelo y se pelearían por la CPU
$mtx = New-Object System.Threading.Mutex($false, ("Global\codec-worker-" + $Name))
if (-not $mtx.WaitOne(0)) {
    Write-Log "ya hay otra instancia de '$Name' en marcha; esta se cierra"
    exit 0
}

try { $exe0 = Get-HandBrake } catch { Write-Log $_.Exception.Message; exit 1 }
if (-not (Test-Path -LiteralPath $MediaRoot)) {
    Write-Log ("AVISO: no veo {0} (mapea el recurso del NAS antes de usarlo)" -f $MediaRoot)
}
Write-Log ("agente '{0}' conectado a {1} (HandBrake: {2})" -f $Name, $Server, $exe0)

while ($true) {
    try {
        $ans = Post-Json "/api/worker/claim" @{ worker = $Name; host = $env:COMPUTERNAME; version = "1" } 30
    } catch {
        Write-Log ("sin conexion con el servidor: {0}" -f $_.Exception.Message)
        Start-Sleep -Seconds 15
        continue
    }
    if ($ans.job -and -not $ans.job.error -and $ans.job.job_id) {
        Invoke-Job $ans.job
    } else {
        Start-Sleep -Seconds 10
    }
}
