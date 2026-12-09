<#
.SYNOPSIS
  下载 YouTube 访谈的元数据、字幕和视频，并生成 transcript.md。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\fetch.ps1 -Url "https://www.youtube.com/watch?v=xxxx" -Slug "Rupert_Lowe_JoeRogan_2524"
  可选：-Lang en  -SkipVideo  -PreserveTranscript  -CookiesFrom chrome  -YtDlp <yt-dlp.exe 路径>（默认依次找 tools\yt-dlp.exe、PATH）
  已整理官方 transcript.md 时用 -PreserveTranscript，获取元数据和配图用视频，跳过字幕下载和逐字稿生成。

  产物都在 素材\<Slug>\ 下：
    source.info.json / source.<lang>*.json3 / video.mp4 / transcript.md
#>
param(
    [Parameter(Mandatory = $true)][string]$Url,
    [Parameter(Mandatory = $true)][string]$Slug,
    [string]$Lang = 'en',
    [switch]$SkipVideo,
    [switch]$PreserveTranscript,
    [string]$CookiesFrom = '',
    [string]$YtDlp = ''
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$root = Split-Path -Parent $PSScriptRoot
$dir = Join-Path $root "素材\$Slug"
$transcriptPath = Join-Path $dir 'transcript.md'
$hasTranscript = Test-Path -LiteralPath $transcriptPath -PathType Leaf
if ($PreserveTranscript -and -not $hasTranscript) {
    throw '启用 -PreserveTranscript 前，请先在本期素材目录整理官方 transcript.md。'
}
$keepTranscript = $PreserveTranscript -or ($hasTranscript -and (
    Select-String -LiteralPath $transcriptPath -Encoding utf8 -Pattern '^- 逐字稿来源[：:]\s*https?://' -Quiet
))
New-Item -ItemType Directory -Force $dir | Out-Null
if (-not $YtDlp) {
    $local = Join-Path $PSScriptRoot 'yt-dlp.exe'
    $YtDlp = if (Test-Path $local) { $local } else { (Get-Command yt-dlp -ErrorAction SilentlyContinue).Source }
}
if (-not $YtDlp -or -not (Test-Path $YtDlp)) { throw "找不到 yt-dlp：把 yt-dlp.exe 放到 tools\ 下、加入 PATH，或用 -YtDlp 指定路径" }

$common = @('--no-playlist', '--encoding', 'utf-8', '-P', $dir, '-o', 'source.%(ext)s')
if ($CookiesFrom) { $common += @('--cookies-from-browser', $CookiesFrom) }

$sourceArgs = @('--skip-download', '--write-info-json')
if ($keepTranscript) {
    Write-Host "[1/3] 元数据 → $dir"
} else {
    Write-Host "[1/3] 元数据与字幕 → $dir"
    $sourceArgs += @('--write-subs', '--write-auto-subs', '--sub-langs', "$Lang-orig,$Lang,$Lang-*", '--sub-format', 'json3')
}
& $YtDlp @common @sourceArgs $Url
if ($LASTEXITCODE) { throw "yt-dlp 获取素材失败（退出码 $LASTEXITCODE）。可尝试：先运行 `"$YtDlp -U`" 更新；或加 -CookiesFrom chrome" }

if (-not $SkipVideo) {
    Write-Host "[2/3] 视频（720p 以内，供截图用）"
    $videoArgs = @('--no-playlist', '-P', $dir, '-o', 'video.%(ext)s',
        '-f', 'bv*[height<=720][ext=mp4]+ba[ext=m4a]/bv*[height<=720]+ba/b[height<=720]/b',
        '--merge-output-format', 'mp4', '--concurrent-fragments', '4')
    if ($CookiesFrom) { $videoArgs += @('--cookies-from-browser', $CookiesFrom) }
    & $YtDlp @videoArgs $Url
    if ($LASTEXITCODE) { Write-Warning "视频下载失败（退出码 $LASTEXITCODE）。可继续整理文字材料，配图前再用 -CookiesFrom 重试。" }
} else {
    Write-Host "[2/3] 跳过视频"
}

if ($keepTranscript) {
    Write-Host '[3/3] 保留现有逐字稿'
} else {
    Write-Host '[3/3] 生成逐字稿'
    python -P (Join-Path $PSScriptRoot 'transcript.py') $dir --lang $Lang
    if ($LASTEXITCODE) { throw 'transcript.py 失败' }
}
Write-Host "完成：$dir"
