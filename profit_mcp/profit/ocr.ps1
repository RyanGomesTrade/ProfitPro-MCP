param([Parameter(Mandatory = $true)][string]$Imagem, [switch]$Palavras)
# OCR local do Windows (Windows.Media.Ocr). Imprime o texto reconhecido, uma linha por linha OCR.
# Com -Palavras: uma palavra por linha, "linha<TAB>x<TAB>y<TAB>w<TAB>h<TAB>texto".
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]

$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-Op($op, [Type]$tipo) {
    $t = $asTask.MakeGenericMethod($tipo).Invoke($null, @($op))
    $t.Wait(-1) | Out-Null
    $t.Result
}

$arq = Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Imagem)) ([Windows.Storage.StorageFile])
$fluxo = Wait-Op ($arq.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$dec = Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($fluxo)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp = Wait-Op ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$motor = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$res = Wait-Op ($motor.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
$fluxo.Dispose()
if ($Palavras) {
    $i = 0
    foreach ($linha in $res.Lines) {
        foreach ($p in $linha.Words) {
            $r = $p.BoundingRect
            "{0}`t{1}`t{2}`t{3}`t{4}`t{5}" -f $i, [int]$r.X, [int]$r.Y, [int]$r.Width, [int]$r.Height, $p.Text
        }
        $i++
    }
} else {
    foreach ($linha in $res.Lines) { $linha.Text }
}
