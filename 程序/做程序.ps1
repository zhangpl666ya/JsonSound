# 重新做 JsonSound.exe（先把开着的关掉）。用 Windows 自带的 C# 编译器，不用装东西。
$here = Split-Path $MyInvocation.MyCommand.Path
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$envDir = if ($env:JSONSOUND_ENV_DIR) { $env:JSONSOUND_ENV_DIR } else { Join-Path $here "..\环境" }
$py = Join-Path $envDir "听音\.venv\Scripts\python.exe"
if (Test-Path $py) { & $py "$here\图标.py"; if ($LASTEXITCODE) { exit 1 } }   # 没装听音的电脑：用仓库里现成的图标
& $csc /nologo /codepage:65001 /target:winexe /platform:x64 /optimize+ "/out:$here\JsonSound.exe" "/win32icon:$here\JsonSound.ico" "/r:$here\Microsoft.Web.WebView2.Core.dll" "/r:$here\Microsoft.Web.WebView2.WinForms.dll" /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.Web.Extensions.dll "$here\窗口.cs"
if ($LASTEXITCODE) { exit 1 }
"做好了 JsonSound.exe"
