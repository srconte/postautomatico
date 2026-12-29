# Instala o ajudante dos Cortes Roblox no Windows. Tudo fica em %LOCALAPPDATA%\CortesRoblox. Nao pede administrador.
# (sem acentos de proposito: o PowerShell antigo do Windows troca as letras)
param([string]$Painel, [string]$Chave)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$Pasta = Join-Path $env:LOCALAPPDATA 'CortesRoblox'
$Atalho = Join-Path ([Environment]::GetFolderPath('Startup')) 'Ajudante Cortes Roblox.lnk'
$Fonte = 'https://raw.githubusercontent.com/srconte/postautomatico/HEAD/ajudante'

function Parar { Get-Process deno, yt-dlp -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$Pasta*" } | Stop-Process -Force }

if ($Painel -eq 'remover') {
  Parar; Start-Sleep 1
  Remove-Item $Atalho -Force -ErrorAction SilentlyContinue
  Remove-Item $Pasta -Recurse -Force -ErrorAction SilentlyContinue
  Write-Host 'Ajudante removido.'; return
}
if ($Painel -notmatch '^https?://[A-Za-z0-9.:_-]+$' -or $Chave -notmatch '^[A-Za-z0-9_-]{20,}$') {
  Write-Host 'Copie o comando inteiro que aparece no painel, em Buscar videos.'; return
}
Write-Host 'Instalando o ajudante (uns 100 MB, 1 ou 2 minutos)...'
New-Item -ItemType Directory -Force $Pasta | Out-Null
Parar; Start-Sleep 1
$Zip = Join-Path $Pasta 'deno.zip'
Invoke-WebRequest -UseBasicParsing 'https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip' -OutFile $Zip
Expand-Archive $Zip $Pasta -Force
Remove-Item $Zip
Invoke-WebRequest -UseBasicParsing 'https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe' -OutFile (Join-Path $Pasta 'yt-dlp.exe')
Invoke-WebRequest -UseBasicParsing "$Fonte/ajudante.js" -OutFile (Join-Path $Pasta 'ajudante.js')
[IO.File]::WriteAllText((Join-Path $Pasta 'config.json'), "{`"painel`": `"$Painel`", `"chave`": `"$Chave`"}")

$Site = $Painel -replace '^https?://', ''
$Lista = "run --no-prompt `"--allow-net=$Site`" `"--allow-read=$Pasta`" `"--allow-write=$Pasta`" `"--allow-run=$Pasta\yt-dlp.exe`" `"$Pasta\ajudante.js`" `"$Pasta`""
$Link = (New-Object -ComObject WScript.Shell).CreateShortcut($Atalho)
$Link.TargetPath = Join-Path $Pasta 'deno.exe'
$Link.Arguments = $Lista
$Link.WorkingDirectory = $Pasta
$Link.WindowStyle = 7
$Link.Save()
Start-Process $Atalho
Write-Host 'Pronto! O ajudante esta ligado e abre sozinho com o Windows. Ele fica numa janela minimizada: nao feche ela.'
