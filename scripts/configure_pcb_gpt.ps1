[CmdletBinding()]
param([switch]$SelfTest)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Security

function Save-PcbGptConfig([string]$Folder,[string]$BaseUrl,[string]$Model,[string]$Key) {
    $uri = $null
    if ($BaseUrl -notmatch '^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~-]+)*/?$' -or
        $BaseUrl -match '/\.{1,2}(/|$)' -or
        ![Uri]::TryCreate($BaseUrl,[UriKind]::Absolute,[ref]$uri) -or
        !$uri.IsWellFormedOriginalString() -or $uri.Scheme -ne 'https' -or
        !$uri.Host -or $uri.Port -lt 1 -or $uri.UserInfo -or $uri.Query -or $uri.Fragment) {
        throw '请填写 HTTPS 基地址，不含账号、查询参数或片段。'
    }
    if ($BaseUrl.TrimEnd('/') -match '/chat/completions$') {
        throw '请填写 API 基地址，移除末尾的 /chat/completions。'
    }
    if ($Model.Length -gt 96 -or $Model -cnotmatch '\A[A-Za-z0-9][A-Za-z0-9_.:-]*(/[A-Za-z0-9][A-Za-z0-9_.:-]*)*\z') {
        throw '模型 ID 最长 96 个字符，需为字母或数字开头，可含点、下划线、冒号、短横线及分组斜杠。'
    }
    if ($Key -cnotmatch '\A[!-~]{1,4096}\z') { throw '密钥不能为空或包含空白及控制字符。' }
    if ($BaseUrl.IndexOf($Key,[StringComparison]::OrdinalIgnoreCase) -ge 0 -or
        $Model.IndexOf($Key,[StringComparison]::OrdinalIgnoreCase) -ge 0) {
        throw '请将密钥仅填在密钥栏，检查 API 基地址和模型 ID。'
    }
    $path = Join-Path $Folder 'config.json'
    foreach ($dir in @((Split-Path $Folder -Parent),$Folder)) {
        if ([IO.Directory]::Exists($dir) -and ([IO.File]::GetAttributes($dir) -band [IO.FileAttributes]::ReparsePoint)) {
            throw '配置目录不能是链接或联接。'
        }
    }
    if (Test-Path -LiteralPath $path) { throw '配置文件已存在，未覆盖。' }
    $entropy = [Text.Encoding]::UTF8.GetBytes($BaseUrl.TrimEnd('/') + [char]10 + $Model)
    $bytes = [Text.Encoding]::UTF8.GetBytes($Key)
    try {
        $blob = [Security.Cryptography.ProtectedData]::Protect($bytes,$entropy,[Security.Cryptography.DataProtectionScope]::CurrentUser)
    } finally { [Array]::Clear($bytes,0,$bytes.Length) }
    $json = [ordered]@{
        schemaVersion=1
        baseUrl=$BaseUrl.TrimEnd('/')
        model=$Model
        apiKeyDpapi=[Convert]::ToBase64String($blob)
    } | ConvertTo-Json -Compress
    [void][IO.Directory]::CreateDirectory($Folder)
    $data = [Text.Encoding]::UTF8.GetBytes($json)
    $stream = [IO.File]::Open($path,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    try { $stream.Write($data,0,$data.Length) } finally { $stream.Dispose() }
}

if ($SelfTest) {
    $dir = Join-Path ([IO.Path]::GetTempPath()) ('pcb-gpt-' + [Guid]::NewGuid().ToString('N'))
    $path = Join-Path $dir 'config.json'
    $fake = 'test-only-' + [Guid]::NewGuid().ToString('N')
    $url = 'https://example.invalid/v1/'
    $model = 'test/model-1.0'
    if (Test-Path -LiteralPath $dir) { throw '临时目录冲突。' }
    try {
        foreach ($bad in @('http://example.invalid','https://user@example.invalid','https://example.invalid/?q=x','https://example.invalid/#x',
                           ($url + 'chat/completions'),($url + 'Chat/Completions/'),($url + $fake))) {
            try { Save-PcbGptConfig $dir $bad $model $fake } catch { continue }
            throw '地址校验失败。'
        }
        foreach ($bad in @('','../test','bad name','test?query',('a' * 97),$fake,('model-' + $fake))) {
            try { Save-PcbGptConfig $dir $url $bad $fake } catch { continue }
            throw '模型校验失败。'
        }
        if (Test-Path -LiteralPath $dir) { throw '校验失败时创建了目录。' }
        Save-PcbGptConfig $dir $url $model $fake
        $raw = [IO.File]::ReadAllText($path)
        $cfg = $raw | ConvertFrom-Json
        if ($raw.Contains($fake) -or $cfg.baseUrl -ne $url.TrimEnd('/') -or $cfg.model -cne $model) { throw '存储校验失败。' }
        $ciphertext = [Convert]::FromBase64String($cfg.apiKeyDpapi)
        $entropy = [Text.Encoding]::UTF8.GetBytes($cfg.baseUrl + [char]10 + $cfg.model)
        $clear = [Security.Cryptography.ProtectedData]::Unprotect($ciphertext,$entropy,[Security.Cryptography.DataProtectionScope]::CurrentUser)
        try {
            if ([Text.Encoding]::UTF8.GetString($clear) -cne $fake) { throw '解密校验失败。' }
        } finally { [Array]::Clear($clear,0,$clear.Length) }
        foreach ($changed in @(('https://changed.invalid/v1' + [char]10 + $model),($cfg.baseUrl + [char]10 + 'other-model'))) {
            $wrong = [Text.Encoding]::UTF8.GetBytes($changed)
            try {
                [void][Security.Cryptography.ProtectedData]::Unprotect($ciphertext,$wrong,[Security.Cryptography.DataProtectionScope]::CurrentUser)
            } catch [Security.Cryptography.CryptographicException] { continue }
            throw '地址或模型篡改未被拒绝。'
        }
        $blocked = $false
        try { Save-PcbGptConfig $dir $url 'different' $fake } catch { $blocked = $true }
        if (!$blocked -or [IO.File]::ReadAllText($path) -cne $raw) { throw '防覆盖校验失败。' }
        Write-Output 'PASS: validation, DPAPI round trip, URL and model binding, no plaintext, no overwrite.'
    } finally {
        if ([IO.File]::Exists($path)) { [IO.File]::Delete($path) }
        if ([IO.Directory]::Exists($dir)) { [IO.Directory]::Delete($dir,$false) }
    }
    return
}

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()
$target = Join-Path (Split-Path $PSScriptRoot -Parent) 'artifacts\gpt-local'
$form = New-Object Windows.Forms.Form
$form.Text = 'PCB 项目 · GPT 本地配置'
$form.StartPosition = 'CenterScreen'
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$form.Font = New-Object Drawing.Font('Microsoft YaHei UI',10)
$form.ClientSize = New-Object Drawing.Size(550,310)
function Add-PcbField([string]$Label,[int]$Y) {
    $caption = New-Object Windows.Forms.Label
    $caption.SetBounds(22,$Y,115,28)
    $caption.Text = $Label
    $form.Controls.Add($caption)
    $box = New-Object Windows.Forms.TextBox
    $box.SetBounds(140,$Y,385,28)
    $form.Controls.Add($box)
    return $box
}
$base = Add-PcbField 'API 基地址' 95
$id = Add-PcbField '模型 ID' 141
$secret = Add-PcbField '密钥' 187
$secret.UseSystemPasswordChar = $true
$note = New-Object Windows.Forms.Label
$note.SetBounds(22,15,510,76)
$note.Text = "点击保存之前不做任何更改。此工具不联网。请确认服务地址可信。用当前 Windows 用户加密密钥，仅保存到本副本的 artifacts\gpt-local\config.json，不覆盖已有文件。"
$form.Controls.Add($note)
$save = New-Object Windows.Forms.Button
$save.Text = '保存'
$save.SetBounds(319,248,96,36)
$cancel = New-Object Windows.Forms.Button
$cancel.Text = '取消'
$cancel.SetBounds(429,248,96,36)
$cancel.DialogResult = 'Cancel'
$form.CancelButton = $cancel
$form.Controls.AddRange(@($save,$cancel))
$save.Add_Click({
    try {
        Save-PcbGptConfig $target $base.Text $id.Text $secret.Text
        $secret.Clear()
        [void][Windows.Forms.MessageBox]::Show($form,'配置已保存，密钥已加密。','保存成功')
        $form.Close()
    } catch {
        $msg = if ($_.Exception -is [System.Management.Automation.RuntimeException]) { $_.Exception.Message } else { '保存失败，请检查目录权限和已有配置。' }
        [void][Windows.Forms.MessageBox]::Show($form,$msg,'无法保存')
    }
})
try { [void]$form.ShowDialog() } finally { $secret.Clear(); $form.Dispose() }
