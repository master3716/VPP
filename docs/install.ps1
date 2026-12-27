# Installs V++ on Windows:  irm https://master3716.github.io/VPP/install.ps1 | iex
#
# It downloads one program into .vpp in your user folder and puts it on your PATH. No admin rights are needed.
# Run it again to update. To remove V++, delete that folder.
#
#   $env:VPP_VERSION = "0.2.0"   install this version instead of the newest one
#   $env:VPP_HOME = "D:\vpp"     install somewhere else
#   $env:VPP_NO_PATH = "1"       leave your PATH alone
& {
  $ErrorActionPreference = "Stop"
  $ProgressPreference = "SilentlyContinue"
  [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
  $repo = "https://github.com/master3716/VPP"
  $dir = if ($env:VPP_HOME) { $env:VPP_HOME } else { Join-Path $HOME ".vpp" }
  $bin = Join-Path $dir "bin"
  $name = "vpp-windows-x64.zip"
  if (-not [Environment]::Is64BitOperatingSystem) { throw "V++ needs 64-bit Windows" }
  $from = if ($env:VPP_VERSION) { "$repo/releases/download/v" + $env:VPP_VERSION.TrimStart("v") } else { "$repo/releases/latest/download" }

  $tmp = Join-Path ([IO.Path]::GetTempPath()) ("vpp-" + [Guid]::NewGuid())
  New-Item -ItemType Directory $tmp | Out-Null
  try {
    Write-Host "Downloading V++ for Windows..."
    try {
      Invoke-WebRequest -UseBasicParsing "$from/$name" -OutFile "$tmp\$name"
      Invoke-WebRequest -UseBasicParsing "$from/$name.sha256" -OutFile "$tmp\sum"
    } catch {
      throw "could not download $from/$name. If your internet works, this version may still be building. Look at $repo/releases and try again in a few minutes"
    }
    $want = (Get-Content "$tmp\sum" -Raw).Trim()
    $have = (Get-FileHash "$tmp\$name" -Algorithm SHA256).Hash
    if (-not $want -or $want -ne $have) { throw "the download is damaged. Please try again" }
    Expand-Archive "$tmp\$name" "$tmp\new"
    & "$tmp\new\bin\vpp.exe" --version | Out-Null
    if ($LASTEXITCODE) { throw "the program does not start on this computer" }

    New-Item -ItemType Directory -Force $dir | Out-Null
    # The earlier version moves into the temporary folder, which is removed at the end.
    if (Test-Path $bin) {
      if (-not (Test-Path "$bin\_internal\vpp")) { throw "$bin holds something else. Set VPP_HOME to another folder" }
      try { [IO.Directory]::Move($bin, "$dir\bin-old-" + [Guid]::NewGuid()) } catch { throw "V++ is in use. Close your editor and any running vpp, then try again" }
    }
    Move-Item "$tmp\new\bin" $bin
    Get-ChildItem $dir -Directory -Filter "bin-old-*" | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host "Installed $(& "$bin\vpp.exe" --version) in $bin"
  } finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
  }

  if (-not $env:VPP_NO_PATH) {
    # Read and written as it is, so that entries such as %USERPROFILE%\bin stay that way.
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey("Environment", $true)
    $path = [string]$key.GetValue("Path", "", "DoNotExpandEnvironmentNames")
    if (($path -split ";") -notcontains $bin) {
      $key.SetValue("Path", (@($bin) + ($path -split ";" | Where-Object { $_ })) -join ";", "ExpandString")
      # Setting any variable this way tells open programs that the settings changed.
      [Environment]::SetEnvironmentVariable("VPP_INSTALLING", "1", "User")
      [Environment]::SetEnvironmentVariable("VPP_INSTALLING", $null, "User")
      Write-Host "Added it to your PATH"
    }
    $key.Close()
  }
  if (($env:Path -split ";") -notcontains $bin) { $env:Path = "$bin;$env:Path" }
  $first = (Get-Command vpp -ErrorAction SilentlyContinue).Source
  if ($first -and $first -ne "$bin\vpp.exe") { Write-Host "Note: another vpp comes first on your PATH: $first" }

  $missing = @()
  if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { $missing += "  Node.js 22 or newer, for web pages: https://nodejs.org" }
  if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) { $missing += "  Rust, for servers and terminal apps: https://rustup.rs" }
  if ($missing) { Write-Host "`nV++ also uses these to build apps. You do not have them yet:"; $missing | ForEach-Object { Write-Host $_ } }
  Write-Host "`nStart a project:`n`n  vpp init my-app`n  cd my-app`n  vpp run"
}
